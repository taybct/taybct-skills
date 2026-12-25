#!/usr/bin/env python3
"""spring-taybct-init 环境检查（只读，不安装、不修改系统）。

检查项：Python 3.9+、Git、JDK 21（含 javac）、Maven、Docker + Compose v2、
以及选择前端文件夹时的 Node 与包管理器。输出缺失项与安装建议。

用法:
  python check_env.py --project cloud --mode git --frontend D:/path/to/frontend
  python check_env.py --project single --mode archetype --json
"""
import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
REQUIRED_JAVA_MAJOR = 21
BACKEND_PORT = 9102


def run(cmd, timeout=20):
    cmd = [str(x) for x in cmd]
    try:
        # Windows 下 npm/pnpm/yarn 是 .cmd 脚本，直接 CreateProcess 会失败，需要经 cmd.exe 执行
        if os.name == "nt" and cmd and cmd[0].lower().endswith((".cmd", ".bat")):
            cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", cmd[0]] + cmd[1:]
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        return -1, "not found"
    except Exception as exc:
        return -1, str(exc)


def first_line(text):
    lines = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    return lines[0] if lines else ""


def last_line(text):
    lines = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    return lines[-1] if lines else ""


def detect_os():
    system = platform.system().lower()
    if system == "windows":
        kind = "windows"
    elif system == "darwin":
        kind = "macos"
    else:
        kind = "linux"
    return {
        "kind": kind,
        "name": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
    }


def _comp(status, required=True, version="", path="", hint="", detail="", **extra):
    data = {
        "status": status,
        "required": required,
        "version": version,
        "path": path,
        "hint": hint,
        "detail": detail,
    }
    data.update(extra)
    return data


def install_hint(component, os_kind):
    cmd = "python scripts/install_env.py --component %s --yes" % component
    manual = {
        "windows": {
            "python": "winget install -e --id Python.Python.3.12",
            "git": "winget install -e --id Git.Git",
            "java": "winget install -e --id EclipseAdoptium.Temurin.21.JDK",
            "maven": "winget install -e --id Apache.Maven",
            "docker": "winget install -e --id Docker.DockerDesktop（需 WSL2、管理员权限并重启/启动 Docker Desktop）",
            "nvm": "winget install -e --id CoreyButler.NVMforWindows（安装后重开终端；nvm use 需管理员权限或开启开发者模式）",
            "node": "winget install -e --id OpenJS.NodeJS.LTS",
            "pnpm": "corepack enable && corepack prepare pnpm@latest --activate",
            "yarn": "corepack enable && corepack prepare yarn@stable --activate（或 npm install -g yarn）",
        },
        "macos": {
            "python": "brew install python@3.12",
            "git": "brew install git",
            "java": "brew install --cask temurin@21",
            "maven": "brew install maven",
            "docker": "brew install --cask docker（安装后启动 Docker.app）",
            "nvm": "brew install nvm（按提示在 ~/.zshrc 配置 NVM_DIR 与 nvm.sh）",
            "node": "brew install node",
            "pnpm": "brew install pnpm",
            "yarn": "brew install yarn",
        },
        "linux": {
            "python": "sudo apt install -y python3 python3-pip（或对应发行版包管理器）",
            "git": "sudo apt install -y git",
            "java": "sudo apt install -y openjdk-21-jdk",
            "maven": "sudo apt install -y maven",
            "docker": "按 https://docs.docker.com/engine/install/ 安装 Docker Engine 与 docker-compose-plugin",
            "nvm": "curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash（后重开终端）",
            "node": "sudo apt install -y nodejs npm",
            "pnpm": "corepack enable && corepack prepare pnpm@latest --activate",
            "yarn": "corepack enable && corepack prepare yarn@stable --activate（或 sudo npm install -g yarn）",
        },
    }
    tip = manual.get(os_kind, {}).get(component, "参考 references/environment.md")
    return "%s（或手动：%s）" % (cmd, tip)


