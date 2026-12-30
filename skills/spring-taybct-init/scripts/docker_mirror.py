#!/usr/bin/env python3
"""检查并配置 Docker 国内镜像加速源（daemon.json 的 registry-mirrors）。

默认只读检查并打印计划，不修改任何文件；只有显式传入 --yes 时才会：
  1. 备份现有 daemon.json（daemon.json.bak-时间戳）
  2. 合并写入 registry-mirrors（可达的国内镜像站在前，保留用户已有配置与其他字段）
  3. 可选 --restart 尝试重启 Docker 并用 `docker info` 校验是否生效

用法:
  python docker_mirror.py --json                     # 只读检查，输出当前状态与建议
  python docker_mirror.py --json --yes               # 备份并写入配置
  python docker_mirror.py --json --yes --restart     # 写入并尝试重启 Docker
  python docker_mirror.py --mirrors https://a.example,https://b.example --yes
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# 候选国内镜像站（按顺序探测，取可达者写入；可按需通过 --mirrors 覆盖）
DEFAULT_MIRRORS = [
    "https://docker.m.daocloud.io",
    "https://docker.1ms.run",
    "https://docker.xuanyuan.me",
    "https://docker.1panel.live",
    "https://dockerproxy.net",
    "https://hub.rat.dev",
]

FALLBACK_COUNT = 3


def detect_os():
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def docker_config_path(os_kind=None):
    os_kind = os_kind or detect_os()
    docker_config_dir = os.environ.get("DOCKER_CONFIG", "").strip()
    if os_kind == "linux":
        if docker_config_dir:
            return Path(docker_config_dir).expanduser() / "daemon.json"
        return Path("/etc/docker/daemon.json")
    base = Path(docker_config_dir).expanduser() if docker_config_dir else (Path.home() / ".docker")
    return base / "daemon.json"


def normalize_mirror(url):
    url = str(url or "").strip().strip("'\"")
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    return url.rstrip("/")


def read_config(path):
    """返回 (dict, error)。文件不存在或为空视为空配置。"""
    path = Path(path)
    if not path.is_file():
        return {}, None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return {}, "无法读取 %s：%s" % (path, exc)
    if not text.strip():
        return {}, None
    try:
        data = json.loads(text)
    except Exception as exc:
        return {}, "%s 不是合法 JSON（%s）；请先手工修复，脚本不会覆盖" % (path, exc)
    if not isinstance(data, dict):
        return {}, "%s 顶层必须是 JSON 对象" % path
    return data, None


def read_mirrors(path=None):
    path = Path(path) if path else docker_config_path()
    data, err = read_config(path)
    if err:
        return []
    mirrors = data.get("registry-mirrors") or []
    if not isinstance(mirrors, list):
        return []
    result = []
    for item in mirrors:
        value = normalize_mirror(item)
        if value and value not in result:
            result.append(value)
    return result


def has_domestic_mirror(mirrors, candidates=None):
    candidates = set(normalize_mirror(x) for x in (candidates or DEFAULT_MIRRORS))
    return any(m in candidates for m in mirrors)


def probe_mirror(url, timeout=4.0):
    """探测镜像站是否可达：/v2/ 返回 200/401/403/429 均视为服务可达。"""
    req = urllib.request.Request(
        url.rstrip("/") + "/v2/",
        headers={"User-Agent": "spring-taybct-init/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        return exc.code in (200, 401, 403, 429)
    except Exception:
        return False


def _run(cmd, timeout=25):
    cmd = [str(x) for x in cmd]
    if os.name == "nt" and cmd and cmd[0].lower().endswith((".cmd", ".bat")):
        cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", cmd[0]] + cmd[1:]
    try:
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "")
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, "未找到命令: %s" % cmd[0]
    except Exception as exc:
        return -1, str(exc)


def docker_info(os_kind):
    """读取 docker info：是否安装、守护进程是否就绪、当前生效的 Registry Mirrors。"""
    path = shutil.which("docker")
    info = {
        "installed": bool(path),
        "path": path or "",
        "daemon_ok": False,
        "mirrors": [],
        "detail": "",
    }
    if not path:
        info["detail"] = "未找到 docker 命令"
        return info
    rc, out = _run([path, "info"], timeout=30)
    info["daemon_ok"] = rc == 0
    if rc != 0:
        lines = [x.strip() for x in (out or "").splitlines() if x.strip()]
        info["detail"] = lines[-1] if lines else "docker info 失败"
        return info
    mirrors = []
    capture = False
    for line in (out or "").splitlines():
        if "Registry Mirrors" in line:
            capture = True
            rest = line.split(":", 1)[1].strip() if ":" in line else ""
            if rest:
                mirrors.append(normalize_mirror(rest))
            continue
        if capture:
            stripped = line.strip()
            if stripped.startswith("http://") or stripped.startswith("https://"):
                value = normalize_mirror(stripped)
                if value and value not in mirrors:
                    mirrors.append(value)
            elif stripped:
                capture = False
    info["mirrors"] = mirrors
    return info


def wait_docker_ready(timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if docker_info()["daemon_ok"]:
            return True
        time.sleep(2)
    return False


def try_restart(os_kind):
    """尝试重启 Docker 守护进程；失败时返回手动操作提示。"""
    docker = shutil.which("docker")
    if os_kind in ("windows", "macos") and docker:
        # 新版 Docker Desktop 提供 `docker desktop restart`
        rc, out = _run([docker, "desktop", "restart"], timeout=120)
        if rc == 0 and wait_docker_ready(90):
            return True, "已通过 `docker desktop restart` 重启 Docker 并等待就绪"
    if os_kind == "linux":
        systemctl = shutil.which("systemctl")
        if systemctl:
            is_root = hasattr(os, "geteuid") and os.geteuid() == 0
            cmd = [systemctl, "restart", "docker"]
            if not is_root:
                sudo = shutil.which("sudo")
                if sudo:
                    cmd = [sudo, "-n"] + cmd
            rc, out = _run(cmd, timeout=120)
            if rc == 0 and wait_docker_ready(90):
                return True, "已通过 `systemctl restart docker` 重启 Docker 并等待就绪"
    if os_kind in ("windows", "macos"):
        hint = "请退出并重新启动 Docker Desktop（或执行 `docker desktop restart`），等待 `docker info` 成功"
    else:
        hint = "请执行 `sudo systemctl restart docker`（或 `sudo service docker restart`），等待 `docker info` 成功"
    return False, hint


def apply_config(path, mirrors):
    """备份并写入配置，保留除 registry-mirrors 外的其他字段。"""
    path = Path(path)
    data, err = read_config(path)
    if err:
        raise RuntimeError(err)
    backup = None
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(path.name + ".bak-" + stamp)
        shutil.copy2(path, backup)
    data["registry-mirrors"] = mirrors
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return backup


def main(argv=None):
    parser = argparse.ArgumentParser(description="检查/配置 Docker 国内镜像加速源（默认只读，--yes 才写入）")
    parser.add_argument("--mirrors", default="", help="自定义候选镜像站（逗号分隔；默认使用内置候选列表）")
    parser.add_argument("--yes", action="store_true", help="确认写入 daemon.json（写入前自动备份）")
    parser.add_argument("--add", action="store_true", help="已配置国内镜像源时仍追加探测到的其他可达候选源")
    parser.add_argument("--restart", action="store_true", help="写入后尝试重启 Docker（配合 --yes）")
    parser.add_argument("--no-probe", action="store_true", help="不探测镜像站可达性，直接使用候选列表")
    parser.add_argument("--probe-timeout", type=float, default=4.0, help="单个镜像站探测超时秒数（默认 4）")
    parser.add_argument("--record", default="", help="AI 操作记录 id/路径（写入配置后自动写入留痕）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    os_kind = detect_os()
    config_path = docker_config_path(os_kind)
    warnings = []

    if args.mirrors.strip():
        candidates = []
        for raw in args.mirrors.split(","):
            value = normalize_mirror(raw)
            if value and value not in candidates:
                candidates.append(value)
    else:
        candidates = list(DEFAULT_MIRRORS)

    data, cfg_err = read_config(config_path)
    if cfg_err:
        payload = {
            "ok": False,
            "os": os_kind,
            "config_path": str(config_path),
            "error": cfg_err,
            "warnings": ["现有 daemon.json 无法解析，脚本不会覆盖；请手动修复或合并 registry-mirrors 后重试"],
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % cfg_err)
        return 1

    existing = read_mirrors(config_path)
    existing_before = list(existing)
    existed_before_file = config_path.is_file()

    reachable = []
    unreachable = []
    if args.no_probe:
        reachable = [m for m in candidates if m not in existing]
    else:
        for mirror in candidates:
            if mirror in existing:
                continue
            if probe_mirror(mirror, timeout=args.probe_timeout):
                reachable.append(mirror)
            else:
                unreachable.append(mirror)
        if not reachable and not existing:
            warnings.append(
                "所有候选镜像源探测失败（可能当前无网络或镜像站限制探测），仍将写入默认前 %d 个候选源" % FALLBACK_COUNT
            )
            reachable = candidates[:FALLBACK_COUNT]

    final_mirrors = []
    for mirror in reachable + existing:
        if mirror not in final_mirrors:
            final_mirrors.append(mirror)

    changed = final_mirrors != existing
    domestic_before = has_domestic_mirror(existing, candidates)
    action_needed = bool(changed and (not domestic_before or args.add))
    written = False
    backup = None
    restart_attempted = False
    restart_ok = False
    restart_message = ""

    if args.yes and action_needed:
        try:
            backup = apply_config(config_path, final_mirrors)
            written = True
        except PermissionError:
            payload = {
                "ok": False,
                "os": os_kind,
                "config_path": str(config_path),
                "existing_mirrors": existing,
                "selected_mirrors": final_mirrors,
                "error": "没有权限写入 %s；请以管理员/root 权限执行，或按 next_steps 手动合并配置" % config_path,
                "next_steps": [
                    "手动编辑 %s，加入 \"registry-mirrors\": %s" % (config_path, json.dumps(final_mirrors, ensure_ascii=False)),
                ],
            }
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print("[ERROR] %s" % payload["error"])
            return 1
        except Exception as exc:
            payload = {"ok": False, "os": os_kind, "config_path": str(config_path), "error": str(exc)}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print("[ERROR] %s" % exc)
            return 1
        existing = read_mirrors(config_path)

    if args.yes and args.restart and written:
        restart_attempted = True
        restart_ok, restart_message = try_restart(os_kind)

    docker = docker_info(os_kind)
    configured = has_domestic_mirror(existing, candidates)
    daemon_mirrors = set(docker.get("mirrors") or [])
    selected_set = set(final_mirrors)
    daemon_applied = bool(daemon_mirrors and selected_set and daemon_mirrors.intersection(selected_set))
    restart_required = bool((written or (action_needed and args.yes)) and docker.get("daemon_ok") and not daemon_applied)

    if os_kind in ("windows", "macos"):
        manual_restart = "退出并重新启动 Docker Desktop（或执行 `docker desktop restart`），等待 `docker info` 成功"
    else:
        manual_restart = "执行 `sudo systemctl restart docker`（或 `sudo service docker restart`），等待 `docker info` 成功"

    next_steps = []
    if not args.yes and action_needed:
        next_steps.append(
            "确认后执行：python %s --yes --restart --json" % Path(__file__).name
        )
    if domestic_before and not args.add:
        next_steps.append(
            "已配置国内镜像源，无需修改；若 init 仍慢，可用 --add 追加探测到的其他可达候选源，或用 --mirrors 指定镜像站"
        )
    if written and restart_required and not restart_ok:
        next_steps.append(manual_restart)
    if restart_required and not written and not args.restart:
        next_steps.append("配置已存在但 Docker 守护进程尚未生效：" + manual_restart)
    if action_needed and not written:
        next_steps.append("写入前会自动备份原 daemon.json（daemon.json.bak-时间戳），并保留其他字段")
    if not docker.get("daemon_ok"):
        next_steps.append("Docker 守护进程当前不可用：%s" % (docker.get("detail") or "请启动 Docker"))
    if args.yes and written and not restart_required:
        next_steps.append("镜像源已生效；后续 init 拉取镜像会优先走上述镜像站")
    elif args.yes and written and restart_required and not next_steps:
        next_steps.append(manual_restart)

    result = {
        "ok": True,
        "os": os_kind,
        "config_path": str(config_path),
        "existing_mirrors": read_mirrors(config_path),
        "candidates": candidates,
        "reachable_mirrors": reachable,
        "unreachable_mirrors": unreachable,
        "selected_mirrors": final_mirrors,
        "configured": configured,
        "domestic_configured_before": domestic_before,
        "changed": changed,
        "action_needed": action_needed,
        "written": written,
        "backup_path": str(backup) if backup else "",
        "docker_installed": docker.get("installed", False),
        "docker_daemon_ok": docker.get("daemon_ok", False),
        "daemon_mirrors": docker.get("mirrors") or [],
        "daemon_applied": daemon_applied,
        "restart_required": restart_required,
        "restart_attempted": restart_attempted,
        "restart_ok": restart_ok,
        "restart_message": restart_message,
        "warnings": warnings,
        "next_steps": next_steps,
    }

    recorded = False
    if args.record and written:
        try:
            import ai_record
            ev = ai_record.safe_append_event(
                args.record, category="docker-config", action="update", target=str(config_path),
                by_ai=True, pre_existing=existed_before_file,
                detail={
                    "path": str(config_path),
                    "existed_before": existed_before_file,
                    "mirrors_before": existing_before,
                    "mirrors_after": final_mirrors,
                    "backup_path": str(backup) if backup else "",
                    "restart_attempted": restart_attempted,
                    "restart_ok": restart_ok,
                },
                rollback={
                    "type": "restore-file",
                    "path": str(config_path),
                    "existed_before": existed_before_file,
                    "backup_path": str(backup) if backup else "",
                    "note": "恢复 AI 写入前的 daemon.json（若原本不存在则删除该文件）并重启 Docker",
                },
            )
            recorded = ev is not None
        except Exception as exc:
            warnings.append("写入 AI 操作记录失败（不影响配置写入）: %s" % exc)
    result["recorded"] = recorded

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("操作系统: %s" % os_kind)
        print("配置文件: %s" % config_path)
        print("已配置镜像源: %s" % (", ".join(existing) or "无"))
        print("建议镜像源: %s" % (", ".join(final_mirrors if action_needed else existing) or "无"))
        if action_needed:
            print("变更: 需要%s%s" % (
                "写入" if not written else "已写入",
                "（备份：%s）" % backup if backup else "（--yes 才会写入）",
            ))
        elif changed:
            print("变更: 已配置国内镜像源，无需修改（如需追加可达候选源加 --add）")
        else:
            print("变更: 无需修改")
        if docker.get("daemon_ok"):
            print("Docker 当前生效镜像源: %s" % (", ".join(docker["mirrors"]) or "无"))
        else:
            print("Docker 守护进程未就绪: %s" % (docker.get("detail") or "未知"))
        for warning in warnings:
            print("[WARN] %s" % warning)
        for step in next_steps:
            print("下一步: %s" % step)
    return 0


if __name__ == "__main__":
    sys.exit(main())
