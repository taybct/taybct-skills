#!/usr/bin/env python3
"""前端打包：只读探测打包配置（优先 config.json，兼容 .env.* 与 build 脚本）→ 执行构建 → 收集 dist 并打成 zip。

只依赖 Python 标准库；不改写前端源码配置。修改前端项目文件前请先在项目中新建本地分支。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".idea", ".vscode", "dist", "build", ".output", ".turbo", ".cache"}
WINDOWS = os.name == "nt"
ENV_KEYS = ("VITE_APP_BASE_API", "VITE_API_BASE_URL", "VITE_PUBLIC_PATH", "VITE_BASE_PATH", "VITE_OUT_DIR")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_json(path: Path):
    try:
        return json.loads(read_text(path))
    except (json.JSONDecodeError, OSError):
        return None


def run_cmd(args: list[str], cwd: Path, env_extra: dict | None = None, timeout: int = 1800) -> tuple[int, str]:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    if WINDOWS:
        line = subprocess.list2cmdline(args)
        proc = subprocess.run(["cmd", "/c", line], cwd=cwd, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    else:
        proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    return proc.returncode, ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()


def tool_version(exe: str) -> str:
    code, out = run_cmd([exe, "--version"], Path.cwd(), timeout=30)
    if code != 0:
        return ""
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    return lines[-1][:40] if lines else ""


def find_candidates(root: Path) -> list[Path]:
    if (root / "package.json").is_file():
        return [root]
    found: list[Path] = []
    search_parents = [root, root / "apps", root / "packages", root / "ui", root / "frontend", root / "web"]
    for parent in search_parents:
        if not parent.is_dir():
            continue
        for child in sorted(parent.iterdir()):
            if child.is_dir() and child.name not in SKIP_DIRS and (child / "package.json").is_file():
                pkg = load_json(child / "package.json") or {}
                scripts = pkg.get("scripts") or {}
                if any(k.startswith("build") or k == "web:build" for k in scripts):
                    found.append(child)
    return sorted(set(found))


def detect_pm(target: Path, root: Path, pkg: dict) -> str:
    pm_field = str(pkg.get("packageManager") or "")
    for name in ("pnpm", "yarn", "bun", "npm"):
        if pm_field.startswith(name):
            return name
    for base in (target, root):
        if (base / "pnpm-lock.yaml").is_file() or (base / "pnpm-workspace.yaml").is_file():
            return "pnpm"
        if (base / "yarn.lock").is_file():
            return "yarn"
        if (base / "bun.lockb").is_file() or (base / "bun.lock").is_file():
            return "bun"
    return "npm"


def parse_env_file(path: Path) -> dict:
    result: dict[str, str] = {}
    for raw in read_text(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key in ENV_KEYS:
            result[key] = val
    return result


def brief_from_dict(d: dict, max_items: int = 4) -> str:
    if not isinstance(d, dict):
        return str(d)[:80]
    preferred = ("baseURL", "baseUrl", "api", "apiUrl", "url", "apiBase", "baseApi", "title", "env", "mode", "outDir")
    parts: list[str] = []
    used: set[str] = set()
    for k in preferred:
        if k in d and isinstance(d[k], (str, int, bool)):
            parts.append(f"{k}={d[k]}")
            used.add(k)
            if len(parts) >= max_items:
                return "; ".join(parts)
    for k, v in d.items():
        if k not in used and isinstance(v, (str, int, bool)) and len(str(v)) <= 50:
            parts.append(f"{k}={v}")
        if len(parts) >= max_items:
            break
    return "; ".join(parts) or "自定义配置对象"


def extract_config_json_options(root: Path) -> tuple[list[Path], list[dict]]:
    candidates: list[Path] = []
    for p in [root / "config.json", root / "public" / "config.json",
              *sorted(root.glob("apps/*/config.json")), *sorted(root.glob("packages/*/config.json"))]:
        if p.is_file() and p not in candidates:
            candidates.append(p)
    options: list[dict] = []
    files: list[Path] = []
    for cf in candidates:
        data = load_json(cf)
        if data is None:
            continue
        files.append(cf)
        rel = str(cf.relative_to(root)).replace("\\", "/")
        entries: list[tuple[str, object]] = []
        if isinstance(data, dict):
            container = None
            for key in ("environments", "configs", "builds", "profiles", "modes", "env"):
                if isinstance(data.get(key), dict) and data[key]:
                    container = data[key]
                    break
            if container is not None:
                entries = list(container.items())
            elif data and sum(1 for v in data.values() if isinstance(v, dict)) >= max(1, len(data) // 2):
                entries = [(k, v) for k, v in data.items() if isinstance(v, (dict, str, int, list))]
            else:
                entries = [("default", data)]
        elif isinstance(data, list):
            for i, item in enumerate(data):
                if isinstance(item, dict):
                    name = str(item.get("name") or item.get("id") or item.get("env") or item.get("key") or item.get("label") or f"item{i + 1}")
                    entries.append((name, item))
                else:
                    entries.append((str(item), item))
        for name, value in entries:
            extra: dict = value if isinstance(value, dict) else {}
            options.append({
                "kind": "config-json",
                "id": str(name),
                "label": f"{name}（config.json: {brief_from_dict(value)}）" if name != "default" else f"default（config.json 当前配置）",
                "file": rel,
                "detail": extra if extra else ({"value": value} if not isinstance(value, (dict, list)) else {}),
            })
    return files, options


def inspect_frontend(root: Path) -> dict:
    result: dict = {
        "frontend_root": str(root), "status": "ok", "candidates": [],
        "package_json": "", "package_manager": "", "engines": {}, "scripts": {},
        "node_version": tool_version("node"), "pm_version": "",
        "node_modules_present": False, "config_json_files": [], "options": [],
        "default_script": "",
    }
    cands = find_candidates(root)
    if not cands:
        result["status"] = "not_frontend"
        return result
    if len(cands) > 1:
        result["status"] = "need_subdir"
        result["candidates"] = [str(p) for p in cands]
        return result
    target = cands[0]
    pkg = load_json(target / "package.json") or {}
    scripts = pkg.get("scripts") or {}
    pm = detect_pm(target, root, pkg)
    result.update({
        "package_json": str(target / "package.json"),
        "package_manager": pm,
        "pm_version": tool_version(pm),
        "engines": pkg.get("engines") or {},
        "scripts": scripts,
        "node_modules_present": (target / "node_modules").is_dir() or (root / "node_modules").is_dir(),
    })
    # 若 monorepo 根脚本形如 web:build，确定默认构建脚本
    build_scripts = [k for k in scripts if k.startswith("build") or k == "web:build"]
    default_script = "web:build" if "web:build" in scripts else ("build" if "build" in scripts else (build_scripts[0] if build_scripts else ""))
    result["default_script"] = default_script

    options: list[dict] = []
    cf_files, cf_opts = extract_config_json_options(root)
    result["config_json_files"] = [str(p.relative_to(root)).replace("\\", "/") for p in cf_files]
    options.extend(cf_opts)

    env_files = [p for base in [target, root] if base.is_dir() for p in sorted(base.glob(".env.*")) if p.is_file()]
    env_summary: dict[str, dict] = {}
    for ef in env_files:
        mode = ef.name[len(".env."):]
        if mode.startswith(".") or mode == "local":
            continue
        info = parse_env_file(ef)
        rel = str(ef.relative_to(root)).replace("\\", "/")
        env_summary[mode] = info
        if mode not in ("development",):
            options.append({
                "kind": "env",
                "id": mode,
                "label": f"{mode}（{rel}" + (f": {brief_from_dict(info)}" if info else "") + "）",
                "file": rel,
                "detail": info,
            })

    for name in build_scripts:
        options.append({
            "kind": "script", "id": name, "label": f"脚本 {pm} run {name}（{scripts[name]}）",
            "file": str(target / "package.json"), "detail": {"script": name},
        })

    seen: set[tuple[str, str]] = set()
    dedup: list[dict] = []
    for o in options:
        key = (o["kind"], o["id"])
        if key not in seen:
            seen.add(key)
            dedup.append(o)
    result["options"] = dedup
    result["env_summary"] = env_summary
    result["package_dir"] = str(target)
    result["package_name"] = pkg.get("name", target.name)
    return result


def resolve_build(fe_info: dict, config_id: str, config_kind: str) -> tuple[str, list[str], dict, str, str]:
    """返回 (package_dir, cmd, env_extra, kind_used, id_used)。"""
    scripts = fe_info.get("scripts", {})
    pm = fe_info.get("package_manager", "npm")
    default_script = fe_info.get("default_script") or "build"
    target = Path(fe_info.get("package_dir") or Path(fe_info["frontend_root"]))

    chosen: dict = {}
    kind = config_kind
    if not config_id:
        # 未指定配置时：若只有一个 config-json 配置项则用它，否则用默认 build 脚本
        cf_opts = [o for o in fe_info.get("options", []) if o["kind"] == "config-json"]
        if config_kind == "auto" and len(cf_opts) == 1:
            chosen = cf_opts[0]
            kind, config_id = "config-json", cf_opts[0]["id"]
        else:
            kind = "script"
            config_id = default_script
    if not chosen:
        matches = [o for o in fe_info.get("options", []) if o["kind"] == kind and o["id"] == config_id]
        if not matches and kind != "auto":
            matches = [o for o in fe_info.get("options", []) if o["id"] == config_id]
        if matches:
            chosen = matches[0]
            kind = chosen["kind"]
            config_id = chosen["id"]
        else:
            kind = "script" if config_id in scripts else kind

    env_extra: dict[str, str] = {}
    extra_args: list[str] = []
    detail = chosen.get("detail") or {}

    def script_for_mode(mode: str) -> str:
        cand = f"build:{mode}"
        if cand in scripts:
            return cand
        return default_script

    if kind == "script":
        sname = config_id if config_id in scripts else default_script
        cmd = [pm, "run", sname]
        # 部分脚本是 pnpm --filter 形式，其内部已指向子包
        if pm == "npm" and sname.startswith("web:") and target / "apps" != target:
            pass
        return str(target), cmd, env_extra, kind, sname

    if kind == "env":
        mode = str(detail.get("mode") or config_id)
        sname = script_for_mode(mode)
        cmd = [pm, "run", sname]
        if sname == "build" and mode != "production":
            extra_args = ["--", "--mode", mode]
        cmd += extra_args
        return str(target), cmd, env_extra, kind, mode

    # config-json
    if isinstance(detail, dict) and detail.get("script") and detail["script"] in scripts:
        cmd = [pm, "run", str(detail["script"])]
    else:
        sname = script_for_mode(config_id) if config_id != "default" else default_script
        cmd = [pm, "run", sname]
        if sname == "build" and config_id not in ("default", "production"):
            cmd += ["--", "--mode", config_id]
    env_extra = {
        "TAYBCT_BUILD_CONFIG": config_id,
        "BUILD_ENV": config_id,
        "VITE_BUILD_CONFIG": config_id,
    }
    return str(target), cmd, env_extra, kind, config_id


def sub_package_dir(pkg_dir: Path, scripts: dict) -> Path:
    script_text = " ".join(str(v) for v in scripts.values())
    fm = re.search(r"--filter[=\s]+([^\s;&]+)", script_text)
    if fm:
        token = fm.group(1).lstrip("=")
        if token.startswith("./") or "/" in token:
            cand_sub = (pkg_dir / token).resolve()
            if cand_sub.is_dir():
                return cand_sub
    return pkg_dir


def collect_env_for_build(pkg_dir: Path, scripts: dict, chosen_kind: str, chosen_id: str,
                          cmd: list[str], fe_info: dict) -> dict:
    sub_dir = sub_package_dir(pkg_dir, scripts)
    mode = chosen_id if chosen_kind == "env" else ""
    if "--mode" in cmd:
        mode = cmd[cmd.index("--mode") + 1]
    merged: dict[str, str] = {}
    for ef in (sub_dir / ".env", pkg_dir / ".env", pkg_dir / ".env.production", sub_dir / ".env.production"):
        if ef.is_file():
            merged.update(parse_env_file(ef))
    if mode:
        for base in (sub_dir, pkg_dir):
            ef = base / f".env.{mode}"
            if ef.is_file():
                merged.update(parse_env_file(ef))
    for o in fe_info.get("options", []):
        if o["id"] == chosen_id and isinstance(o.get("detail"), dict):
            for k in ENV_KEYS:
                if k in o["detail"] and o["detail"][k]:
                    merged[k] = str(o["detail"][k])
    return merged


def resolve_out_dir(root: Path, pkg_dir: Path, chosen_kind: str, chosen_id: str,
                    cmd: list[str], scripts: dict, fe_info: dict) -> Path:
    # 0) 解析 monorepo 子包目录
    sub_dir = sub_package_dir(pkg_dir, scripts)
    # 1) 选项详情中的 outDir（以实际构建子包目录为基准）
    for o in fe_info.get("options", []):
        if o["id"] == chosen_id and isinstance(o.get("detail"), dict) and o["detail"].get("outDir"):
            val = str(o["detail"]["outDir"])
            p = Path(val)
            return (p if p.is_absolute() else (sub_dir / p)).resolve()
    # 3) env 文件中的 VITE_OUT_DIR（按命令中的 --mode 或选中的 env 名，以实际子包为基准）
    mode = chosen_id if chosen_kind == "env" else "production"
    if "--mode" in cmd:
        mode = cmd[cmd.index("--mode") + 1]
    for env_name in (f".env.{mode}", ".env.production", ".env"):
        ef = sub_dir / env_name
        if ef.is_file():
            info = parse_env_file(ef)
            if info.get("VITE_OUT_DIR"):
                return (sub_dir / info["VITE_OUT_DIR"]).resolve()
    # 4) 脚本内容中的 --outDir
    m = re.search(r"--outDir[=\s]+([^\s;&]+)", script_text)
    if m:
        return (sub_dir / m.group(1)).resolve()
    # 5) 默认 dist
    return sub_dir / "dist"


def find_dist_dir(candidate: Path, root: Path, since: float | None) -> Path | None:
    def has_index(d: Path) -> bool:
        return (d / "index.html").is_file()

    if candidate.is_dir():
        if has_index(candidate):
            return candidate
        subs = [p for p in sorted(candidate.iterdir()) if p.is_dir() and has_index(p)]
        if len(subs) == 1:
            return subs[0]
    # 兜底：在常见输出位置找本次构建后更新的含 index.html 目录
    pools = [root / "dist", root / "build", root]
    found: list[Path] = []
    for pool in pools:
        if not pool.is_dir():
            continue
        for d, dirnames, filenames in os.walk(pool):
            dirnames[:] = [x for x in dirnames if x not in ("node_modules", ".git")]
            if "index.html" in filenames:
                p = Path(d)
                if since is None or (p / "index.html").stat().st_mtime >= since - 2:
                    found.append(p)
    return sorted(set(found), key=lambda p: len(str(p)))[0] if found else None


def collect_frontend(dist: Path, out: Path, name_hint: str) -> dict:
    safe_name = re.sub(r"[^\w.-]+", "-", name_hint).strip("-") or "frontend"
    dest = out / f"{safe_name}-dist"
    zip_path = out / f"{safe_name}-dist.zip"
    # 目录副本覆盖式更新（不整目录 rmtree，避免触发批量删除保护）；
    # zip 直接从源 dist 打包（源 dist 由构建命令产出，天然干净无旧 hash 残留）
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist, dest, dirs_exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(dist.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=str(p.relative_to(dist)).replace("\\", "/"))
    file_count = sum(1 for p in dist.rglob("*") if p.is_file())
    return {
        "name": safe_name,
        "source_dist": str(dist),
        "delivered_dir": str(dest),
        "zip_path": str(zip_path),
        "size_bytes": zip_path.stat().st_size,
        "file_count": file_count,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True, help="前端项目目录（或含前端子目录的项目根目录）")
    ap.add_argument("--config", default="", help="选中的打包配置 id（config.json 的 key、env mode 或脚本名）")
    ap.add_argument("--config-kind", choices=["auto", "config-json", "env", "script"], default="auto")
    ap.add_argument("--install", choices=["auto", "always", "skip"], default="auto", help="依赖安装策略")
    ap.add_argument("--out", required=True, help="产物交付目录（与后端 jar 同一目录）")
    ap.add_argument("--json-out", help="JSON 报告输出路径")
    ap.add_argument("--inspect-only", action="store_true", help="只探测配置与环境，不构建")
    ap.add_argument("--dry-run", action="store_true", help="只生成构建命令，不执行")
    ap.add_argument("--collect-only", action="store_true", help="跳过构建，只收集已有 dist")
    args = ap.parse_args()

    root = Path(args.dir).expanduser().resolve()
    if not root.is_dir():
        print(f"ERROR: 前端目录不存在: {root}", file=sys.stderr)
        return 2

    fe_info = inspect_frontend(root)
    report: dict = {
        "status": "ok", "inspect": fe_info, "selected_config": None, "install_command": [],
        "build_command": [], "work_dir": "", "log_tail": "", "artifact": None, "warnings": [],
    }
    out = Path(args.out).expanduser().resolve()

    if fe_info["status"] != "ok":
        report["status"] = fe_info["status"]
    elif args.inspect_only:
        report["status"] = "inspect_only"
    else:
        pkg_dir_str, cmd, env_extra, kind_used, id_used = resolve_build(fe_info, args.config, args.config_kind)
        pkg_dir = Path(pkg_dir_str)
        report["work_dir"] = str(pkg_dir)
        report["selected_config"] = {"kind": kind_used, "id": id_used, "config": args.config}
        report["build_command"] = cmd
        pm = fe_info["package_manager"]
        need_install = args.install == "always" or (args.install == "auto" and not fe_info["node_modules_present"])
        if need_install:
            report["install_command"] = [pm, "install"]
        if args.dry_run:
            report["status"] = "dry_run"
        else:
            out.mkdir(parents=True, exist_ok=True)
            if report["install_command"]:
                code, log = run_cmd(report["install_command"], pkg_dir)
                report["install_log_tail"] = "\n".join(log.splitlines()[-40:])
                if code != 0:
                    report["status"] = "install_failed"
                    report["log_tail"] = report["install_log_tail"]
            if report["status"] == "ok" and not args.collect_only:
                since = time.time() - 1
                code, log = run_cmd(cmd, pkg_dir, env_extra=env_extra)
                report["log_tail"] = "\n".join(log.splitlines()[-60:])
                if code != 0:
                    report["status"] = "build_failed"
                else:
                    cand = resolve_out_dir(root, pkg_dir, kind_used, id_used, cmd, fe_info.get("scripts", {}), fe_info)
                    dist = find_dist_dir(cand, root, since)
                    if not dist:
                        report["status"] = "no_dist"
                    else:
                        env_sum = collect_env_for_build(pkg_dir, fe_info.get("scripts", {}), kind_used, id_used, cmd, fe_info)
                        name_hint = pkg_dir.name if pkg_dir.name not in ("web", "app", "admin") else root.name
                        report["artifact"] = collect_frontend(dist, out, name_hint)
                        report["artifact"]["base_api"] = env_sum.get("VITE_APP_BASE_API", "")
                        report["artifact"]["api_prefix"] = env_sum.get("VITE_API_BASE_URL", "")
                        report["artifact"]["public_path"] = (env_sum.get("VITE_PUBLIC_PATH") or env_sum.get("VITE_BASE_PATH") or "")
            elif report["status"] == "ok" and args.collect_only:
                cand = resolve_out_dir(root, pkg_dir, kind_used, id_used, cmd, fe_info.get("scripts", {}), fe_info)
                dist = find_dist_dir(cand, root, None)
                if not dist:
                    report["status"] = "no_dist"
                else:
                    env_sum = collect_env_for_build(pkg_dir, fe_info.get("scripts", {}), kind_used, id_used, cmd, fe_info)
                    name_hint = pkg_dir.name if pkg_dir.name not in ("web", "app", "admin") else root.name
                    report["artifact"] = collect_frontend(dist, out, name_hint)
                    report["artifact"]["base_api"] = env_sum.get("VITE_APP_BASE_API", "")
                    report["artifact"]["api_prefix"] = env_sum.get("VITE_API_BASE_URL", "")
                    report["artifact"]["public_path"] = (env_sum.get("VITE_PUBLIC_PATH") or env_sum.get("VITE_BASE_PATH") or "")

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        p = Path(args.json_out).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(text)
    return 0 if report["status"] in ("ok", "inspect_only", "dry_run") else 1


if __name__ == "__main__":
    raise SystemExit(main())
