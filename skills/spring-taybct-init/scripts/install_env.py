#!/usr/bin/env python3
"""按当前操作系统安装 spring-taybct 本地开发依赖。

默认只打印安装计划；只有用户明确同意后才加 --yes 执行。
支持 Windows（winget/choco）、macOS（Homebrew）、Linux（apt/dnf/pacman + Docker 官方脚本）。

用法:
  python install_env.py --component java,docker --dry-run
  python install_env.py --component java --yes
"""
import argparse
import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

COMPONENTS = ("python", "git", "java", "maven", "docker", "nvm", "node", "pnpm", "yarn")


def detect_os():
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def _find_winget():
    found = shutil.which("winget")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidate = Path(local) / "Microsoft" / "WindowsApps" / "winget.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _linux_id():
    release = Path("/etc/os-release")
    if not release.is_file():
        return "", ""
    data = {}
    for line in release.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip().strip('"').strip("'")
    return data.get("ID", "").lower(), data.get("ID_LIKE", "").lower()


def _is_wsl():
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def plan_windows(component):
    notes = []
    if component in ("pnpm", "yarn"):
        pkg = "pnpm@latest" if component == "pnpm" else "yarn@latest"
        if shutil.which("corepack"):
            notes.append("corepack 需要管理员 PowerShell（或 Node 安装目录可写）")
            return [(["corepack", "enable"], False), (["corepack", "prepare", pkg, "--activate"], False)], notes
        if shutil.which("npm"):
            return [(["npm", "install", "-g", component], False)], ["全局 npm 安装可能需要管理员权限"]
        return [], ["未找到 corepack/npm：请先安装 Node.js，再执行 corepack enable 或 npm install -g %s" % component]

    winget_ids = {
        "python": "Python.Python.3.12",
        "git": "Git.Git",
        "java": "EclipseAdoptium.Temurin.21.JDK",
        "maven": "Apache.Maven",
        "docker": "Docker.DockerDesktop",
        "nvm": "CoreyButler.NVMforWindows",
        "node": "OpenJS.NodeJS.LTS",
    }
    choco_names = {
        "python": "python312",
        "git": "git",
        "java": "temurin21",
        "maven": "maven",
        "docker": "docker-desktop",
        "nvm": "nvm",
        "node": "nodejs-lts",
    }
    if component == "docker":
        notes.append("Docker Desktop 需要管理员权限、WSL2 与重启/重新登录；若 WSL2 未启用，先以管理员执行 wsl --install")
        notes.append("安装后请手动启动 Docker Desktop，等待 docker info 成功后再继续")
    if component == "java":
        notes.append("安装后新开终端；若 PATH 未刷新，把 JAVA_HOME 指向 C:\\Program Files\\Eclipse Adoptium\\jdk-21*")
    if component == "nvm":
        notes.append("安装后请重新打开终端（或重启 AI 会话）使 nvm 命令生效")
        notes.append("nvm-windows 切换版本（nvm use）需要管理员权限或开启 Windows 开发者模式；"
                     "安装完 nvm 后运行 setup_frontend_env.py 按项目要求安装 Node 与包管理器")

    winget = _find_winget()
    if winget:
        return [([winget, "install", "--id", winget_ids[component], "-e",
                  "--accept-package-agreements", "--accept-source-agreements"], False)], notes
    if shutil.which("choco"):
        return [(["choco", "install", choco_names[component], "-y"], False)], notes
    return [], notes + ["未找到 winget/choco，请参考 references/environment.md 手动安装 %s" % component]


def plan_macos(component):
    notes = []
    if not shutil.which("brew"):
        return [], ["未找到 Homebrew，请先安装 Homebrew（https://brew.sh）或参考 references/environment.md 手动安装 %s" % component]
    cmds = {
        "python": ["brew", "install", "python@3.12"],
        "git": ["brew", "install", "git"],
        "java": ["brew", "install", "--cask", "temurin@21"],
        "maven": ["brew", "install", "maven"],
        "docker": ["brew", "install", "--cask", "docker"],
        "nvm": ["brew", "install", "nvm"],
        "node": ["brew", "install", "node"],
        "pnpm": ["brew", "install", "pnpm"],
        "yarn": ["brew", "install", "yarn"],
    }
    if component == "docker":
        notes.append("安装后执行 open -a Docker 启动 Docker Desktop，等待 docker info 成功")
    if component == "java":
        notes.append("安装后新开终端；可用 /usr/libexec/java_home -v 21 查看 JDK 21 路径并设置 JAVA_HOME")
    if component == "nvm":
        notes.append("安装后把以下内容加入 ~/.zshrc 并重开终端：")
        notes.append('  export NVM_DIR="$HOME/.nvm"')
        notes.append('  [ -s "$(brew --prefix nvm)/nvm.sh" ] && \\. "$(brew --prefix nvm)/nvm.sh"')
        notes.append("然后用 setup_frontend_env.py 通过 nvm 安装项目要求的 Node 与包管理器")
    return [(cmds[component], False)], notes