def check_python():
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PYTHON
    return _comp(
        "ok" if ok else "missing",
        version=platform.python_version(),
        path=sys.executable,
        hint="" if ok else "需要 Python 3.9+（当前 %s）" % platform.python_version(),
    )


def _java_major(output):
    m = re.search(r'version "(\d+)(?:\.(\d+))?', output or "")
    if not m:
        return None
    major = int(m.group(1))
    if major == 1 and m.group(2):
        major = int(m.group(2))
    return major


def _java_candidates():
    exe = "java.exe" if os.name == "nt" else "java"
    javac_name = "javac.exe" if os.name == "nt" else "javac"
    candidates = []
    seen = set()

    def add(java_path):
        p = Path(java_path)
        if not p.is_file():
            return
        home = p.parent.parent
        key = str(home).lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append((home, p, home / "bin" / javac_name))

    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        add(Path(java_home) / "bin" / exe)
    found = shutil.which("java")
    if found:
        add(found)

    if os.name == "nt":
        bases = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            str(Path.home() / "AppData" / "Local" / "Programs"),
        ]
        vendors = ("Eclipse Adoptium", "Java", "Microsoft", "Zulu", "BellSoft", "Amazon Corretto", "JetBrains")
        for base in bases:
            for vendor in vendors:
                vendor_dir = Path(base) / vendor
                if not vendor_dir.is_dir():
                    continue
                try:
                    children = sorted(vendor_dir.iterdir())
                except OSError:
                    continue
                for child in children:
                    if child.is_dir():
                        add(child / "bin" / "java.exe")
    elif sys.platform == "darwin":
        base = Path("/Library/Java/JavaVirtualMachines")
        if base.is_dir():
            for child in sorted(base.glob("*/Contents/Home")):
                add(child / "bin" / "java")
    else:
        for base in (Path("/usr/lib/jvm"), Path("/opt/java")):
            if base.is_dir():
                for child in sorted(base.iterdir()):
                    if child.is_dir():
                        add(child / "bin" / "java")
    return candidates


def check_java(os_kind):
    candidates = _java_candidates()
    if not candidates:
        return _comp("missing", hint="未找到 Java；需要 JDK 21。" + install_hint("java", os_kind))
    evaluated = []
    for home, java, javac in candidates:
        _, out = run([str(java), "-version"], 15)
        evaluated.append({
            "home": str(home),
            "java": str(java),
            "major": _java_major(out),
            "has_javac": javac.is_file(),
            "output": first_line(out),
        })

    java_home = os.environ.get("JAVA_HOME")
    active = None
    if java_home:
        try:
            jh = Path(java_home).resolve()
            for item in evaluated:
                if Path(item["home"]).resolve() == jh:
                    active = item
                    break
        except OSError:
            pass
    if active is None:
        active = evaluated[0]

    good = [e for e in evaluated if e["major"] == REQUIRED_JAVA_MAJOR and e["has_javac"]]
    active_desc = "Java %s" % active["major"] if active["major"] else "未知版本"
    if active["major"] == REQUIRED_JAVA_MAJOR and active["has_javac"]:
        detail = "JAVA_HOME/PATH 生效版本满足基线 JDK 21"
        path_java = shutil.which("java")
        if java_home and path_java:
            try:
                if Path(path_java).resolve() != Path(active["java"]).resolve():
                    _, pout = run([path_java, "-version"], 10)
                    pmajor = _java_major(pout)
                    if pmajor and pmajor != REQUIRED_JAVA_MAJOR:
                        detail += "；PATH 上的 java 为 %s，taybct.py 优先使用 JAVA_HOME 的 JDK 21" % pmajor
            except OSError:
                pass
        return _comp(
            "ok", version=str(active["major"]), path=active["java"],
            detail=detail, home=active["home"],
        )
    if good:
        target = good[0]
        return _comp(
            "warn", version=str(active["major"] or ""), path=active["java"],
            hint="当前生效的是 %s（%s），但检测到 JDK 21 位于 %s；请把 JAVA_HOME 指向该目录并重开终端"
                 % (active_desc, active["java"], target["home"]),
            home=target["home"],
        )
    if active["major"] == REQUIRED_JAVA_MAJOR and not active["has_javac"]:
        hint = "当前 Java 21 缺少 javac（JRE 而非 JDK）；请安装 JDK 21 并设置 JAVA_HOME。" + install_hint("java", os_kind)
    else:
        hint = "需要 JDK 21（当前 %s）；请安装 JDK 21 并设置 JAVA_HOME。" % active_desc + install_hint("java", os_kind)
    return _comp("missing", version=str(active["major"] or ""), path=active["java"], hint=hint)


