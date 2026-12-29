#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spring-taybct-code-maker 公共工具：下载缓存、进程/端口、Java 路径、Maven/Gradle 构建。"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

CACHE_ROOT = Path.home() / ".workbuddy" / ".cache" / "spring-taybct-code-maker"
GITEE_REPO = "taybct/spring-taybct-cloud"
GITEE_TPL_PREFIX = "spring-taybct-common/src/main/resources/MyBatisX/templates"

BACKEND_TPL_NAME = "Controller-Service-Mapper-MP3"
FRONTEND_TPL_MAP = {
    "gx-web-monorepo-template": "VUE3-TS-Template",
    "vue-pure-admin": "vue-pure-admin-template",
}

# 固定文件清单（避免 Gitee contents API 未认证限流；404 时再走 API 列表兜底）
TEMPLATE_FILES = {
    "Controller-Service-Mapper-MP3": [
        ".meta.xml", "addDTO.ftl", "controller.ftl", "domain.ftl",
        "mapperInterface.ftl", "mapperXml.ftl", "poiDTO.ftl", "poiVO.ftl",
        "queryBody.ftl", "queryDTO.ftl", "serviceImpl.ftl",
        "serviceInterface.ftl", "updateDTO.ftl",
    ],
    "VUE3-TS-Template": [
        ".meta.xml", "api.ftl", "domain.ftl", "edit.ftl",
        "index.ftl", "selectionExport.ftl", "types.ftl",
    ],
    "vue-pure-admin-template": [
        ".meta.xml", "api.ftl", "domain.ftl", "form.ftl", "hook.ftl",
        "index.ftl", "rule.ftl", "types.d.ftl", "types.ftl",
    ],
}

DEFAULT_BACKEND_SKILL = Path.home() / ".workbuddy" / "skills" / "spring-taybct-MybatisX-maker"
DEFAULT_INIT_SKILL = Path.home() / ".workbuddy" / "skills" / "spring-taybct-init"


def log(msg: str) -> None:
    print(msg, flush=True)


def http_get(url: str, timeout: int = 30, retries: int = 3) -> bytes:
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"下载失败 {url}: {last_err}")


def find_backend_maker_skill(explicit: str = "") -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_dir = os.environ.get("MYBATISX_MAKER_SKILL")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(DEFAULT_BACKEND_SKILL)
    candidates.append(Path(__file__).resolve().parents[1].parent / "spring-taybct-MybatisX-maker")
    for c in candidates:
        if (c / "scripts" / "run.py").is_file():
            return c.resolve()
    raise RuntimeError(
        "未找到 spring-taybct-MybatisX-maker 技能（需要其 scripts/run.py 等脚本）。"
        "请先安装该技能，或用 --maker-skill 指定目录；仓库位置："
        "https://gitee.com/taybct/taybct-skills/tree/main/skills/spring-taybct-MybatisX-maker"
    )


def find_init_skill(explicit: str = "") -> Path | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(DEFAULT_INIT_SKILL)
    for c in candidates:
        if (c / "scripts" / "frontend_info.py").is_file():
            return c.resolve()
    return None


def find_freemarker_classpath(maker_skill: Path) -> str:
    """复用 MybatisX-maker 的 FreeMarker 依赖缓存（没有时触发其 prepare_deps.py）。"""
    cache = Path.home() / ".workbuddy" / ".cache" / "spring-taybct-mybatisx-maker"
    cp_file = cache / "classpath.txt"
    if not cp_file.is_file():
        cmd([sys.executable, str(maker_skill / "scripts" / "prepare_deps.py")], check=True)
    deps = [p for p in cp_file.read_text(encoding="utf-8").split(os.pathsep) if p.strip()]
    # 只保留 FreeMarker jar 也可（prepare_deps 同时下 JDT），全部保留兼容 format.py
    deps = [p for p in deps if Path(p).is_file()]
    if not deps:
        raise RuntimeError(f"FreeMarker/JDT 依赖缓存无效: {cp_file}")
    return os.pathsep.join(deps)


def java_bin(name: str) -> str:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        cand = Path(java_home) / "bin" / (f"{name}.exe" if os.name == "nt" else name)
        if cand.is_file():
            return str(cand)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"未找到 {name}，请设置 JAVA_HOME 或将 JDK 21 加入 PATH")


def format_cmd_for_os(cmd: list[str]) -> list[str]:
    if os.name == "nt" and cmd:
        lower = cmd[0].lower()
        if lower.endswith((".cmd", ".bat")) or lower in ("npm", "pnpm", "yarn", "mvn"):
            return ["cmd", "/c"] + cmd
    return cmd