def plan_linux(component, distro, like):
    notes = []
    debian = distro in ("ubuntu", "debian", "linuxmint", "pop") or "debian" in like or "ubuntu" in like
    fedora = distro in ("fedora", "rhel", "centos", "rocky", "almalinux") or "fedora" in like or "rhel" in like
    arch = distro in ("arch", "manjaro", "endeavouros") or "arch" in like
    if _is_wsl():
        notes.append("检测到 WSL：推荐使用 Docker Desktop 并开启 WSL Integration；若在 WSL 内直接安装 Docker，systemd 可能不可用，可用 sudo service docker start")

    if component == "docker":
        notes.append("使用 Docker 官方便捷脚本安装 Docker Engine + Compose 插件")
        notes.append("安装后需要重新登录（或重启）使 docker 组生效；之后可用 docker info 验证")
        items = [
            (["curl", "-fsSL", "https://get.docker.com", "-o", "/tmp/taybct-get-docker.sh"], False),
            (["sh", "/tmp/taybct-get-docker.sh"], True),
            (["systemctl", "enable", "--now", "docker"], True),
        ]
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        if user:
            items.append((["usermod", "-aG", "docker", user], True))
        return items, notes

    if component == "nvm":
        notes.append("使用 nvm 官方安装脚本安装 nvm（v0.40.1）")
        notes.append("安装后重新打开终端（或执行 source ~/.bashrc）使 nvm 命令生效")
        notes.append("然后用 setup_frontend_env.py 通过 nvm 安装项目要求的 Node 与包管理器")
        return [
            (["curl", "-fsSL", "https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh",
              "-o", "/tmp/taybct-nvm-install.sh"], False),
            (["bash", "/tmp/taybct-nvm-install.sh"], False),
        ], notes

    if component in ("pnpm", "yarn"):
        pkg = "pnpm@latest" if component == "pnpm" else "yarn@latest"
        if shutil.which("corepack"):
            return [(["corepack", "enable"], True), (["corepack", "prepare", pkg, "--activate"], True)], ["需要管理员权限（sudo）"]
        if shutil.which("npm"):
            return [(["npm", "install", "-g", component], True)], ["需要管理员权限（sudo）"]
        return [], ["未找到 corepack/npm：请先安装 Node.js"]

    if debian:
        packages = {
            "python": ["python3", "python3-pip"],
            "git": ["git"],
            "java": ["openjdk-21-jdk"],
            "maven": ["maven"],
            "node": ["nodejs", "npm"],
        }[component]
        if component == "java":
            notes.append("若发行版仓库没有 openjdk-21-jdk，请参考 references/environment.md 使用 Adoptium 仓库或 tar.gz 安装")
        return [
            (["apt-get", "update"], True),
            (["apt-get", "install", "-y"] + packages, True),
        ], notes

    if fedora:
        packages = {
            "python": ["python3", "python3-pip"],
            "git": ["git"],
            "java": ["java-21-openjdk-devel"],
            "maven": ["maven"],
            "node": ["nodejs", "npm"],
        }[component]
        return [(["dnf", "install", "-y"] + packages, True)], notes

    if arch:
        packages = {
            "python": ["python"],
            "git": ["git"],
            "java": ["jdk21-openjdk"],
            "maven": ["maven"],
            "node": ["nodejs", "npm"],
        }[component]
        return [(["pacman", "-Sy", "--noconfirm"] + packages, True)], notes

    return [], ["未识别的 Linux 发行版（%s），请参考 references/environment.md 手动安装 %s" % (distro or "unknown", component)]


def build_plan(component, os_kind):
    if os_kind == "windows":
        return plan_windows(component)
    if os_kind == "macos":
        return plan_macos(component)
    distro, like = _linux_id()
    return plan_linux(component, distro, like)