def check_git(os_kind, required):
    path = shutil.which("git")
    if not path:
        return _comp(
            "missing", required=required,
            hint=("git 模式需要 Git。" if required else "建议安装 Git（后续更新源码需要）。") + install_hint("git", os_kind),
        )
    _, out = run([path, "--version"], 10)
    m = re.search(r"git version\s+(\S+)", out)
    return _comp("ok", required=required, version=m.group(1) if m else first_line(out), path=path)


def check_maven(os_kind, required):
    path = shutil.which("mvn")
    if not path:
        if required:
            hint = "archetype 模式需要 Maven。" + install_hint("maven", os_kind)
        else:
            hint = "可选：未安装 Maven 时将使用项目自带 gradlew 构建；安装后构建更快。" + install_hint("maven", os_kind)
        return _comp("missing", required=required, hint=hint)
    rc, out = run([path, "-v"], 25)
    if rc != 0:
        return _comp("warn", required=required, path=path, hint="mvn -v 执行失败：%s" % first_line(out))
    mv = re.search(r"Apache Maven\s+(\S+)", out)
    mj = re.search(r"Java version:\s*(\d+)", out)
    maven_java = int(mj.group(1)) if mj else None
    if maven_java and maven_java != REQUIRED_JAVA_MAJOR:
        return _comp(
            "warn", required=required, version=mv.group(1) if mv else "", path=path,
            hint="Maven 当前使用 Java %s；请将 JAVA_HOME 设为 JDK 21 后重开终端" % maven_java,
        )
    return _comp("ok", required=required, version=mv.group(1) if mv else "", path=path)


def _docker_mirrors(os_kind):
    """读取 daemon.json 中已配置的 registry-mirrors（只读）。"""
    try:
        import docker_mirror
        return docker_mirror.read_mirrors(docker_mirror.docker_config_path(os_kind))
    except Exception:
        return []


def check_docker(os_kind):
    mirrors = _docker_mirrors(os_kind)
    path = shutil.which("docker")
    if not path:
        return _comp(
            "missing",
            hint="未找到 docker；需要 Docker Desktop / Docker Engine + Compose v2。" + install_hint("docker", os_kind),
            mirrors=mirrors,
        )
    _, ver_out = run([path, "--version"], 15)
    m = re.search(r"Docker version\s+([^,\s]+)", ver_out)
    version = m.group(1) if m else first_line(ver_out)
    rc_info, info_out = run([path, "info"], 30)
    daemon_ok = rc_info == 0
    rc_compose, compose_out = run([path, "compose", "version"], 15)
    compose_ok = rc_compose == 0
    mirror_note = "；registry-mirrors 已配置 %d 个" % len(mirrors) if mirrors else "；未配置国内镜像加速源（registry-mirrors）"
    if daemon_ok and compose_ok:
        cm = re.search(r"v?(\d+\.\d+\.\d+)", compose_out)
        return _comp(
            "ok", version=version, path=path,
            detail="Compose %s%s" % (cm.group(1) if cm else "v2", mirror_note),
            mirrors=mirrors,
        )
    if not daemon_ok:
        lower = info_out.lower()
        if "permission denied" in lower:
            hint = "Docker 守护进程无权限：将当前用户加入 docker 组（sudo usermod -aG docker $USER）并重新登录"
        elif os_kind in ("windows", "macos"):
            hint = "Docker 已安装但未运行：请启动 Docker Desktop，等待 docker info 成功后继续"
        else:
            hint = "Docker 已安装但未运行：请执行 sudo systemctl start docker（或 sudo service docker start）"
        return _comp("warn", version=version, path=path, hint=hint, detail=last_line(info_out), mirrors=mirrors)
    return _comp(
        "warn", version=version, path=path,
        hint="缺少 docker compose v2：Docker Desktop 自带；Linux 请安装 docker-compose-plugin",
        detail=last_line(compose_out), mirrors=mirrors,
    )