def cmd(args: list[str], cwd: Path | None = None, check: bool = False,
        capture: bool = False, timeout: int | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    full = format_cmd_for_os([str(a) for a in args])
    p = subprocess.run(
        full,
        cwd=str(cwd) if cwd else None,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    if check and p.returncode != 0:
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        raise RuntimeError(f"命令执行失败 (exit={p.returncode}): {' '.join(full)}\n{out[-3000:]}")
    return p


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def pid_alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        p = cmd(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"], capture=True, timeout=15)
        return str(pid) in (p.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def process_cmdline(pid: int) -> str:
    """读取进程命令行（仅用于判断是否为当前项目的 java 进程，避免误杀）。"""
    if not pid_alive(pid):
        return ""
    if os.name == "nt":
        ps = (
            f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"
        )
        p = cmd(["powershell", "-NoProfile", "-Command", ps], capture=True, timeout=20)
        return (p.stdout or "").strip()
    p = cmd(["ps", "-o", "args=", "-p", str(pid)], capture=True, timeout=10)
    return (p.stdout or "").strip()


def terminate_pid(pid: int) -> None:
    if not pid or not pid_alive(pid):
        return
    if os.name == "nt":
        cmd(["taskkill", "/F", "/T", "/PID", str(int(pid))], capture=True, timeout=30)
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
    deadline = time.time() + 8
    while time.time() < deadline:
        if not pid_alive(pid):
            return
        time.sleep(0.3)
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        pass


def pids_listening_on_port(port: int) -> list[int]:
    if not port:
        return []
    pids: set[int] = set()
    if os.name == "nt":
        p = cmd(["netstat", "-ano", "-p", "TCP"], capture=True, timeout=20)
        for line in (p.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[3].upper() == "LISTENING":
                local = parts[1]
                if local.rsplit(":", 1)[-1] == str(port):
                    try:
                        pids.add(int(parts[4]))
                    except ValueError:
                        pass
    else:
        p = cmd(["sh", "-c", f"lsof -nP -iTCP:{int(port)} -sTCP:LISTEN -t 2>/dev/null || true"], capture=True)
        for tok in (p.stdout or "").split():
            if tok.isdigit():
                pids.add(int(tok))
    return sorted(pids)


def find_gradle_root(module_dir: Path) -> Path | None:
    for parent in [module_dir, *module_dir.parents]:
        if (parent / "gradlew").is_file() or (parent / "gradlew.bat").is_file():
            return parent
    return None


def find_maven_cmd(root: Path) -> list[str] | None:
    mvn = shutil.which("mvn")
    if mvn:
        return [mvn]
    for name in ("mvnw.cmd", "mvnw"):
        wrapper = root / name
        if wrapper.is_file():
            return [str(wrapper)]
    return None


def module_rel_path(module_dir: Path, root: Path) -> str:
    return module_dir.resolve().relative_to(root.resolve()).as_posix()


def detect_base_package(module_dir: Path) -> str | None:
    java_root = module_dir / "src" / "main" / "java"
    if not java_root.is_dir():
        return None
    apps = sorted(java_root.rglob("*Application.java"))
    # 优先模块自身的业务启动类（RunApplication / BusinessApplication），排除框架其他测试类
    for app in apps:
        name = app.name
        if name in ("RunApplication.java", "BusinessApplication.java", "Application.java"):
            m = re_search_package(app)
            if m:
                return m
    for app in apps:
        m = re_search_package(app)
        if m:
            return m
    return None


def re_search_package(path: Path) -> str | None:
    import re
    text = path.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"^package\s+([\w.]+)\s*;", text, re.M)
    return m.group(1) if m else None


def load_ports_state(project_root: Path) -> dict:
    p = project_root / ".taybct" / "ports.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def middleware_jvm_args(project_root: Path, scaffold: str) -> list[str]:
    ports = load_ports_state(project_root)
    args: list[str] = []
    if scaffold == "cloud" and ports.get("nacos") and int(ports["nacos"]) != 8848:
        addr = f"127.0.0.1:{ports['nacos']}"
        args.append(f"-Dspring.cloud.nacos.config.server-addr={addr}")
        args.append(f"-Dspring.cloud.nacos.discovery.server-addr={addr}")
    if ports.get("redis") and int(ports["redis"]) != 6379:
        args.append(f"-Dspring.data.redis.port={ports['redis']}")
    if ports.get("rabbitmq") and int(ports["rabbitmq"]) != 5672:
        args.append(f"-Dspring.rabbitmq.port={ports['rabbitmq']}")
    if ports.get("elasticsearch") and int(ports["elasticsearch"]) != 9200:
        args.append(f"-Dspring.elasticsearch.uris=http://127.0.0.1:{ports['elasticsearch']}")
    return args


def default_db_port(project_root: Path | None, db_type: str) -> int:
    if project_root:
        ports = load_ports_state(project_root)
        key = "postgres" if db_type == "pg" else "mysql"
        if ports.get(key):
            return int(ports[key])
    return 5432 if db_type == "pg" else 3306


def detect_scaffold(project_root: Path) -> str | None:
    spec = project_root / "spec" / "framework-spec.json"
    if spec.is_file():
        try:
            data = json.loads(spec.read_text(encoding="utf-8"))
            sc = ((data.get("framework") or {}).get("scaffold") or "").lower()
            if sc in ("cloud", "single"):
                return sc
        except Exception:  # noqa: BLE001
            pass
    has_cloud_modules = bool(list(project_root.glob("*-modules/*-module-system"))) or (project_root / "spring-taybct-modules").is_dir()
    has_single_run = (project_root / "run" / "pom.xml").is_file() or (project_root / "run" / "build.gradle").is_file()
    if has_single_run and not has_cloud_modules:
        return "single"
    if has_cloud_modules:
        return "cloud"
    return None