def run_item(cmd, needs_root, os_kind):
    display = " ".join(shlex.quote(str(x)) for x in cmd)
    run_cmd = [str(x) for x in cmd]
    # Windows 下 corepack/npm 等是 .cmd 脚本，先解析为绝对路径并经 cmd.exe 执行
    resolved = shutil.which(run_cmd[0]) or run_cmd[0]
    run_cmd[0] = resolved
    if os.name == "nt" and resolved.lower().endswith((".cmd", ".bat")):
        run_cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", resolved] + run_cmd[1:]
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    if needs_root and os_kind == "linux" and not is_root:
        sudo = shutil.which("sudo")
        if not sudo:
            print("[FAIL] 需要 root 权限且未找到 sudo，请手动执行: sudo %s" % display)
            return 1
        run_cmd = [sudo, "-n"] + run_cmd
        display = "sudo " + display
    print("$ " + display, flush=True)
    try:
        p = subprocess.run(
            run_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
    except Exception as exc:
        print("[FAIL] 执行失败: %s" % exc)
        return 1
    output = (p.stdout or "").strip()
    if output:
        print("\n".join(output.splitlines()[-25:]))
    if p.returncode != 0:
        print("[FAIL] 退出码 %d: %s" % (p.returncode, display))
        if needs_root and os_kind == "linux" and not is_root:
            print("提示: 需要管理员权限（sudo 可能需要密码）；请手动执行上述命令后重新运行 check_env.py")
        return 1
    print("[OK] %s" % cmd[0])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="安装 spring-taybct 本地开发依赖（默认只打印计划）")
    parser.add_argument("--component", action="append", required=True,
                        help="要安装的组件：%s（可重复或用逗号分隔）" % ", ".join(COMPONENTS))
    parser.add_argument("--dry-run", action="store_true", help="只打印命令，不执行")
    parser.add_argument("--yes", action="store_true", help="确认执行安装命令")
    parser.add_argument("--record", default="", help="AI 操作记录 id/路径（ai_record.py baseline 生成；安装后自动写入留痕）")
    args = parser.parse_args(argv)

    recorder = None
    if args.record:
        try:
            import ai_record
            recorder = ai_record
        except Exception as exc:
            print("[WARN] 无法加载 ai_record，跳过操作留痕: %s" % exc)

    components = []
    for raw in args.component:
        for item in raw.split(","):
            item = item.strip().lower()
            if item and item not in components:
                components.append(item)
    invalid = [c for c in components if c not in COMPONENTS]
    if invalid:
        print("未知组件: %s（可用: %s）" % (", ".join(invalid), ", ".join(COMPONENTS)))
        return 2

    os_kind = detect_os()
    print("操作系统: %s (%s)" % (platform.platform(), os_kind))
    if args.dry_run:
        print("模式: dry-run（只打印计划）")
    elif not args.yes:
        print("模式: 仅打印计划（征得用户同意后加 --yes 执行）")
    else:
        print("模式: 执行安装")

    failed = False
    for component in components:
        items, notes = build_plan(component, os_kind)
        print("\n== %s ==" % component)
        for note in notes:
            print("  注意: %s" % note)
        if not items:
            print("  [MANUAL] 无法自动安装，请按 references/environment.md 手动处理")
            failed = True
            if recorder and args.record and args.yes and not args.dry_run:
                recorder.safe_append_event(
                    args.record, category="env", action="install", target=component,
                    by_ai=True, pre_existing=False, status="manual",
                    detail={"os": os_kind, "ok": False, "reason": "无自动安装方案", "notes": notes},
                    rollback={},
                )
            continue
        executed_cmds = []
        comp_ok = True
        for cmd, needs_root in items:
            display = " ".join(shlex.quote(str(x)) for x in cmd)
            if args.dry_run or not args.yes:
                print("  $ " + display)
            else:
                if run_item(cmd, needs_root, os_kind) != 0:
                    failed = True
                    comp_ok = False
                    executed_cmds.append({"cmd": display, "ok": False})
                    break
                executed_cmds.append({"cmd": display, "ok": True})
        if recorder and args.record and args.yes and not args.dry_run:
            hint = recorder.uninstall_hint(component, os_kind) if hasattr(recorder, "uninstall_hint") else ""
            recorder.safe_append_event(
                args.record, category="env", action="install", target=component,
                by_ai=True, pre_existing=False, status="ok" if comp_ok else "failed",
                detail={"os": os_kind, "ok": comp_ok, "commands": executed_cmds, "notes": notes},
                rollback={"type": "uninstall_hint", "component": component, "command": hint},
            )

    if args.dry_run or not args.yes:
        print("\n以上为安装计划；确认后使用 --yes 执行。")
    else:
        print("\n安装流程结束。请重新打开终端/AI 会话（PATH 可能未刷新），再运行 check_env.py 验证；"
              "Docker Desktop 需启动，JDK 需设置 JAVA_HOME。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
