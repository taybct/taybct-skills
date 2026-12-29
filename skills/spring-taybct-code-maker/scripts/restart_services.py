#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前后端服务精准重启（配合 spring-taybct-init 启动的本地环境使用）。

背景（实测 taybct.py）：
- cloud 的 taybct.py run 只内置 gateway / auth / module-system / admin-websocket 四个模块，
  且每次 run 会先停掉 .taybct/run.json 里全部进程；直接 `run --modules business` 会报“未知模块”或误停基础服务。
- 本脚本 cloud 策略：
  1) 先单独构建目标业务模块（构建失败则不停止旧进程）；
  2) 确保 gateway、auth、module-system（system）、admin-websocket（websocket）4 个必要服务在线（缺哪个拉起哪个）；
  3) 只停止并重启目标业务模块（默认 module-business）的 java 进程，并同步合并写回 .taybct/run.json；
  4) 重启后复核 4 个必要服务端口仍在线。
- single：只有 run 一个后端服务，优先 `python taybct.py run`（自动停旧、构建、解包并以正确 JVM 参数启动）。
- 前端：只有一个 dev 服务；优先停本技能记录的前端 PID（或占用预期端口且命令行属于该前端目录的 node 进程），
  重启 dev_command 并解析实际访问 URL。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    CACHE_ROOT,
    cmd,
    detect_scaffold,
    find_init_skill,
    find_maven_cmd,
    java_bin,
    middleware_jvm_args,
    module_rel_path,
    pid_alive,
    pids_listening_on_port,
    port_open,
    process_cmdline,
    terminate_pid,
)

# name, dir glob pattern, default port
CLOUD_REQUIRED = [
    ("gateway", "*-gateway", 9102),
    ("auth", "*-auth", 9000),
    ("module-system", "*-modules/*-module-system", 8101),
    ("admin-websocket", "*-admin/*-admin-websocket", 8003),
]

SINGLE_JVM_FLAGS = [
    "-Dspring.cloud.bootstrap.enabled=true",
    "-Dspring.cloud.nacos.config.enabled=false",
    "-Dspring.cloud.nacos.discovery.enabled=false",
]


def state_file_path(root: Path) -> Path:
    return root / ".taybct" / "run.json"


def load_run_state(root: Path) -> list[dict]:
    p = state_file_path(root)
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        procs = data.get("processes", [])
        return procs if isinstance(procs, list) else []
    except Exception:  # noqa: BLE001
        return []


def save_run_state(root: Path, processes: list[dict]) -> None:
    p = state_file_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"processes": processes}, ensure_ascii=False, indent=2), encoding="utf-8")


def tail_lines(path: Path, n: int = 30) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except Exception:  # noqa: BLE001
        return ""


def find_module_dir_by_pattern(root: Path, pattern: str) -> Path | None:
    matches = sorted(p for p in root.glob(pattern) if p.is_dir() and (p / "src/main/java").is_dir())
    return matches[0] if matches else None


def find_jar(module_dir: Path) -> Path | None:
    target_dirs = [module_dir / "target", module_dir / "build" / "libs"]
    for t in target_dirs:
        if not t.is_dir():
            continue
        jars = [p for p in t.glob("*.jar")
                if not p.name.endswith(("-sources.jar", "-javadoc.jar", ".jar.original"))
                and not p.name.endswith("-plain.jar")]
        if jars:
            # 优先 Spring Boot 可执行 fat jar（非 plain 且体积最大）
            jars.sort(key=lambda p: p.stat().st_size, reverse=True)
            return jars[0]
    return None


def parse_module_port(module_dir: Path, default_port: int) -> int:
    res = module_dir / "src" / "main" / "resources"
    for name in ("application-dev.yml", "application.yml", "application.yaml", "application-dev.yaml"):
        f = res / name
        if f.is_file():
            txt = f.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"server:\s*\n(?:\s{2,}[^\n]*\n){0,4}?\s{2,}port:\s*(\d+)", txt)
            if m:
                return int(m.group(1))
            m2 = re.search(r"^\s*port:\s*(\d+)\s*$", txt, re.M)
            if m2:
                return int(m2.group(1))
    return default_port