def _port_open(port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            return sock.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False


def check_frontend(frontend_path, os_kind):
    components = {}
    warnings = []
    try:
        import frontend_info
        info = frontend_info.inspect_frontend(frontend_path)
    except Exception as exc:
        components["frontend"] = _comp(
            "missing", hint="前端文件夹不可用：%s" % exc,
        )
        return components, warnings
    pm = info["package_manager"]
    required_tools = set(info.get("required_tools") or ["node", pm])
    tools = info.get("tools") or {}
    nvm = info.get("nvm") or tools.get("nvm") or {"available": False}
    nvm_available = bool(nvm.get("available"))
    components["nvm"] = _comp(
        "ok" if nvm_available else "missing",
        required=False,
        recommended=True,
        version=nvm.get("version", ""),
        path=nvm.get("path", ""),
        hint="" if nvm_available else (
            "推荐安装 nvm 以管理 Node 版本（尤其多前端项目需要切换 Node）：%s" % install_hint("nvm", os_kind)
        ),
        detail="已安装 nvm，可用于管理 Node 版本" if nvm_available else "未安装，推荐安装后用 nvm 安装项目所需 Node 与包管理器",
    )
    if not nvm_available:
        warnings.insert(
            0,
            "未安装 nvm（推荐安装）：先 python scripts/install_env.py --component nvm --dry-run 查看计划、"
            "征得同意后加 --yes 安装；再用 python scripts/setup_frontend_env.py --dir <前端目录> 通过 nvm 安装 Node 与包管理器",
        )
    for name in ("node", "npm", "pnpm", "yarn", "bun"):
        tool = tools.get(name) or {"available": False, "version": "", "path": ""}
        available = bool(tool.get("available"))
        required = name in required_tools
        hint = ""
        if available:
            hint = ""
        elif required:
            if name == "node":
                hint = "未找到 Node 或版本不满足 %s；%s" % (info["node_required"], install_hint("node", os_kind))
            elif name == pm:
                if pm == "pnpm":
                    hint = "缺少 pnpm 或版本不符：corepack enable && corepack prepare %s --activate（或安装 pnpm）" % (
                        info["package_manager_required"] or "pnpm@latest")
                else:
                    hint = "缺少 %s（项目使用的包管理器），请安装后重试：%s" % (pm, install_hint(name, os_kind))
            else:
                hint = "缺少 %s：%s" % (name, install_hint(name, os_kind))
        else:
            hint = "非项目必需（项目使用 %s）；需要时再安装" % pm
        if available:
            version_ok = True
            if name == "node":
                version_ok = bool(info.get("node_ok", True))
            elif name == pm:
                version_ok = bool(info.get("package_manager_ok", True))
            status = "ok" if version_ok else "warn"
            if not version_ok and name == "node":
                hint = "Node 版本不满足要求：当前 %s，项目要求 %s；请用 nvm 切换到匹配版本" % (
                    tool.get("version", ""), info["node_required"])
            elif not version_ok and name == pm:
                hint = "已安装 %s %s，但版本不满足项目要求（%s）" % (
                    pm, tool.get("version", ""), info["package_manager_required"] or "见 warning")
        else:
            status = "missing"
        components[name] = _comp(
            status,
            required=required,
            version=tool.get("version", ""),
            path=tool.get("path", ""),
            hint=hint,
            detail="项目必需" if required else ("非必需，已安装" if available else "非必需，未安装"),
            tool_required=required,
        )
    components["frontend"] = _comp(
        "ok" if info["ok"] else "warn",
        version="",
        path=info["dir"],
        detail="%s，端口 %d，启动命令 %s；必需工具: %s" % (
            info["package_manager"], info["port"], " ".join(info["dev_command"]),
            ", ".join(sorted(required_tools))),
        missing_required_tools=info.get("missing_required_tools") or [],
    )
    warnings.extend(info.get("warnings", []))
    return components, warnings


def main(argv=None):
    parser = argparse.ArgumentParser(description="spring-taybct-init 环境检查（只读）")
    parser.add_argument("--project", default="cloud", help="项目类型 id（如 cloud / single），仅用于输出")
    parser.add_argument("--mode", choices=("git", "archetype"), default="git", help="项目创建方式")
    parser.add_argument("--frontend", default="", help="前端项目文件夹（可选）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    os_info = detect_os()
    os_kind = os_info["kind"]
    components = {}
    warnings = []

    components["python"] = check_python()
    components["git"] = check_git(os_kind, required=(args.mode == "git"))
    components["java"] = check_java(os_kind)
    components["maven"] = check_maven(os_kind, required=(args.mode == "archetype"))
    components["docker"] = check_docker(os_kind)
    if components["docker"].get("status") == "ok" and not components["docker"].get("mirrors"):
        warnings.append(
            "Docker 未配置国内镜像加速源（registry-mirrors），init 拉取镜像可能很慢；"
            "先运行 python scripts/docker_mirror.py --json 查看计划，确认后加 --yes --restart 写入"
        )
    if args.frontend:
        fe_components, fe_warnings = check_frontend(args.frontend, os_kind)
        components.update(fe_components)
        warnings.extend(fe_warnings)

    if _port_open(BACKEND_PORT):
        warnings.append(
            "端口 %d 已被占用：python taybct.py run 启动网关/单体时会失败；若为上次 run 启动可先执行 "
            "python taybct.py run --stop，否则请释放该端口" % BACKEND_PORT
        )

    issues = []
    recommended_missing = []
    for name, comp in components.items():
        if comp.get("required", True) and comp["status"] != "ok":
            issues.append(name)
        if comp.get("recommended") and comp["status"] != "ok":
            recommended_missing.append(name)

    result = {
        "ok": not issues,
        "os": os_info,
        "project": args.project,
        "mode": args.mode,
        "frontend": args.frontend,
        "components": components,
        "issues": issues,
        "recommended_missing": recommended_missing,
        "warnings": warnings,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("操作系统: %s (%s, %s)" % (os_info["name"], os_info["kind"], os_info["machine"]))
        order = ["python", "git", "java", "maven", "docker", "nvm", "node", "pnpm", "yarn", "npm", "bun", "frontend"]
        names = [n for n in order if n in components] + [n for n in components if n not in order]
        for name in names:
            comp = components[name]
            status = comp["status"]
            if status == "ok":
                label = "[OK]     "
            elif status == "warn":
                label = "[WARN]   "
            elif comp.get("required", True):
                label = "[MISSING]"
            elif comp.get("recommended"):
                label = "[RECOMM] "
            else:
                label = "[SKIP]   "
            desc = name
            if comp.get("version"):
                desc += " " + str(comp["version"])
            if comp.get("path"):
                desc += " — " + str(comp["path"])
            if comp.get("detail"):
                desc += "（%s）" % comp["detail"]
            print("%s %s" % (label, desc))
            if status != "ok" and comp.get("hint"):
                print("           %s" % comp["hint"])
        for warning in warnings:
            print("[WARN]   %s" % warning)
        if recommended_missing:
            print("建议处理（推荐，不阻塞）: %s" % ", ".join(recommended_missing))
        if issues:
            print("结论: 环境未就绪，需要处理: %s" % ", ".join(issues))
        else:
            print("结论: 环境就绪")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