def build_module(backend_root: Path, module_dir: Path, offline: bool = False, dry_run: bool = False) -> tuple[bool, str]:
    """仅构建目标模块（含上游依赖 -am），避免全量停服务重编。"""
    mvn = find_maven_cmd(backend_root)
    if mvn:
        rel = module_rel_path(module_dir, backend_root)
        args = mvn + ["-B", "-DskipTests", "-pl", rel, "-am"] + (["-o"] if offline else []) + ["package"]
        log_path = backend_root / "logs" / "run" / "build-target.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if dry_run:
            return True, "DRY-RUN: " + " ".join(args)
        with open(log_path, "wb") as out:
            p = subprocess.run(_win_wrap(args), cwd=str(backend_root), stdout=out, stderr=subprocess.STDOUT)
        if p.returncode != 0:
            return False, f"模块构建失败（exit={p.returncode}，日志 {log_path}）：\n{tail_lines(log_path, 35)}"
        return True, f"构建成功（{log_path}）"
    # Gradle 回退
    g_root = None
    for parent in [module_dir, *module_dir.parents]:
        if (parent / "gradlew").is_file() or (parent / "gradlew.bat").is_file():
            g_root = parent
            break
    if g_root is None:
        return False, "未找到 mvn 或 gradlew，无法构建模块"
    rel = ":" + module_rel_path(module_dir, g_root).replace("/", ":")
    gw = g_root / ("gradlew.bat" if os.name == "nt" else "gradlew")
    args = [str(gw), f"{rel}:build", "-x", "test"] + (["--offline"] if offline else [])
    log_path = g_root / "logs" / "run" / "build-target.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        return True, "DRY-RUN: " + " ".join(args)
    with open(log_path, "wb") as out:
        p = subprocess.run(_win_wrap(args), cwd=str(g_root), stdout=out, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        return False, f"Gradle 模块构建失败（日志 {log_path}）：\n{tail_lines(log_path, 35)}"
    return True, f"构建成功（{log_path}）"


def _win_wrap(args: list[str]) -> list[str]:
    if os.name == "nt" and args:
        a0 = args[0].lower()
        if a0.endswith((".cmd", ".bat")) or os.path.basename(a0) in ("mvn", "npm", "pnpm", "yarn"):
            return ["cmd", "/c"] + args
    return args


def launch_java(backend_root: Path, name: str, module_dir: Path, port: int, scaffold: str,
                dry_run: bool = False, extra_jvm: list[str] | None = None) -> dict | None:
    jar = find_jar(module_dir)
    log_file = backend_root / "logs" / "run" / f"{name}.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        return {"name": name, "pid": 0, "port": port, "jar": str(jar or (module_dir / "target" / f"{name}.jar")), "log": str(log_file), "_dryRun": True}
    if jar is None:
        raise RuntimeError(f"未找到模块 {name} 的可执行 jar（{module_dir}/target 或 build/libs 下无 jar）")
    args = [java_bin("java"), "-Xms128m", "-Xmx512m", "-Dfile.encoding=UTF-8"]
    args += extra_jvm if extra_jvm is not None else middleware_jvm_args(backend_root, scaffold)
    args += ["-jar", str(jar)]
    kwargs: dict = {"cwd": str(backend_root), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    with open(log_file, "wb") as out:
        proc = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, **kwargs)
    return {"name": name, "pid": proc.pid, "port": port, "jar": str(jar), "log": str(log_file), "_proc": proc}


def wait_for_service(entry: dict, wait_secs: int, port: int) -> tuple[bool, str]:
    proc = entry.get("_proc")
    deadline = time.time() + wait_secs
    log_path = Path(entry["log"])
    while time.time() < deadline:
        if port_open(port):
            return True, ""
        if proc is not None and proc.poll() is not None:
            return False, f"进程提前退出（exit={proc.returncode}），日志末尾：\n{tail_lines(log_path, 35)}"
        if not pid_alive(entry["pid"]) and not entry.get("_dryRun"):
            return False, f"进程不存在（pid={entry['pid']}），日志末尾：\n{tail_lines(log_path, 35)}"
        time.sleep(2)
    return False, f"等待端口 {port} 就绪超时（{wait_secs}s），日志末尾：\n{tail_lines(log_path, 35)}"


def find_business_jar_belongs(entry_jar: str, module_dir: Path) -> bool:
    try:
        p = Path(entry_jar).resolve()
        m = module_dir.resolve()
        return p.is_relative_to(m)
    except Exception:  # noqa: BLE001
        return module_dir.name in entry_jar


def build_target_modules_batch(backend_root: Path, targets: list[Path], offline: bool = False, dry_run: bool = False) -> tuple[bool, str]:
    """多业务模块批量构建：Maven 合并成一条 -pl a,b -am package 减少重复编译上游；其它情况逐个 build_module。"""
    mvn = find_maven_cmd(backend_root)
    if mvn and len(targets) > 1:
        rels = ",".join(module_rel_path(d, backend_root) for d in targets)
        args = mvn + ["-B", "-DskipTests", "-pl", rels, "-am"] + (["-o"] if offline else []) + ["package"]
        log_path = backend_root / "logs" / "run" / "build-target.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if dry_run:
            return True, "DRY-RUN: " + " ".join(args)
        with open(log_path, "wb") as out:
            p = subprocess.run(_win_wrap(args), cwd=str(backend_root), stdout=out, stderr=subprocess.STDOUT)
        if p.returncode != 0:
            return False, f"业务模块批量构建失败（exit={p.returncode}，日志 {log_path}）：\n{tail_lines(log_path, 35)}"
        return True, f"批量构建成功（{len(targets)} 个模块，{log_path}）"
    msgs = []
    for d in targets:
        ok, msg = build_module(backend_root, d, offline=offline, dry_run=dry_run)
        if not ok:
            return False, f"{d.name}: {msg}"
        msgs.append(f"{d.name}: {msg}")
    return True, " | ".join(msgs)


def resolve_target_modules(backend_root: Path, args) -> list[Path]:
    raw_multi = getattr(args, "module_dirs", "") or ""
    raw_single = args.module_dir or ""
    explicit: list[str] = []
    for chunk in (raw_multi, raw_single):
        explicit.extend(x.strip() for x in chunk.split(",") if x.strip())
    if explicit:
        dirs: list[Path] = []
        for item in explicit:
            p = Path(item)
            if not p.is_absolute():
                p = backend_root / p
            p = p.resolve()
            if not p.is_dir():
                raise RuntimeError(f"指定的业务模块目录不存在: {p}")
            if p not in dirs:
                dirs.append(p)
        return dirs
    default_dir = find_module_dir_by_pattern(backend_root, "*-modules/*-module-business")
    if default_dir is None:
        raise RuntimeError("未找到默认业务模块目录 *-modules/*-module-business；如生成在其他模块请传 --module-dir 或 --module-dirs")
    return [default_dir.resolve()]


def restart_cloud_backend(backend_root: Path, args) -> dict:
    biz_dirs = resolve_target_modules(backend_root, args)
    target_ports: list[int] = []
    target_names: list[str] = []
    target_service_names: set[str] = set()
    for idx, d in enumerate(biz_dirs):
        p = (args.module_port if len(biz_dirs) == 1 and args.module_port else 0) or parse_module_port(d, 8106 + idx)
        target_ports.append(p)
        target_names.append(d.name)
        # 精确匹配 run.json 里的服务名（不用模糊 business 子串，避免误停其它业务模块）
        target_service_names.add(d.name)
        m = re.search(r"module-([a-z0-9-]+)$", d.name)
        if m:
            target_service_names.add(f"module-{m.group(1)}")

    # 校验多目标端口不互相冲突
    if len(set(target_ports)) != len(target_ports):
        return {"ok": False, "stage": "port_conflict", "error": f"待重启业务模块端口存在重复: {target_ports}"}

    old_state = load_run_state(backend_root)
    required_names = {r[0] for r in CLOUD_REQUIRED}
    required_ports = {r[2] for r in CLOUD_REQUIRED}

    # 1. 先构建所有目标业务模块（任一构建失败则不停止任何旧进程）
    print(f"[restart] 构建 {len(biz_dirs)} 个业务模块: {', '.join(d.name for d in biz_dirs)} ...")
    ok, build_msg = build_target_modules_batch(backend_root, biz_dirs, offline=args.offline, dry_run=args.dry_run)
    if not ok:
        return {"ok": False, "stage": "build_business", "error": build_msg}
    print(f"[restart] {build_msg}")

    # 2. 确保 4 个必要服务在线（只补启动缺失的，不停已在运行的；--restart-gateway 时网关单独走重启流程）
    restart_gw_flag = bool(getattr(args, "restart_gateway", False))
    gw_mod_dir: Path | None = None
    gw_port = 9102
    merged: list[dict] = []
    required_status: dict[str, dict] = {}
    for name, pattern, default_port in CLOUD_REQUIRED:
        mod_dir = find_module_dir_by_pattern(backend_root, pattern)
        if mod_dir is None:
            return {"ok": False, "stage": "locate_required", "error": f"未找到必要服务模块目录 pattern={pattern}"}
        st_entry = next((x for x in old_state if x.get("name") == name), None)
        port = int(st_entry.get("port") or default_port) if st_entry else default_port
        if name == "gateway" and restart_gw_flag:
            gw_mod_dir, gw_port = mod_dir, port
            required_status[name] = {"port": port, "running": True, "action": "pending_restart"}
            continue
        running = port_open(port) or (st_entry and pid_alive(int(st_entry.get("pid") or 0)))
        if running or args.dry_run:
            pid = int(st_entry["pid"]) if st_entry and pid_alive(int(st_entry.get("pid") or 0)) else 0
            if not pid and not args.dry_run:
                pids = pids_listening_on_port(port)
                pid = pids[0] if pids else 0
            merged.append({
                "name": name, "pid": pid, "port": port,
                "jar": (st_entry or {}).get("jar", ""), "log": (st_entry or {}).get("log", ""),
            })
            required_status[name] = {"port": port, "running": True, "action": "kept"}
            continue
        print(f"[restart] 必要服务 {name} 未运行，正在拉起...")
        if find_jar(mod_dir) is None:
            b_ok, b_msg = build_module(backend_root, mod_dir, offline=args.offline, dry_run=args.dry_run)
            if not b_ok:
                return {"ok": False, "stage": "build_required", "error": f"必要服务 {name} 构建失败: {b_msg}"}
        entry = launch_java(backend_root, name, mod_dir, port, "cloud", dry_run=args.dry_run)
        ok_s, err = wait_for_service(entry, args.wait, port)
        if not ok_s:
            return {"ok": False, "stage": "start_required", "error": f"必要服务 {name} 启动失败: {err}"}
        clean = {k: v for k, v in (entry or {}).items() if not k.startswith("_")}
        merged.append(clean)
        required_status[name] = {"port": port, "running": True, "action": "started"}

    def belongs_to_target(entry_item: dict) -> bool:
        jpath = str(entry_item.get("jar") or "")
        nm = str(entry_item.get("name") or "")
        pt = int(entry_item.get("port") or 0)
        for d in biz_dirs:
            if jpath and (find_business_jar_belongs(jpath, d) or d.name in jpath):
                return True
        if nm in target_service_names:
            return True
        # 仅当端口属于目标业务模块且不属于必要服务时按端口归属（防止误伤）
        if pt and pt in target_ports and pt not in required_ports:
            # 若 name 明确指向另一个模块目录且非本目标，不误判
            for d in biz_dirs:
                if d.name in nm or nm in target_service_names:
                    return True
            if not nm or nm not in required_names:
                return True
        return False

    # 保留 run.json 中不属于本次目标模块的其它存活业务模块/服务记录（例如 module-business 与其它业务模块互不干扰）
    target_ports_set = set(target_ports)
    for x in old_state:
        if belongs_to_target(x):
            continue
        pid = int(x.get("pid") or 0)
        nm = str(x.get("name") or "")
        if nm in required_names and any(m["name"] == nm for m in merged):
            continue
        if nm == "gateway" and restart_gw_flag:
            continue
        if (pid and pid_alive(pid)) or (args.dry_run and pid == 0):
            if all(x.get("name") != m["name"] for m in merged):
                merged.append(x)

    # 3. 停止旧目标业务进程（必须确认 java 进程且归属目标模块/目录，绝不按模糊子串乱停）
    to_stop: list[int] = []
    for x in old_state:
        pid = int(x.get("pid") or 0)
        if not (pid and pid_alive(pid)) or not belongs_to_target(x):
            continue
        cl = process_cmdline(pid)
        if "java" in cl.lower() or cl == "":
            to_stop.append(pid)
    for pt in target_ports_set:
        for pid in pids_listening_on_port(pt):
            cl = process_cmdline(pid)
            if "java" in cl.lower() and any(d.name in cl or str(d) in cl for d in biz_dirs):
                to_stop.append(pid)
    for pid in sorted(set(to_stop)):
        print(f"[restart] 停止目标业务进程 pid={pid}")
        if not args.dry_run:
            terminate_pid(pid)

    # 4. 依次启动各目标模块并等待端口就绪
    restarted: list[dict] = []
    for idx, d in enumerate(biz_dirs):
        biz_port = target_ports[idx]
        biz_name = d.name
        print(f"[restart] 启动业务模块 {biz_name}（端口 {biz_port}）...")
        entry = launch_java(backend_root, biz_name, d, biz_port, "cloud", dry_run=args.dry_run)
        if not args.dry_run:
            ok_b, err = wait_for_service(entry, args.wait, biz_port)
            if not ok_b:
                # 失败时已启动的目标模块记录也写回 run.json，便于后续管理；绝不停必要服务
                cur_clean = {k: v for k, v in (entry or {}).items() if not k.startswith("_") and k != "_dryRun"}
                merged = [m for m in merged if m.get("name") != cur_clean.get("name")] + ([cur_clean] if cur_clean.get("name") else [])
                save_run_state(backend_root, merged)
                return {"ok": False, "stage": "start_business", "error": f"{biz_name}: {err}", "requiredServices": required_status, "restartedModules": restarted}
        clean_biz = {k: v for k, v in (entry or {}).items() if not k.startswith("_")}
        merged = [m for m in merged if m.get("name") != clean_biz["name"]] + [clean_biz]
        restarted.append({
            "module": str(d), "name": biz_name, "port": biz_port,
            "pid": clean_biz.get("pid"), "log": clean_biz.get("log"),
        })

    # 4.5 网关路由 / OpenAPI 配置本次有更新时，重新构建并重启网关使新路由与文档聚合生效
    if restart_gw_flag and gw_mod_dir is not None:
        print("[restart] 网关配置已更新，正在重新构建 gateway ...")
        gb_ok, gb_msg = build_module(backend_root, gw_mod_dir, offline=args.offline, dry_run=args.dry_run)
        if not gb_ok:
            return {"ok": False, "stage": "build_gateway", "error": f"网关重新构建失败: {gb_msg}", "restartedModules": restarted}
        gw_pids: set[int] = set()
        for x in old_state:
            if x.get("name") == "gateway":
                p0 = int(x.get("pid") or 0)
                if p0 and pid_alive(p0):
                    gw_pids.add(p0)
        if not args.dry_run:
            for p0 in pids_listening_on_port(gw_port):
                if "java" in process_cmdline(p0).lower():
                    gw_pids.add(p0)
        for p0 in sorted(gw_pids):
            print(f"[restart] 停止旧网关进程 pid={p0}")
            if not args.dry_run:
                terminate_pid(p0)
        print(f"[restart] 启动网关 gateway（端口 {gw_port}）...")
        gw_entry = launch_java(backend_root, "gateway", gw_mod_dir, gw_port, "cloud", dry_run=args.dry_run)
        if not args.dry_run:
            gw_ok_s, gw_err = wait_for_service(gw_entry, args.wait, gw_port)
            if not gw_ok_s:
                save_run_state(backend_root, [m for m in merged if m.get("name") != "gateway"])
                return {"ok": False, "stage": "start_gateway", "error": f"网关重启失败: {gw_err}", "requiredServices": required_status, "restartedModules": restarted}
        gw_clean = {k: v for k, v in (gw_entry or {}).items() if not k.startswith("_")}
        merged = [m for m in merged if m.get("name") != "gateway"] + [gw_clean]
        required_status["gateway"] = {"port": gw_port, "running": True, "action": "restarted"}
        print(f"[restart] {gb_msg}")

    # 5. 写回 run.json 并复核 4 个必要服务端口仍在线
    if not args.dry_run:
        save_run_state(backend_root, merged)
    for name, st in required_status.items():
        st["running"] = True if args.dry_run else port_open(int(st["port"]))
    all_req_ok = all(st["running"] for st in required_status.values())

    first = restarted[0]
    return {
        "ok": all_req_ok,
        "stage": "done",
        "module": first["module"],
        "businessName": first["name"],
        "businessPort": first["port"],
        "businessPid": first["pid"],
        "businessLog": first["log"],
        "restartedModules": restarted,
        "gatewayRestarted": restart_gw_flag,
        "requiredServices": required_status,
        "allRequiredOnline": all_req_ok,
    }


def restart_single_backend(backend_root: Path, args) -> dict:
    taybct_py = backend_root / "taybct.py"
    log_tail = ""
    if taybct_py.is_file():
        cmd_str = [sys.executable, str(taybct_py), "run", "--wait", str(args.wait)]
        print(f"[restart] single 执行 {' '.join(cmd_str)}")
        if args.dry_run:
            return {"ok": True, "scaffold": "single", "dryRun": True, "command": cmd_str, "port": 9102}
        p = subprocess.run(cmd_str, cwd=str(backend_root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=max(600, args.wait * 4))
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        log_tail = out[-3000:]
        if p.returncode != 0:
            build_log = backend_root / "logs" / "run" / "build.log"
            return {"ok": False, "stage": "single_run", "error": log_tail, "buildLogTail": tail_lines(build_log, 25)}
        return {
            "ok": True, "scaffold": "single", "port": 9102,
            "entryUrl": "http://localhost:9102/pureadmin/index.html",
            "portListening": port_open(9102), "outputTail": out[-1000:],
        }

    # 无 taybct.py 的降级路径：直接停 run + 构建 + java -jar（含 single JVM 参数）
    run_dir = backend_root / "run"
    b_ok, b_msg = build_module(backend_root, run_dir, offline=args.offline, dry_run=args.dry_run)
    if not b_ok:
        return {"ok": False, "stage": "single_build", "error": b_msg}
    for x in load_run_state(backend_root):
        pid = int(x.get("pid") or 0)
        if pid and pid_alive(pid) and ("java" in process_cmdline(pid).lower()):
            if not args.dry_run:
                terminate_pid(pid)
    entry = launch_java(backend_root, "run", run_dir, 9102, "single", dry_run=args.dry_run, extra_jvm=SINGLE_JVM_FLAGS)
    if not args.dry_run:
        ok_s, err = wait_for_service(entry, args.wait, 9102)
        if not ok_s:
            return {"ok": False, "stage": "single_launch", "error": err}
        save_run_state(backend_root, [{k: v for k, v in entry.items() if not k.startswith("_")}])
    return {"ok": True, "scaffold": "single", "port": 9102, "fallback": True}


def restart_frontend(frontend_root: Path, init_skill_arg: str, dry_run: bool = False,
                     timeout: int = 120) -> dict:
    init_skill = find_init_skill(init_skill_arg)
    if init_skill:
        p = cmd([sys.executable, str(init_skill / "scripts" / "frontend_info.py"), "--dir", str(frontend_root), "--json"],
                capture=True, timeout=60)
        try:
            info = json.loads(p.stdout or "{}")
        except Exception:
            info = {"ok": False, "error": (p.stdout or "") + (p.stderr or "")}
    else:
        info = _basic_frontend_info(frontend_root)

    if not info.get("ok") and info.get("candidates"):
        return {
            "ok": False, "stage": "frontend_app_dir", "error": info.get("error", "前端 monorepo 存在多个候选应用目录"),
            "candidates": info["candidates"],
        }
    if not info.get("ok") and info.get("dev_command") is None:
        return {"ok": False, "stage": "frontend_info", "error": info.get("error") or "前端环境检查未通过",
                "missing_required_tools": info.get("missing_required_tools"), "warnings": info.get("warnings")}

    app_dir = Path(info.get("dir") or str(frontend_root)).resolve()
    dev_command = [str(x) for x in info["dev_command"]]
    default_port = int(info.get("port") or 5173)
    key = hashlib.sha1(str(app_dir).encode("utf-8")).hexdigest()[:12]
    state_dir = CACHE_ROOT / "run" / key
    state_dir.mkdir(parents=True, exist_ok=True)
    st_path = state_dir / "frontend.json"

    # 1. 安装依赖（如需要）
    if info.get("needs_install") and info.get("install_command"):
        inst = [str(x) for x in info["install_command"]]
        print(f"[frontend] 安装依赖: {' '.join(inst)}")
        if not dry_run:
            ip = subprocess.run(_win_wrap(inst), cwd=str(app_dir), capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=600)
            if ip.returncode != 0:
                return {"ok": False, "stage": "frontend_install", "error": ((ip.stdout or "") + (ip.stderr or ""))[-2000:]}

    # 2. 停止旧前端进程：本技能记录的 pid 优先；其次是占用默认端口且属于当前项目目录的 node 进程
    stopped_pids: list[int] = []
    if st_path.is_file():
        try:
            st = json.loads(st_path.read_text(encoding="utf-8"))
            pid = int(st.get("pid") or 0)
            if pid and pid_alive(pid):
                stopped_pids.append(pid)
        except Exception:  # noqa: BLE001
            pass
    # 仅在本技能此前已跟踪过该端口（state 文件记录的端口一致）时，才清理占用端口的额外 node 进程，避免误杀其他服务
    tracked_port = None
    if st_path.is_file():
        try:
            tracked_port = json.loads(st_path.read_text(encoding="utf-8")).get("port")
        except Exception:  # noqa: BLE001
            pass
    if tracked_port and int(tracked_port) == default_port:
        for pid in pids_listening_on_port(default_port):
            cl = process_cmdline(pid)
            if "node" in cl.lower() and pid not in stopped_pids:
                stopped_pids.append(pid)
    for pid in stopped_pids:
        if not dry_run:
            terminate_pid(pid)
            time.sleep(1)

    log_file = state_dir / "dev.log"
    log_file.write_text("", encoding="utf-8")
    if dry_run:
        return {"ok": True, "dryRun": True, "dir": str(app_dir), "devCommand": dev_command, "expectedPort": default_port}

    kwargs: dict = {"cwd": str(app_dir), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    with open(log_file, "wb") as out:
        proc = subprocess.Popen(_win_wrap(dev_command), stdout=out, stderr=subprocess.STDOUT, **kwargs)

    deadline = time.time() + timeout
    actual_port = default_port
    actual_url = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            return {"ok": False, "stage": "frontend_dev", "error": f"前端 dev 进程提前退出: {tail_lines(log_file, 40)}"}
        log_txt = log_file.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"https?://(?:localhost|127\.0\.0\.1):(\d+)([^\s/]*)", log_txt)
        log_lower = log_txt.lower()
        if m and ("ready in" in log_lower or "vite" in log_lower or "➜" in log_txt):
            p_found = int(m.group(1))
            if port_open(p_found):
                actual_port = p_found
                actual_url = f"http://127.0.0.1:{actual_port}/"
                break
        # 兜底：预期端口通了就用预期端口
        if port_open(default_port):
            actual_port = default_port
            actual_url = f"http://127.0.0.1:{default_port}/"
            break
        time.sleep(2)

    if not actual_url:
        return {"ok": False, "stage": "frontend_wait", "error": f"等待前端端口超时（{timeout}s），日志：\n{tail_lines(log_file, 40)}"}

    state = {"pid": proc.pid, "port": actual_port, "url": actual_url, "dir": str(app_dir),
             "command": dev_command, "log": str(log_file)}
    st_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True, "pid": proc.pid, "port": actual_port, "url": actual_url,
        "dir": str(app_dir), "log": str(log_file),
        "proxyTargets": info.get("proxy_targets", []),
        "warnings": info.get("warnings", []),
    }


def _basic_frontend_info(frontend_root: Path) -> dict:
    """没有 spring-taybct-init 时的轻量前端探测兜底。"""
    root = frontend_root.resolve()
    pkg_file = root / "package.json"
    if not pkg_file.is_file():
        # 尝试 pnpm workspace 子包
        subs = [p for p in root.glob("*/package.json")] + [p for p in root.glob("apps/*/package.json")] + [p for p in root.glob("packages/*/package.json")]
        if len(subs) == 1:
            root = subs[0].parent
            pkg_file = subs[0]
        else:
            return {"ok": False, "error": f"未找到 package.json: {root}", "candidates": [str(s.parent) for s in subs]}
    pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
    scripts = pkg.get("scripts") or {}
    script = next((s for s in ("dev", "serve", "start") if s in scripts), None)
    if not script:
        return {"ok": False, "error": f"{pkg_file} 无 dev/serve/start 脚本"}
    pm = "pnpm" if (root / "pnpm-lock.yaml").is_file() else ("yarn" if (root / "yarn.lock").is_file() else "npm")
    dev_cmd = [pm, "run", script] if script != "dev" else [pm, "dev"]
    port = 5173
    for env_name in (".env.development", ".env.local", ".env"):
        ef = root / env_name
        if ef.is_file():
            m = re.search(r"VITE_PORT\s*=\s*(\d+)", ef.read_text(encoding="utf-8", errors="ignore"))
            if m:
                port = int(m.group(1))
                break
    return {
        "ok": True, "dir": str(root), "package_manager": pm,
        "dev_command": dev_cmd, "install_command": [pm, "install"],
        "needs_install": not (root / "node_modules").is_dir(),
        "port": port, "proxy_targets": [], "warnings": [],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="spring-taybct 前后端服务精准重启")
    ap.add_argument("--backend-root", default="", help="后端项目根目录（cloud/single）")
    ap.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    ap.add_argument("--module-dir", default="", help="cloud 下要重启的业务模块目录（默认 *-module-business；支持逗号分隔多个）")
    ap.add_argument("--module-dirs", default="", help="cloud 下要重启的多个业务模块目录，逗号分隔（可混用相对项目根目录的相对路径）")
    ap.add_argument("--module-port", type=int, default=0, help="业务模块本地端口（默认读 application-dev.yml，business 默认 8106）")
    ap.add_argument("--restart-gateway", action="store_true", help="cloud 下重新构建并重启网关服务（本次新增/修改了网关路由或 knife4j OpenAPI 配置时必传，使新路由和文档生效）")
    ap.add_argument("--frontend-root", default="", help="前端项目目录（可与后端分开传入）")
    ap.add_argument("--init-skill", default="", help="spring-taybct-init 技能目录（用于 frontend_info 探测）")
    ap.add_argument("--only-frontend", action="store_true", help="只重启前端，不动后端")
    ap.add_argument("--only-backend", action="store_true", help="只重启后端，不动前端")
    ap.add_argument("--wait", type=int, default=180, help="后端模块端口就绪等待秒数")
    ap.add_argument("--frontend-wait", type=int, default=120)
    ap.add_argument("--offline", action="store_true", help="Maven/Gradle 构建使用离线模式")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    result: dict = {"ok": True}

    if not args.only_frontend:
        if not args.backend_root:
            print(json.dumps({"ok": False, "error": "重启后端必须传 --backend-root（或加 --only-frontend）"}, ensure_ascii=False))
            return 2
        backend_root = Path(args.backend_root).resolve()
        scaffold = args.scaffold or detect_scaffold(backend_root)
        if not scaffold:
            result["backend"] = {"ok": False, "error": f"无法识别项目架构（cloud/single）: {backend_root}"}
        elif scaffold == "cloud":
            result["backend"] = restart_cloud_backend(backend_root, args)
        else:
            result["backend"] = restart_single_backend(backend_root, args)
        if not result["backend"].get("ok"):
            result["ok"] = False

    if not args.only_backend:
        if not args.frontend_root:
            if args.only_frontend:
                result["frontend"] = {"ok": False, "error": "重启前端必须传 --frontend-root"}
                result["ok"] = False
            else:
                result["frontend"] = {"skipped": True, "reason": "未提供 --frontend-root"}
        else:
            result["frontend"] = restart_frontend(Path(args.frontend_root), args.init_skill, args.dry_run, args.frontend_wait)
            if not result["frontend"].get("ok"):
                result["ok"] = False

    out = json.dumps(result, ensure_ascii=False, indent=2)
    out_file = CACHE_ROOT / "last-restart-result.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(out, encoding="utf-8")
    print(out)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
