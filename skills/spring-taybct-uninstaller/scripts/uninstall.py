#!/usr/bin/env python3
"""spring-taybct-uninstaller：按 init 台账卸载/删除 spring-taybct 项目并清理 AI 新增的环境与配置。

数据源：spring-taybct-init 在初始化时写入的 AI 操作台账
  - 全局台账：~/.taybct/ai-records/<record_id>.json（环境变量 TAYBCT_AI_RECORD_DIR 可覆盖）
  - 项目指针：<项目>/.taybct/ai-record.json

核心原则：
  1. 默认只输出清理计划（plan），不改动任何文件、容器或系统环境；加 --yes 才执行。
  2. 只处理台账中「由 AI 创建/安装且非用户原有」的条目；基线（baseline / init_baseline）中
     已存在的工具、容器、镜像、目录、daemon.json、配置一律受保护。
  3. 项目目录若在 init 前就存在（或无 AI 创建项目的记录），绝不整体删除目录，
     只对 init 记录过的配置做回滚（备份还原 / 删除 init 新建配置文件 / git checkout）。
  4. 用户的本地前端目录（非 AI 克隆或 init 前已存在）绝不删除。
  5. 幂等可重复执行：目标已不存在时记为 skipped，不会报错中断后续清理。

用法：
  python uninstall.py --list [--json]
  python uninstall.py --record <id|latest|路径> [--include default,env] [--components java,docker] [--json]
  python uninstall.py --project-dir D:/proj --include default,volumes --yes --json
  python uninstall.py --record <id> --include default,env --components all --keep-project --yes
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

SCHEMA = "taybct.ai-record.v1"

# default：推荐的常规清理（停后端、清 AI 中间件容器/网络、还原 Docker 镜像源配置、删 AI 项目/前端目录、回滚被保留目录中的 init 配置）
# 可选附加项：volumes（会清库数据）、images（AI 拉取的镜像）、env（AI 安装的系统组件/nvm Node）
# 始终只给出手动建议而不自动执行：pm-activate（corepack 全局激活，影响面大）
DEFAULT_INCLUDE = ["runtime", "middleware", "daemon-json", "project", "frontend"]
OPTIONAL_INCLUDE = ["volumes", "images", "env"]
VALID_INCLUDE = set(DEFAULT_INCLUDE + OPTIONAL_INCLUDE + ["configs"])
ARCHIVE_SUBDIR = "archive"
REPORT_SUBDIR = "cleanup-reports"

# env 卸载顺序：先 nvm 里的 Node 版本，再包管理器/Node，再 JDK/Maven，再 git/nvm/python，最后 docker
ENV_UNINSTALL_ORDER = [
    "nvm-node", "pnpm", "yarn", "node", "maven", "java", "git", "nvm", "python", "docker",
]

WINGET_IDS = {
    "python": "Python.Python.3.12",
    "git": "Git.Git",
    "java": "EclipseAdoptium.Temurin.21.JDK",
    "maven": "Apache.Maven",
    "docker": "Docker.DockerDesktop",
    "nvm": "CoreyButler.NVMforWindows",
    "node": "OpenJS.NodeJS.LTS",
}
CHOCO_NAMES = {
    "python": "python312",
    "git": "git",
    "java": "temurin21",
    "maven": "maven",
    "docker": "docker-desktop",
    "nvm": "nvm",
    "node": "nodejs-lts",
}
BREW_SPECS = {
    "python": ["python@3.12"],
    "git": ["git"],
    "java": ["--cask", "temurin@21"],
    "maven": ["maven"],
    "docker": ["--cask", "docker"],
    "nvm": ["nvm"],
    "node": ["node"],
    "pnpm": ["pnpm"],
    "yarn": ["yarn"],
}


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def ts_compact():
    return time.strftime("%Y%m%d-%H%M%S")


def os_kind():
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def record_root():
    override = os.environ.get("TAYBCT_AI_RECORD_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".taybct" / "ai-records"


def _run(cmd, timeout=60, cwd=None):
    """以参数列表执行命令（不使用 shell），返回 (returncode, stdout+stderr)。"""
    cmd = [str(x) for x in cmd]
    if os.name == "nt" and cmd and cmd[0].lower().endswith((".cmd", ".bat")):
        cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c"] + cmd
    try:
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
            text=True, encoding="utf-8", errors="replace",
            cwd=str(cwd) if cwd else None,
        )
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        return -1, "command not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return -1, "timeout after %ss: %s" % (timeout, " ".join(cmd[:3]))
    except Exception as exc:
        return -1, str(exc)


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


def _resolve_ref(ref):
    ref = str(ref or "").strip()
    root = record_root()
    if not ref:
        raise FileNotFoundError("未提供 --record 或 --project-dir")
    if ref == "latest":
        files = sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise FileNotFoundError("尚无任何操作台账：%s" % root)
        return files[0].resolve()
    p = Path(ref).expanduser()
    if p.is_file():
        return p.resolve()
    for cand in (root / ref, root / (ref + ".json"), root / ref / "record.json",
                 root / ARCHIVE_SUBDIR / ref, root / ARCHIVE_SUBDIR / (ref + ".json")):
        if cand.is_file():
            return cand.resolve()
    raise FileNotFoundError("找不到台账记录 %s（台账目录: %s）" % (ref, root))


def _load_json_file(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError("台账 schema 不匹配（期望 %s）: %s" % (SCHEMA, path))
    return data


def _scan_ledgers(include_archived=False):
    root = record_root()
    files = []
    if root.is_dir():
        files.extend(root.glob("*.json"))
        if include_archived and (root / ARCHIVE_SUBDIR).is_dir():
            files.extend((root / ARCHIVE_SUBDIR).glob("*.json"))
    out = []
    for f in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = _load_json_file(f)
            out.append((f.resolve(), data))
        except Exception:
            continue
    return out


def resolve_record(record_ref=None, project_dir=None):
    """返回 (ledger_path, ledger_data, related_record_ids)。"""
    if record_ref:
        path = _resolve_ref(record_ref)
        return path, _load_json_file(path), [path.stem]
    candidates = []
    if project_dir:
        candidates.append(Path(project_dir).expanduser().resolve())
    else:
        cwd = Path.cwd().resolve()
        if (cwd / ".taybct" / "ai-record.json").is_file() or (cwd / "taybct.py").is_file():
            candidates.append(cwd)
    for pdir in candidates:
        pointer = pdir / ".taybct" / "ai-record.json"
        if pointer.is_file():
            try:
                pdata = json.loads(pointer.read_text(encoding="utf-8"))
                lp = pdata.get("ledger_path")
                if lp and Path(lp).is_file():
                    path = Path(lp).resolve()
                    return path, _load_json_file(path), [pdata.get("record_id") or path.stem]
                if pdata.get("record_id"):
                    path = _resolve_ref(pdata["record_id"])
                    return path, _load_json_file(path), [pdata["record_id"]]
            except Exception:
                pass
        matches = []
        for lpath, data in _scan_ledgers():
            ld = ((data.get("project") or {}).get("dir") or "")
            if ld and Path(ld).expanduser().resolve() == pdir:
                matches.append(lpath)
        if matches:
            return matches[0], _load_json_file(matches[0]), [m.stem for m in matches]
    raise FileNotFoundError(
        "未找到该项目的 AI 操作台账（台账目录：%s）。请用 --list 查看已有台账，"
        "或通过 --record <record_id> 指定。没有台账的项目不能按本技能自动清理环境。" % record_root()
    )


def _baseline_tools(data):
    return ((data.get("baseline") or {}).get("tools")) or {}


def _baseline_docker(data):
    return ((data.get("baseline") or {}).get("docker")) or {}


def _init_docker(data):
    return (((data.get("init_baseline") or {}).get("docker")) or {})


# ---------------------------------------------------------------------------
# 平台包管理卸载命令构造（只构造列表参数，不用 shell）
# ---------------------------------------------------------------------------

def _find_winget():
    found = shutil.which("winget")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cand = Path(local) / "Microsoft" / "WindowsApps" / "winget.exe"
        if cand.is_file():
            return str(cand)
    return None


def _linux_family():
    release = Path("/etc/os-release")
    data = {}
    if release.is_file():
        try:
            for line in release.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    data[k.strip()] = v.strip().strip('"').strip("'")
        except OSError:
            pass
    distro = data.get("ID", "").lower()
    like = data.get("ID_LIKE", "").lower()
    if distro in ("ubuntu", "debian", "linuxmint", "pop") or "debian" in like or "ubuntu" in like:
        return "debian"
    if distro in ("fedora", "rhel", "centos", "rocky", "almalinux") or "fedora" in like or "rhel" in like:
        return "fedora"
    if distro in ("arch", "manjaro", "endeavouros") or "arch" in like:
        return "arch"
    return "unknown"


def _needs_sudo():
    if os.name == "nt":
        return False
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return False
    return True


def _sudo_prefix():
    """返回 (argv_prefix, can_auto_run, note)。"""
    if not _needs_sudo():
        return [], True, ""
    sudo = shutil.which("sudo")
    if not sudo:
        return [], False, "非 root 且未找到 sudo，请使用管理员/root 终端手动执行"
    rc, _ = _run([sudo, "-n", "true"], timeout=8)
    if rc == 0:
        return [sudo, "-n"], True, ""
    return [sudo], False, "需要 sudo 密码，脚本不代为交互输入；请在终端手动执行该命令"


def env_uninstall_command(component, ev, os_name):
    """根据 env/install 事件与当前系统构造卸载命令。

    返回 dict(argv=list[str]|None, manual=bool, note=str, risk=str, commands_text=list[str])。
    """
    detail = ev.get("detail") or {}
    history = " ".join(c.get("cmd", "") for c in (detail.get("commands") or []) if isinstance(c, dict))

    # nvm 安装的 Node 版本（setup_frontend_env.py 记录 target=node@<ver>）
    if component == "nvm-node":
        raw_target = str(ev.get("target") or detail.get("target") or "")
        ver = detail.get("target") or (raw_target[len("node@"):] if raw_target.startswith("node@") else raw_target)
        ver = str(ver or "").strip()
        nvm_exe = shutil.which("nvm")
        argv = [nvm_exe or "nvm", "uninstall", ver] if ver else None
        note = "卸载 AI 通过 nvm 安装的 Node %s（仅当没有其他项目使用该版本时执行；若提示当前版本正在使用，请先 nvm use 其他版本）" % ver
        return {
            "argv": argv, "manual": not bool(ver), "note": note, "risk": "medium",
            "commands_text": ["nvm uninstall %s" % ver], "env_key": "nvm-node", "ver": ver,
        }

    # corepack 激活 pnpm/yarn：影响全局，不自动执行
    if component in ("pnpm", "yarn") and "corepack" in history:
        return {
            "argv": None, "manual": True, "risk": "medium",
            "note": "该包管理器由 AI 通过 corepack 全局激活。corepack disable 会影响所有 Node 项目，本技能不自动执行；如确认不再需要，可手动执行 corepack disable %s。" % component,
            "commands_text": ["corepack disable %s" % component], "env_key": component,
        }

    argv = None
    note = ""
    risk = "medium"
    text = []

    if os_name == "windows":
        if component in ("pnpm", "yarn") and "npm" in history and "corepack" not in history:
            argv = ["npm", "uninstall", "-g", component]
            text = ["npm uninstall -g %s" % component]
            note = "卸载 AI 通过 npm 全局安装的 %s（请先确认无其他项目依赖）" % component
        elif component in WINGET_IDS:
            used_choco = ("choco" in history and "winget" not in history)
            winget = _find_winget()
            if used_choco and shutil.which("choco"):
                argv = ["choco", "uninstall", CHOCO_NAMES[component], "-y"]
                text = ["choco uninstall %s -y" % CHOCO_NAMES[component]]
            elif winget:
                argv = [winget, "uninstall", "--id", WINGET_IDS[component], "-e",
                        "--silent", "--accept-source-agreements"]
                text = ["winget uninstall --id %s -e" % WINGET_IDS[component]]
            elif shutil.which("choco"):
                argv = ["choco", "uninstall", CHOCO_NAMES[component], "-y"]
                text = ["choco uninstall %s -y" % CHOCO_NAMES[component]]
            else:
                note = "未找到 winget/choco，请通过 Windows「设置-应用」手动卸载对应软件（ID: %s）" % WINGET_IDS[component]
                text = ["winget uninstall --id %s -e" % WINGET_IDS[component]]
            note = note or "卸载台账记录由 AI 安装的组件 %s（%s）；请确认其他项目不再依赖" % (component, WINGET_IDS[component])
            if component == "docker":
                note += "；若清理了 AI 创建的 Docker 容器/镜像，请在 Docker 桌面端退出后再卸载 Docker Desktop，或按提示重启"
            risk = "high" if component in ("python", "git", "docker") else "medium"
    elif os_name == "macos":
        if component in BREW_SPECS:
            if shutil.which("brew"):
                argv = ["brew", "uninstall"] + BREW_SPECS[component]
            text = ["brew uninstall " + " ".join(BREW_SPECS[component])]
            note = "通过 Homebrew 卸载台账记录的 AI 安装组件 %s（不影响 Homebrew 本身）" % component
            risk = "high" if component in ("python", "git") else "medium"
    else:
        fam = _linux_family()
        pkg_map = {
            "debian": {
                "python": ["python3", "python3-pip"], "git": ["git"], "java": ["openjdk-21-jdk"],
                "maven": ["maven"], "node": ["nodejs", "npm"],
                "docker": ["docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin", "docker-compose-plugin"],
            },
            "fedora": {
                "python": ["python3", "python3-pip"], "git": ["git"], "java": ["java-21-openjdk-devel"],
                "maven": ["maven"], "node": ["nodejs", "npm"],
                "docker": ["docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin", "docker-compose-plugin"],
            },
            "arch": {
                "python": ["python"], "git": ["git"], "java": ["jdk21-openjdk"],
                "maven": ["maven"], "node": ["nodejs", "npm"],
            },
        }
        pkgs = (pkg_map.get(fam) or {}).get(component) or []
        if component == "nvm":
            nvm_dir = Path(os.environ.get("NVM_DIR") or (Path.home() / ".nvm"))
            text = ['rm -rf "%s" 并检查清理 ~/.bashrc / ~/.zshrc 中的 nvm 初始化片段' % nvm_dir]
            if nvm_dir.is_dir() and str(nvm_dir).startswith(str(Path.home())) and nvm_dir.name == ".nvm":
                argv = None  # 交给目录删除逻辑？为安全起见 nvm 目录只列出手动命令，不自动 rm -rf 隐藏目录
            note = "Linux 下 nvm 为用户目录脚本安装且会改写 shell rc 文件，为避免误删 shell 配置，本技能不自动删除，请人工核对后执行建议命令"
            return {
                "argv": None, "manual": True, "risk": "medium", "note": note,
                "commands_text": text, "env_key": "nvm",
            }
        if component in ("pnpm", "yarn"):
            text = ["sudo npm uninstall -g %s" % component]
            note = "Linux 全局包管理器卸载影响面大，请确认后手动执行"
            return {
                "argv": None, "manual": True, "risk": "medium", "note": note,
                "commands_text": text, "env_key": component,
            }
        if pkgs and fam in ("debian", "fedora"):
            tool = "apt-get" if fam == "debian" else "dnf"
            base = [tool, "remove", "-y"] + pkgs
            sp, can_auto, snote = _sudo_prefix()
            argv = sp + base if can_auto else None
            text = ["sudo " + " ".join(base)]
            note = "通过 %s 卸载台账记录的 AI 安装包：%s" % (tool, ", ".join(pkgs))
            if snote:
                note += "（" + snote + "）"
            if component == "python":
                note += "；警告：Linux 系统 python3 可能被系统工具依赖，除非确认是全新机器专用环境，否则强烈建议保留 Python"
            risk = "high" if component in ("python", "git", "docker") else "medium"
        elif pkgs and fam == "arch":
            base = ["pacman", "-R", "--noconfirm"] + pkgs
            sp, can_auto, snote = _sudo_prefix()
            argv = sp + base if can_auto else None
            text = ["sudo " + " ".join(base)]
            note = "通过 pacman 卸载：%s %s" % (", ".join(pkgs), ("（" + snote + "）") if snote else "")
            risk = "high" if component in ("python", "git") else "medium"
        else:
            note = "当前发行版/包管理器无法安全自动推导卸载命令，请参考台账安装命令手动卸载 %s" % component
            text = ["# 参考安装记录手动卸载 %s" % component]
            risk = "high"

    # Windows 下若待卸载的 Python 正是当前运行本脚本的解释器，改为手动步骤（避免卸载器文件占用失败）
    manual = argv is None
    if os_name == "windows" and component == "python" and argv is not None:
        py_exe = Path(sys.executable).resolve()
        if "Python312" in str(py_exe) or str(py_exe).lower().startswith("c:\\program files\\python"):
            manual = True
            note += "；注意：当前 AI 会话正在使用 Python 运行脚本，请在结束本 AI 会话后于新终端手动执行卸载命令"
            argv = None

    return {
        "argv": argv, "manual": manual, "note": note, "risk": risk,
        "commands_text": text, "env_key": component,
    }


# ---------------------------------------------------------------------------
# 计划构建（纯只读）
# ---------------------------------------------------------------------------

def parse_include(raw):
    if not raw or raw == "default":
        return set(DEFAULT_INCLUDE), set()
    tokens = [t.strip() for t in str(raw).split(",") if t.strip()]
    selected = set()
    unknown = []
    for t in tokens:
        if t == "default":
            selected.update(DEFAULT_INCLUDE)
        elif t == "all":
            selected.update(DEFAULT_INCLUDE + OPTIONAL_INCLUDE)
        elif t in VALID_INCLUDE:
            selected.add(t)
        else:
            unknown.append(t)
    return selected, unknown


def _component_selected(target, env_key, raw_components):
    if raw_components is None:
        return True  # include 里显式包含 env 时默认处理全部符合资格的 env 项
    tokens = [t.strip() for t in str(raw_components).split(",") if t.strip()]
    if "all" in tokens:
        return True
    for t in tokens:
        if t == target or t == env_key:
            return True
        if env_key == "nvm-node" and t == "nvm-node":
            return True
        if env_key == "nvm-node" and target.startswith("node@") and t == "node":
            # --components node 指系统 node 包，不连带 nvm 的 node 版本，避免混淆
            continue
    return False


def _path_is_forbidden_dir(p):
    rp = p.expanduser().resolve()
    s = str(rp)
    if rp.parent == rp or rp == Path.home().resolve():
        return True, "目标是文件系统根目录或用户主目录"
    if len(rp.parts) < (4 if os.name == "nt" else 3):
        return True, "目标目录层级过浅（%s），拒绝整体递归删除以防误删系统/父目录" % s
    forbidden = [
        Path(os.environ.get("SystemRoot", "C:/Windows")).resolve(),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")).resolve(),
        Path(os.environ.get("ProgramData", "C:/ProgramData")).resolve(),
        (Path.home() / ".workbuddy").resolve(),
        (Path.home() / ".taybct").resolve(),
        Path("/usr"), Path("/etc"), Path("/var"), Path("/opt"), Path("/bin"), Path("/sbin"), Path("/System"),
    ]
    for f in forbidden:
        try:
            if rp == f or f in rp.parents:
                return True, "目标属于系统或工具保护目录（或其子目录）（%s）" % s
        except OSError:
            continue
    return False, ""


def _git_uncommitted_info(project_dir):
    pdir = Path(project_dir)
    if not (pdir / ".git").is_dir() or not shutil.which("git"):
        return {"is_git": False}
    rc, out = _run(["git", "-C", str(pdir), "status", "--porcelain"], timeout=20)
    if rc != 0:
        return {"is_git": True, "status_ok": False}
    lines = [l for l in out.splitlines() if l.strip()]
    # 忽略 .taybct 运行状态文件
    filtered = [l for l in lines if not l[3:].strip('"').startswith(".taybct/")]
    return {"is_git": True, "status_ok": True, "count": len(filtered),
            "samples": [l[:120] for l in filtered[:10]]}


def _dir_summary(path):
    p = Path(path)
    if not p.is_dir():
        return "不存在"
    try:
        entries = sum(1 for _ in p.iterdir())
    except OSError:
        return "无法读取目录内容"
    return "存在，顶层条目 %d 个" % entries


def build_plan(data, ledger_path, include_raw="default", components_raw=None,
               keep_project=False, backup_project=False, exclude_raw=""):
    include_set, unknown_inc = parse_include(include_raw)
    explicit_excludes = set()
    if exclude_raw:
        for t in str(exclude_raw).split(","):
            t = t.strip()
            if t:
                explicit_excludes.add(t)
                include_set.discard(t)
    # configs 回滚只在保留项目目录时生成对应动作，此时默认自动启用（除非显式 --exclude configs）
    keep_configs_if_kept = True

    os_name = os_kind()
    events = data.get("events") or []
    project = data.get("project") or {}
    project_dir_str = project.get("dir") or ""
    frontend_dir_str = project.get("frontend_dir") or ""
    scaffold = project.get("type") or "cloud"
    baseline_tools = _baseline_tools(data)
    baseline_docker = _baseline_docker(data)
    init_docker = _init_docker(data)
    baseline_dirs = (data.get("baseline") or {}).get("dirs") or {}

    baseline_containers = set(baseline_docker.get("all_containers") or []) | set(
        baseline_docker.get("running_containers") or []) | set(init_docker.get("all_containers") or [])
    baseline_volumes = set(baseline_docker.get("volumes") or []) | set(init_docker.get("volumes") or [])
    baseline_networks = set(baseline_docker.get("networks") or []) | set(init_docker.get("networks") or [])
    baseline_images = set(baseline_docker.get("images") or []) | set(init_docker.get("images") or [])

    actions = []
    protected = []
    warnings = []
    manual_followups = []

    def add_action(category, kind, target, note, risk="low", safe=True, default_included=True,
                   selected_extra_check=True, executable=True, meta=None, preview=None):
        if category == "configs":
            base_selected = ("configs" in include_set or keep_configs_if_kept) and ("configs" not in explicit_excludes)
        else:
            base_selected = category in include_set
        intended = bool(base_selected and selected_extra_check)
        is_selected = bool(intended and executable)
        act = {
            "id": "A%03d" % (len(actions) + 1),
            "category": category,
            "action": kind,
            "target": str(target or ""),
            "risk": risk,
            "safe": bool(safe),
            "default_selected": bool(default_included),
            "selected": is_selected,
            "executable": bool(executable),
            "note": note,
            "commands_preview": preview or [],
            "meta": meta or {},
        }
        actions.append(act)
        if not executable and intended:
            manual_followups.append({
                "target": act["target"], "category": category, "action": kind,
                "reason": note, "commands": preview or [],
            })
        return act

    def add_protected(kind, target, reason):
        protected.append({"type": kind, "target": str(target or ""), "reason": reason})

    # 0. 其他台账的交叉引用检查（防止卸载 A 项目把 B 项目正在用的工具/容器卸掉）
    other_records = []
    cur_dir_resolved = str(Path(project_dir_str).expanduser().resolve()) if project_dir_str else ""
    for lpath, ldata in _scan_ledgers():
        if str(lpath) == str(ledger_path):
            continue
        odir = (ldata.get("project") or {}).get("dir") or ""
        if odir and Path(odir).expanduser().exists():
            ev_env = [e.get("target") for e in (ldata.get("events") or [])
                      if e.get("category") == "env" and e.get("action") == "install"
                      and e.get("status") == "ok"]
            ocontainers = [e.get("target") for e in (ldata.get("events") or [])
                           if e.get("category") == "middleware" and e.get("action") == "start"]
            other_records.append({
                "record_id": ldata.get("record_id"), "project_dir": odir,
                "env_targets": ev_env, "containers": ocontainers,
            })

    # 1. runtime：停止后端（必须在删目录/卸 Python 之前）
    pdir_path = Path(project_dir_str).expanduser().resolve() if project_dir_str else None
    taybct_py = (pdir_path / "taybct.py") if pdir_path else None
    if pdir_path and taybct_py and taybct_py.is_file():
        add_action("runtime", "stop-backend", str(pdir_path),
                   "执行 python taybct.py run --stop 停止 init/run 记录的后端进程（仅停止 .taybct/run.json 记录的进程，不强杀未知进程）。前端 dev server 若仍在运行，请同时停止对应后台任务/终端。",
                   risk="low", meta={"cwd": str(pdir_path)},
                   preview=["python taybct.py run --stop"])
    elif pdir_path:
        add_protected("backend-process", str(pdir_path),
                      "项目目录下未找到 taybct.py（可能已删除），跳过 run --stop；请自行确认无残留 Java/Node 进程占用文件。")

    # 2. 中间件：容器/网络（默认），卷/镜像（需显式选入）
    ai_containers, pre_containers = [], []
    ai_volumes, ai_networks, ai_images = [], [], []
    seen = set()
    for ev in events:
        if ev.get("category") != "middleware":
            continue
        action, target = ev.get("action"), str(ev.get("target") or "")
        key = (action, target)
        if key in seen or not target:
            continue
        seen.add(key)
        by_ai = bool(ev.get("by_ai")) and not ev.get("pre_existing")
        if action == "pre-existing" or not by_ai:
            pre_containers.append(target)
            continue
        if action == "start":
            if target in baseline_containers:
                add_protected("docker-container", target, "该容器在基线/init 前快照中已存在，禁止删除（保护用户原有容器）")
            else:
                ai_containers.append(target)
        elif action == "volume-create":
            if target in baseline_volumes:
                add_protected("docker-volume", target, "该卷在 init 前已存在，禁止删除")
            else:
                ai_volumes.append(target)
        elif action == "network-create":
            if target in baseline_networks:
                add_protected("docker-network", target, "该网络在 init 前已存在，禁止删除")
            else:
                ai_networks.append(target)
        elif action == "image-pull":
            if target in baseline_images:
                add_protected("docker-image", target, "该镜像在 init 前已存在（基线镜像列表中），禁止删除")
            else:
                ai_images.append(target)

    for c in ai_containers:
        shared_by = [o["record_id"] for o in other_records if c in o["containers"]]
        note = "删除台账记录由 init 启动的容器（事件 category=middleware/action=start）。不会执行 docker compose down，以免误删同 compose 项目下用户原有容器。"
        if shared_by:
            note += " [注意] 另一未清理台账 %s 也记录了该容器，确认不再需要后一起清理。" % ", ".join(shared_by)
        add_action("middleware", "docker-remove-container", c, note, risk="low",
                   preview=["docker rm -f %s" % c], meta={"name": c})

    for n in ai_networks:
        add_action("middleware", "docker-remove-network", n,
                   "删除 init 新创建的 compose 网络（需先删除相关容器；若网络仍被其他端点占用会安全失败并报告）。",
                   risk="low", preview=["docker network rm %s" % n], meta={"name": n})

    for v in ai_volumes:
        shared_by = [o["record_id"] for o in other_records]
        note = "【高危：清除数据】删除 AI 创建的 Docker 数据卷 %s（内含数据库/对象存储数据，删除后不可恢复）。" % v
        if shared_by:
            note += " 同时存在其他存活项目台账（%s），请确认这些数据不再被需要。" % ", ".join(r for r in shared_by if r)
        add_action("volumes", "docker-remove-volume", v, note, risk="high", safe=False,
                   default_included=False, preview=["docker volume rm %s" % v], meta={"name": v})

    for img in ai_images:
        add_action("images", "docker-remove-image", img,
                   "删除 init 拉取且基线中不存在的镜像 %s（可选；若其他容器仍在使用该镜像，docker rmi 会安全失败）。" % img,
                   risk="medium", safe=False, default_included=False,
                   preview=["docker rmi %s" % img], meta={"name": img})

    for c in sorted(set(pre_containers) | (baseline_containers - set(ai_containers))):
        if c.startswith("taybct-") or c in pre_containers:
            add_protected("docker-container", c, "init 前已在运行的原有容器（pre_existing），本技能绝不停止或删除")

    # 3. daemon.json（默认还原；若 Docker 本体也在本次卸载范围内则跳过）
    dc_events = [e for e in events if e.get("category") == "docker-config" and e.get("by_ai", True)]
    first_dc = dc_events[0] if dc_events else None
    env_selection_preview = _collect_eligible_env(data, other_records)
    docker_uninstall_planned = (
        "env" in include_set and
        _component_selected("docker", "docker", components_raw) and
        any(x["target"] == "docker" for x in env_selection_preview["eligible"])
    )
    if first_dc:
        cfg = str(first_dc.get("target") or (first_dc.get("detail") or {}).get("path") or "")
        d0 = first_dc.get("detail") or {}
        existed_before = bool(first_dc.get("pre_existing") or d0.get("existed_before"))
        backup_path = str(d0.get("backup_path") or "")
        mirrors_before = d0.get("mirrors_before") or []
        added_mirrors = list((d0.get("mirrors_after") or []))
        if existed_before:
            if docker_uninstall_planned:
                add_protected("docker-config", cfg, "Docker Desktop/Engine 本体已选入卸载，无需再还原 daemon.json")
            elif backup_path and Path(backup_path).is_file():
                add_action("daemon-json", "restore-daemon-json", cfg,
                           "daemon.json 在 AI 修改前已存在（用户原有配置），用 AI 首次写入前的备份还原；当前文件会先另存备份。还原后需重启 Docker 生效。",
                           risk="medium", preview=[
                               "备份当前 daemon.json 后复制 %s -> %s" % (backup_path, cfg),
                               "重启 Docker（Docker Desktop 重启 / sudo systemctl restart docker）",
                           ], meta={"mode": "restore-backup", "path": cfg, "backup": backup_path})
            else:
                # 备份丢失时，仅移除 AI 新增的镜像源、保留其余字段
                add_action("daemon-json", "strip-ai-mirrors", cfg,
                           "daemon.json 原有备份 %s 不可用，改用保守方式：只从 registry-mirrors 中剔除 AI 写入时新增的镜像源并恢复原顺序，保留文件其他字段，绝不删除整个文件。还原后需重启 Docker。" % (backup_path or "(无)"),
                           risk="medium", safe=False, preview=[
                               "从 %s 的 registry-mirrors 移除 AI 新增镜像源 %s" % (cfg, ", ".join(added_mirrors) or "见台账"),
                           ], meta={"mode": "strip-mirrors", "path": cfg, "added": added_mirrors, "before": mirrors_before})
        else:
            add_action("daemon-json", "remove-or-clean-created-daemon-json", cfg,
                       "daemon.json 在 AI 修改前不存在（由 AI 新建）：若当前内容仍只包含 AI 写入的 registry-mirrors 则删除该文件；若用户在之后又添加了其他字段/镜像源，则只移除 AI 新增的 registry-mirrors、保留文件其余内容。操作前会备份当前文件。还原后需重启 Docker。",
                       risk="medium", preview=[
                           "检查并清理/删除 AI 新建的 %s（先备份当前文件）" % cfg,
                           "重启 Docker（Docker Desktop 重启 / sudo systemctl restart docker）",
                       ], meta={"mode": "clean-or-delete-created", "path": cfg, "added": added_mirrors})

    # 4. 项目目录与配置回滚
    project_ev = None
    for ev in events:
        if ev.get("category") == "project" and ev.get("action") == "create":
            project_ev = ev
            break
    config_events = [e for e in events if e.get("category") in ("config",) and e.get("by_ai", True)]
    frontend_config_note_done = False

    can_delete_project_dir = False
    project_protect_reason = ""
    if keep_project:
        project_protect_reason = "用户选择了 --keep-project（保留项目目录，仅回滚 init 生成/修改的配置）"
    elif not pdir_path:
        project_protect_reason = "台账中没有项目目录路径"
    elif not project_ev:
        project_protect_reason = "台账中没有 AI 创建项目的记录（category=project/action=create），项目可能是用户原有项目或已有目录，禁止整体删除目录"
    elif project_ev.get("pre_existing"):
        project_protect_reason = "init 创建项目时该目录已存在（pre_existing=true，AI 是往已有目录写入/生成），为防止误删用户原有文件，不整体删除目录，仅回滚 init 记录的配置"
    else:
        b_pdir = ((baseline_dirs.get("project") or {}).get("path") or "")
        b_exists = (baseline_dirs.get("project") or {}).get("exists")
        if b_exists and b_pdir and Path(b_pdir).resolve() == pdir_path:
            project_protect_reason = "基线快照显示该项目目录在 init 前已存在（baseline.dirs.project.exists=true），不整体删除目录，仅回滚 init 记录的配置"
        else:
            forbidden, why = _path_is_forbidden_dir(pdir_path)
            if forbidden:
                project_protect_reason = "安全护栏拦截：" + why
                can_delete_project_dir = False
            else:
                can_delete_project_dir = True

    # 计划阶段检查未提交/未记录的业务代码
    git_dirty = _git_uncommitted_info(pdir_path) if pdir_path else {"is_git": False}
    if can_delete_project_dir and git_dirty.get("is_git") and git_dirty.get("count"):
        init_created_rels = {str((e.get("detail") or {}).get("path") or "").replace("\\", "/") for e in config_events}
        # 统计非 init 台账记录的改动提示
        warnings.append(
            "项目目录 %s 当前 git 工作区有 %d 处未提交/未跟踪变更（示例：%s）。若这些包含后续业务开发（如 code-maker 生成）且未提交/推送，删除目录将永久丢失；建议先提交/备份，或加 --backup-project。"
            % (pdir_path, git_dirty["count"], "; ".join(git_dirty.get("samples") or [])[:300])
        )

    if can_delete_project_dir and pdir_path:
        add_action("project", "remove-project-dir", str(pdir_path),
                   "删除由 spring-taybct-init 创建的项目目录（台账记录 pre_existing=false）。目录内 init 生成的配置一并清除；全局台账保留在 ~/.taybct/ai-records/ 不受影响。",
                   risk="medium", preview=["删除目录（Python shutil.rmtree）: %s" % pdir_path],
                   meta={"dir": str(pdir_path), "backup": bool(backup_project)})
        if config_events:
            add_protected("project-configs", str(pdir_path / "init 配置文件"),
                          "项目内 init 新建/修改的配置共 %d 条记录，将随 AI 创建的项目目录整体删除一并清理，无需逐个回滚" % len(config_events))
    elif pdir_path:
        add_protected("project-dir", str(pdir_path), project_protect_reason + "（目录现状：%s）" % _dir_summary(pdir_path))
        # 对保留的项目目录逐项做配置回滚
        for ev in config_events:
            target_rel = str(ev.get("target") or (ev.get("detail") or {}).get("path") or "")
            abs_p = Path(str((ev.get("detail") or {}).get("abs_path") or (pdir_path / target_rel))).resolve()
            # 确保文件在项目目录内
            try:
                abs_p.relative_to(pdir_path)
            except ValueError:
                add_protected("config-file", str(abs_p), "路径不在项目目录内，拒绝操作")
                continue
            act_type = ev.get("action")
            rb = ev.get("rollback") or {}
            if act_type == "create" and not ev.get("pre_existing"):
                add_action("configs", "delete-ai-created-config", str(abs_p),
                           "仅删除 init 新建且 init 前不存在的配置文件（保留项目目录时的配置还原）。",
                           risk="low", selected_extra_check=keep_configs_if_kept,
                           preview=["删除文件: %s" % abs_p],
                           meta={"kind": "delete-file", "path": str(abs_p)})
            elif act_type == "modify" and rb.get("type") == "restore-backup" and rb.get("backup_path"):
                bkp = rb["backup_path"]
                exists_bkp = Path(bkp).is_file()
                add_action("configs", "restore-config-backup", str(abs_p),
                           "init 修改过的原有配置文件，用 init 前备份还原%s。" % ("" if exists_bkp else "（警告：备份文件当前不存在，执行时将记为跳过）"),
                           risk="medium", selected_extra_check=keep_configs_if_kept, executable=exists_bkp,
                           preview=["复制 %s -> %s" % (bkp, abs_p)],
                           meta={"kind": "restore-backup", "path": str(abs_p), "backup": bkp})
            elif act_type == "modify" and rb.get("type") == "git-restore":
                add_action("configs", "git-restore-config", target_rel,
                           "init 修改过的 git 跟踪配置文件，在项目根执行 git checkout -- 还原（仅还原该配置文件，不影响其他代码）。",
                           risk="medium", selected_extra_check=keep_configs_if_kept,
                           preview=["git -C \"%s\" checkout -- \"%s\"" % (pdir_path, target_rel)],
                           meta={"kind": "git-restore", "cwd": str(pdir_path), "rel": target_rel})
            elif act_type in ("modify", "delete"):
                add_action("configs", "manual-config-review", str(abs_p),
                           "该配置在 init 前已存在，但没有可用备份/git 回滚依据（rollback.type=%s）。为保护用户原有配置，不自动改动，请人工核对。" % rb.get("type"),
                           risk="high", executable=False, preview=["人工核对文件: %s" % abs_p])

    # 5. 前端目录（只删 AI 克隆且 init 前不存在的目录；用户本地前端绝不删）
    fe_events = [e for e in events if e.get("category") == "frontend" and e.get("action") == "clone" and e.get("by_ai", True)]
    b_fe = baseline_dirs.get("frontend") or {}
    if fe_events:
        for fe in fe_events:
            fe_target = str(fe.get("target") or (fe.get("detail") or {}).get("dir") or "")
            if not fe_target:
                continue
            fe_path = Path(fe_target).expanduser().resolve()
            if fe.get("pre_existing") or (b_fe.get("exists") and b_fe.get("path") and Path(b_fe["path"]).resolve() == fe_path):
                add_protected("frontend-dir", str(fe_path), "该前端目录在 AI 拉取/init 前已存在（pre_existing=true），属于用户原有目录，绝不删除")
                continue
            forbidden, why = _path_is_forbidden_dir(fe_path)
            if forbidden:
                add_protected("frontend-dir", str(fe_path), "安全护栏拦截：" + why)
                continue
            # 若前端目录就在项目目录内部且项目目录已选删除，避免重复
            if can_delete_project_dir and pdir_path and str(fe_path).startswith(str(pdir_path) + os.sep):
                add_protected("frontend-dir", str(fe_path), "前端目录位于本次将被整体删除的项目目录内，随项目目录一并清理")
                continue
            add_action("frontend", "remove-frontend-dir", str(fe_path),
                       "删除 AI 从私有模板仓库克隆的前端目录（init 前不存在；token 从未落盘）。",
                       risk="medium", preview=["删除目录（Python shutil.rmtree）: %s" % fe_path],
                       meta={"dir": str(fe_path), "backup": False})
    elif frontend_dir_str:
        add_protected("frontend-dir", frontend_dir_str,
                      "台账无 AI 克隆前端记录（前端为用户已有本地文件夹或未启用），绝不删除用户本地前端目录")

    # 6. 环境组件卸载（仅台账 env/install 且 status=ok，且基线中不存在，或 node-install）
    if env_selection_preview["protected"]:
        for p in env_selection_preview["protected"]:
            add_protected(p["type"], p["target"], p["reason"])

    for item in env_selection_preview["eligible"]:
        comp_selected = _component_selected(item["target"], item["env_key"], components_raw)
        ev = item["event"]
        info = env_uninstall_command(item["comp"], ev, os_name)
        if docker_uninstall_planned and item["comp"] == "docker":
            pass  # Docker 最后卸载
        note = info["note"]
        risk = info.get("risk", "medium")
        safe = risk != "high"
        shared_others = [o["record_id"] for o in other_records if item["comp"] in (o["env_targets"] or [])]
        if shared_others and item["comp"] != "nvm-node":
            note += " [交叉引用提醒] 其他仍存在的项目台账 %s 也安装过该组件，卸载前请确认那些项目不再需要它。" % ", ".join(shared_others)
        # nvm 卸载前先卸 nvm-node 版本（排序保证）
        preview = info["commands_text"]
        add_action("env", "uninstall-%s" % item["action_kind"], item["target"],
                   note, risk=risk, safe=safe, default_included=False,
                   selected_extra_check=(comp_selected and "env" in include_set),
                   executable=not info["manual"], preview=preview,
                   meta={"comp": item["comp"], "env_key": info["env_key"], "argv": info["argv"]})

    if ("pm" in include_set):
        pass  # 不自动处理 pm-activate
    # corepack 全局激活（pm-activate）始终只给人工建议，绝不自动执行 corepack disable
    pm_seen = set()
    for ev in events:
        if ev.get("category") == "env" and ev.get("action") == "pm-activate" and ev.get("by_ai", True):
            spec = str(ev.get("target") or (ev.get("detail") or {}).get("package_manager") or "pnpm/yarn")
            if spec in pm_seen:
                continue
            pm_seen.add(spec)
            pkg = spec.split("@")[0] if spec else "pnpm"
            manual_followups.append({
                "target": spec, "category": "env", "action": "pm-activate",
                "reason": "包管理器由 AI 通过 corepack 全局激活；corepack disable 会影响本机所有 Node 项目，本技能不自动执行，如确认不再需要可手动执行。",
                "commands": ["corepack disable %s" % pkg],
            })

    # 收集被选中项中 Docker daemon 不可用时的提示（在 plan 只读阶段探测一次 docker info）
    selected_cats = {a["category"] for a in actions if a["selected"]}
    docker_needed = ("middleware" in selected_cats or "volumes" in selected_cats or "images" in selected_cats)
    docker_daemon_ok = None
    if docker_needed and shutil.which("docker"):
        rc, _ = _run(["docker", "info"], timeout=15)
        docker_daemon_ok = (rc == 0)
        if not docker_daemon_ok:
            warnings.append("当前 Docker 守护进程未运行（docker info 失败）：计划中的容器/卷/网络/镜像清理步骤在执行时若 Docker 仍未启动，将记为 manual_required 并给出手动命令，不会静默跳过。")

    # 摘要汇总
    summary = _summarize_for_user(data, actions, protected)
    return {
        "ok": True,
        "mode": "plan",
        "record_id": data.get("record_id"),
        "ledger_path": str(ledger_path),
        "os": os_name,
        "project": project,
        "include": sorted(include_set),
        "components": components_raw if components_raw is not None else "all-eligible-in-env",
        "keep_project": bool(keep_project),
        "backup_project": bool(backup_project),
        "summary": summary,
        "actions": actions,
        "selected_count": sum(1 for a in actions if a["selected"]),
        "protected": protected,
        "manual_followups": manual_followups,
        "warnings": warnings + ([("未知 --include 类别已忽略: %s" % ", ".join(unknown_inc))] if unknown_inc else []),
        "related_records": data.get("_related_records") or [],
        "note": "当前为只读计划，未执行任何删除/卸载/修改。确认无误并获得用户同意后，加 --yes 执行。",
    }


def _collect_eligible_env(data, other_records):
    """汇总台账中可卸载的 AI 环境项，同时把基线已有的工具列入 protected。"""
    baseline_tools = _baseline_tools(data)
    events = data.get("events") or []
    eligible, protected = [], []
    seen = set()

    def comp_key_for_tool(comp):
        return comp

    for ev in events:
        if ev.get("category") != "env" or not ev.get("by_ai", True):
            continue
        action = ev.get("action")
        target = str(ev.get("target") or "")
        status = ev.get("status", "ok")
        pre = bool(ev.get("pre_existing"))
        if action == "install":
            if status != "ok":
                protected.append({"type": "env-tool", "target": target,
                                  "reason": "台账安装事件状态为 %s（非成功自动安装，可能是手动安装提示或失败记录），不自动卸载" % status})
                continue
            b_tool = baseline_tools.get(target) or {}
            if pre or b_tool.get("available"):
                protected.append({"type": "env-tool", "target": target,
                                  "reason": "该工具在 AI 操作前基线快照中已可用（version=%s, path=%s），属于用户原有环境，绝不卸载"
                                            % (b_tool.get("version") or "未知", b_tool.get("path") or "未知")})
                continue
            if target in seen:
                continue
            seen.add(target)
            eligible.append({"comp": target, "target": target, "env_key": target,
                             "action_kind": "component", "event": ev})
        elif action == "node-install":
            if target in seen:
                continue
            seen.add(target)
            eligible.append({"comp": "nvm-node", "target": target, "env_key": "nvm-node",
                             "action_kind": "nvm-node", "event": ev})

    def sort_rank(it):
        try:
            return ENV_UNINSTALL_ORDER.index(it["comp"])
        except ValueError:
            return 99

    # node-install 要排在 nvm 之前；组件去重保护已处理
    eligible.sort(key=sort_rank)
    # 基线已有的其他工具也明确列入保护清单（即使台账误记 install，上面已拦截；未记 install 的基线工具也透明展示）
    already_p = {p["target"] for p in protected}
    for name, info in baseline_tools.items():
        if info.get("available") and name not in already_p:
            protected.append({"type": "env-tool", "target": name,
                              "reason": "用户基线原有工具（version=%s, path=%s），未做任何卸载操作"
                                        % (info.get("version") or "", info.get("path") or "")})
    return {"eligible": eligible, "protected": protected}


def _summarize_for_user(data, actions, protected):
    s = {"to_clean": {}, "protected_counts": {}}
    for a in actions:
        if a["selected"]:
            s["to_clean"].setdefault(a["category"], []).append(a["target"])
    for p in protected:
        s["protected_counts"][p["type"]] = s["protected_counts"].get(p["type"], 0) + 1
    return s


# ---------------------------------------------------------------------------
# 执行（--yes）
# ---------------------------------------------------------------------------

def _make_safe_backup_of_file(src, tag):
    src = Path(src)
    if not src.is_file():
        return ""
    dst = src.with_name(src.name + ".bak-%s-%s" % (tag, ts_compact()))
    shutil.copy2(str(src), str(dst))
    return str(dst)


def _clean_docker_daemon_json(meta):
    """返回 (changed, note)。"""
    cfg = Path(meta["path"])
    mode = meta["mode"]
    if not cfg.is_file():
        return True, "daemon.json 已不存在，无需处理"
    bak_current = _make_safe_backup_of_file(cfg, "before-uninstall")
    try:
        if mode == "restore-backup":
            bkp = Path(meta["backup"])
            if not bkp.is_file():
                return False, "备份文件不存在：%s；未修改 daemon.json（当前内容已备份到 %s）" % (bkp, bak_current)
            shutil.copy2(str(bkp), str(cfg))
            return True, "已用 AI 写入前备份还原 daemon.json（修改前文件已备份至 %s）；请重启 Docker 使配置生效" % bak_current
        raw = cfg.read_text(encoding="utf-8", errors="strict")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return False, "daemon.json 不是 JSON 对象，拒绝自动改写（当前文件已备份至 %s）" % bak_current
        if mode == "clean-or-delete-created":
            other_keys = [k for k in parsed.keys() if k != "registry-mirrors"]
            mirrors = parsed.get("registry-mirrors") or []
            added = set(meta.get("added") or [])
            remaining = [m for m in mirrors if m not in added]
            if not other_keys and not remaining:
                cfg.unlink()
                return True, "已删除 AI 新建且内容未超出 AI 写入范围的 daemon.json（原文件已备份至 %s）；请重启 Docker" % bak_current
            parsed["registry-mirrors"] = remaining
            cfg.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return True, "daemon.json 还包含用户后续添加的其他字段/镜像源，已仅移除 AI 添加的 registry-mirrors 并保留文件（备份：%s）；请重启 Docker" % bak_current
        if mode == "strip-mirrors":
            added = set(meta.get("added") or [])
            before = meta.get("before") or []
            mirrors = parsed.get("registry-mirrors") or []
            remaining = [m for m in mirrors if m not in added]
            # 恢复原镜像源顺序（把 before 中存在且当前也在的排在前面）
            ordered = [m for m in before if m in remaining] + [m for m in remaining if m not in before]
            parsed["registry-mirrors"] = ordered
            cfg.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return True, "已从 daemon.json 移除 AI 新增的 registry-mirrors 并保留其余字段（备份：%s）；请重启 Docker" % bak_current
    except json.JSONDecodeError as exc:
        return False, "daemon.json 解析失败（%s），未做修改（备份：%s）" % (exc, bak_current)
    except Exception as exc:
        return False, "处理 daemon.json 异常：%s" % exc
    return False, "未处理的 daemon.json 模式"


def _backup_project_dir(project_dir, record_id):
    dest_dir = record_root() / "backups" / record_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dest_dir / ("project-snapshot-before-uninstall-%s.zip" % ts_compact())
    pdir = Path(project_dir)
    skip_dirs = {".git", "node_modules", "target", "build", ".gradle", "logs", "dist", "__pycache__"}
    max_file = 50 * 1024 * 1024
    skipped = 0
    with zipfile.ZipFile(str(zip_path), "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(str(pdir)):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in files:
                fp = Path(root) / fn
                try:
                    if fp.stat().st_size > max_file:
                        skipped += 1
                        continue
                    zf.write(str(fp), str(fp.relative_to(pdir)))
                except OSError:
                    skipped += 1
    return str(zip_path), skipped


def _rmtree_robust(rp):
    """Windows 下 git 对象文件常为只读，需 chmod 后重试，否则 rmtree 报 WinError 5。"""
    import stat

    def _chmod_and_call(func, path):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    if sys.version_info >= (3, 12):
        def onexc(func, path, _exc):
            _chmod_and_call(func, path)
        shutil.rmtree(str(rp), onexc=onexc)
    else:
        def onerror(func, path, _exc_info):
            _chmod_and_call(func, path)
        shutil.rmtree(str(rp), onerror=onerror)


def _safe_remove_dir(path_str, expect_root_check=True):
    p = Path(path_str).expanduser()
    if p.is_symlink():
        p.unlink()
        return True, "目标是符号链接，仅移除链接本身"
    if not p.exists():
        return True, "目录已不存在（跳过）"
    if not p.is_dir():
        return False, "目标存在但不是目录，拒绝删除"
    if expect_root_check:
        forbidden, why = _path_is_forbidden_dir(p)
        if forbidden:
            return False, "安全护栏拒绝删除：" + why
    rp = p.resolve()
    _rmtree_robust(rp)
    return True, "已删除目录 %s" % rp


def execute_plan(data, ledger_path, plan, restart_docker=False):
    """按 plan 中 selected=true 的动作顺序执行，并写回台账清理记录与生成报告。"""
    results = []
    docker_state = {"checked": False, "ok": False, "containers": set(), "volumes": set(), "networks": set(), "images": set()}

    def ensure_docker():
        if not docker_state["checked"]:
            docker_state["checked"] = True
            docker_bin = shutil.which("docker")
            if not docker_bin:
                docker_state["ok"] = False
                return docker_state
            rc, _ = _run([docker_bin, "info"], timeout=20)
            docker_state["ok"] = (rc == 0)
            if docker_state["ok"]:
                for key, cmd in (
                    ("containers", [docker_bin, "ps", "-a", "--format", "{{.Names}}"]),
                    ("volumes", [docker_bin, "volume", "ls", "--format", "{{.Name}}"]),
                    ("networks", [docker_bin, "network", "ls", "--format", "{{.Name}}"]),
                    ("images", [docker_bin, "images", "--format", "{{.Repository}}:{{.Tag}}"]),
                ):
                    rc2, out = _run(cmd, timeout=20)
                    docker_state[key] = {x.strip() for x in out.splitlines() if x.strip()} if rc2 == 0 else set()
        return docker_state

    # 先记录 Docker 相关镜像去重后的名字，images 检查会用到 tag 匹配
    docker_bin = shutil.which("docker")

    for act in plan["actions"]:
        if not act["selected"]:
            continue
        item = {
            "id": act["id"], "category": act["category"], "action": act["action"],
            "target": act["target"], "status": "", "detail": "",
        }
        kind = act["action"]
        meta = act.get("meta") or {}

        try:
            if kind == "stop-backend":
                rc, out = _run([sys.executable, "taybct.py", "run", "--stop"], timeout=120, cwd=meta.get("cwd"))
                item["status"] = "ok" if rc == 0 else "warning"
                item["detail"] = (out or "")[-600:] + ("\n（退出码非 0，请检查是否仍有残留进程）" if rc != 0 else "")

            elif kind in ("docker-remove-container", "docker-remove-volume", "docker-remove-network", "docker-remove-image"):
                st = ensure_docker()
                if not st["ok"]:
                    item["status"] = "manual_required"
                    item["detail"] = "Docker 守护进程未运行或 CLI 不可用，未执行；请启动 Docker 后手动执行: %s" % " ; ".join(act["commands_preview"])
                else:
                    name = meta.get("name") or act["target"]
                    if kind == "docker-remove-container":
                        if name not in st["containers"]:
                            item["status"], item["detail"] = "skipped", "容器不存在（已清理或从未创建）"
                        else:
                            rc, out = _run([docker_bin, "rm", "-f", name], timeout=60)
                            item["status"] = "ok" if rc == 0 else "failed"
                            item["detail"] = out[-500:]
                    elif kind == "docker-remove-volume":
                        if name not in st["volumes"]:
                            item["status"], item["detail"] = "skipped", "卷不存在"
                        else:
                            rc, out = _run([docker_bin, "volume", "rm", name], timeout=60)
                            item["status"] = "ok" if rc == 0 else "failed"
                            item["detail"] = out[-500:] or "已删除卷"
                    elif kind == "docker-remove-network":
                        if name not in st["networks"]:
                            item["status"], item["detail"] = "skipped", "网络不存在"
                        else:
                            rc, out = _run([docker_bin, "network", "rm", name], timeout=60)
                            item["status"] = "ok" if rc == 0 else "failed"
                            item["detail"] = out[-500:] or "已删除网络"
                    elif kind == "docker-remove-image":
                        # 镜像列表可能带完整仓库前缀，直接用 rmi 结果判断（若已不存在返回错误则记 skipped）
                        rc, out = _run([docker_bin, "image", "inspect", name], timeout=30)
                        if rc != 0:
                            item["status"], item["detail"] = "skipped", "镜像已不存在"
                        else:
                            rc, out = _run([docker_bin, "rmi", name], timeout=120)
                            item["status"] = "ok" if rc == 0 else "failed"
                            item["detail"] = out[-500:]

            elif kind in ("restore-daemon-json", "strip-ai-mirrors", "remove-or-clean-created-daemon-json"):
                ok, note = _clean_docker_daemon_json(meta)
                item["status"] = "ok" if ok else "failed"
                item["detail"] = note

            elif kind == "remove-project-dir":
                d = meta.get("dir") or act["target"]
                if meta.get("backup") and Path(d).is_dir():
                    try:
                        zp, sk = _backup_project_dir(d, plan["record_id"])
                        item["detail"] = "删除前已备份项目源码（不含 .git/target/node_modules）到 %s（跳过超大/不可读文件 %d 个）；" % (zp, sk)
                    except Exception as exc:
                        item["status"] = "failed"
                        item["detail"] = "删除前备份失败（%s），为安全起见已中止删除该目录" % exc
                        results.append(item)
                        continue
                ok, note = _safe_remove_dir(d)
                item["status"] = "ok" if ok else "failed"
                item["detail"] = (item["detail"] + note) if item["detail"] else note

            elif kind == "remove-frontend-dir":
                ok, note = _safe_remove_dir(meta.get("dir") or act["target"])
                item["status"] = "ok" if ok else "failed"
                item["detail"] = note

            elif kind == "delete-ai-created-config":
                p = Path(meta["path"])
                pdir = Path(plan["project"]["dir"]).resolve() if (plan.get("project") or {}).get("dir") else None
                inside = False
                try:
                    if pdir:
                        p.resolve().relative_to(pdir)
                        inside = True
                except ValueError:
                    inside = False
                if inside and p.is_file():
                    os.chmod(str(p), 0o666)
                    p.unlink()
                    item["status"], item["detail"] = "ok", "已删除 init 新建的配置文件"
                elif not p.exists():
                    item["status"], item["detail"] = "skipped", "文件已不存在"
                else:
                    item["status"], item["detail"] = "failed", "文件不存在或不在项目目录内，拒绝删除"

            elif kind == "restore-config-backup":
                bkp, dst = Path(meta["backup"]), Path(meta["path"])
                if bkp.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(bkp), str(dst))
                    item["status"], item["detail"] = "ok", "已从备份还原配置文件"
                else:
                    item["status"], item["detail"] = "failed", "备份文件不存在: %s" % bkp

            elif kind == "git-restore-config":
                rc, out = _run(["git", "-C", meta["cwd"], "checkout", "--", meta["rel"]], timeout=30)
                item["status"] = "ok" if rc == 0 else "failed"
                item["detail"] = out[-400:] or "已执行 git checkout 还原"

            elif kind.startswith("uninstall-") and act["category"] == "env":
                argv = meta.get("argv")
                if not argv:
                    item["status"], item["detail"] = "manual_required", "无自动卸载命令，请参考手动命令"
                else:
                    timeout = 600 if meta.get("comp") == "docker" else 300
                    rc, out = _run(argv, timeout=timeout)
                    item["status"] = "ok" if rc == 0 else "failed"
                    item["detail"] = (out or "")[-1000:]
                    if rc != 0:
                        item["detail"] += "\n[提示] 卸载失败常见原因：权限不足（需管理员/sudo）、程序正在运行、nvm 当前版本被占用或组件已手动卸载。手动命令：%s" % " ; ".join(act["commands_preview"])

            else:
                item["status"], item["detail"] = "manual_required", "未自动执行，请按 commands_preview 人工处理"

        except Exception as exc:
            item["status"], item["detail"] = "failed", "执行异常：%s" % exc
        results.append(item)

    # Docker 配置已还原/清理：提醒重启，按需尝试重启
    daemon_touched = any(r["category"] == "daemon-json" and r["status"] == "ok" for r in results)
    restart_info = {"needed": daemon_touched, "attempted": False, "detail": ""}
    if daemon_touched and restart_docker and shutil.which("docker"):
        restart_info["attempted"] = True
        if os_kind() == "linux" and shutil.which("systemctl"):
            sp, can_auto, snote = _sudo_prefix()
            if can_auto:
                rc, out = _run(sp + ["systemctl", "restart", "docker"], timeout=120)
                restart_info["detail"] = "systemctl restart docker rc=%d %s" % (rc, out[-200:])
            else:
                restart_info["detail"] = snote or "请手动执行 sudo systemctl restart docker"
        elif os_kind() != "linux":
            rc, out = _run([docker_bin, "desktop", "restart"], timeout=180) if docker_bin else (-1, "")
            restart_info["detail"] = "docker desktop restart rc=%d：%s（若提示不支持该子命令，请手动退出并重新启动 Docker Desktop）" % (rc, out[-300:])
    elif daemon_touched:
        restart_info["detail"] = "daemon.json 已更新，Docker 尚未重启加载；请重启 Docker Desktop（或执行 docker desktop restart / sudo systemctl restart docker）。"

    # 写回台账（保留全局台账，追加 cleanups 与 cleanup 事件；失败不影响已执行结果）
    ledger_note = ""
    try:
        _, cur = load_latest_ledger(ledger_path)
        cleanup_entry = {
            "at": now_iso(),
            "by_skill": "spring-taybct-uninstaller",
            "include": plan["include"],
            "results": results,
            "restart_info": restart_info,
        }
        cur.setdefault("cleanups", []).append(cleanup_entry)
        events = cur.setdefault("events", [])
        for r in results:
            events.append({
                "id": len(events) + 1,
                "at": now_iso(),
                "category": "cleanup",
                "action": r["action"],
                "target": r["target"],
                "by_ai": True,
                "pre_existing": False,
                "status": r["status"],
                "detail": {"text": r["detail"][:1000], "ref_action": r["id"]},
                "rollback": {},
            })
        _write_json_atomic(ledger_path, cur)
        ledger_note = "清理结果已追加写入原台账（保留审计痕迹，未删除台账）。"
    except Exception as exc:
        ledger_note = "写回台账失败（不影响上述实际清理结果）：%s" % exc

    report_dir = record_root() / REPORT_SUBDIR
    report_path = report_dir / ("%s-%s.json" % (plan["record_id"], ts_compact()))
    summary_counts = {}
    for r in results:
        summary_counts[r["status"]] = summary_counts.get(r["status"], 0) + 1
    report = {
        "ok": True,
        "mode": "execute",
        "record_id": plan["record_id"],
        "executed_at": now_iso(),
        "ledger_path": str(ledger_path),
        "report_path": str(report_path),
        "summary_counts": summary_counts,
        "results": results,
        "manual_followups": plan.get("manual_followups") or [],
        "restart_info": restart_info,
        "protected": plan.get("protected") or [],
        "ledger_note": ledger_note,
        "warnings": plan.get("warnings") or [],
    }
    _write_json_atomic(report_path, report)

    # 可选归档台账（移动到 archive/，永不物理删除）
    archive_info = ""
    failed_cnt = summary_counts.get("failed", 0)
    if plan.get("archive_record") and failed_cnt == 0:
        try:
            src = Path(ledger_path)
            dst_dir = record_root() / ARCHIVE_SUBDIR
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / src.name
            if src.resolve().parent == record_root().resolve():
                os.replace(str(src), str(dst))
                archive_info = "已将台账归档到 %s（未删除，可追溯）。" % dst
                report["archived_ledger"] = str(dst)
            else:
                archive_info = "台账不在默认目录（可能已归档），未移动。"
        except Exception as exc:
            archive_info = "台账归档失败（原文件保留）：%s" % exc
    elif plan.get("archive_record") and failed_cnt:
        archive_info = "存在 failed 项，为便于重试暂不自动归档台账。"

    report["archive_info"] = archive_info
    _write_json_atomic(report_path, report)
    return report


def load_latest_ledger(ledger_path):
    p = Path(ledger_path)
    return p, _load_json_file(p)


# ---------------------------------------------------------------------------
# 输出格式化
# ---------------------------------------------------------------------------

def print_plan_human(plan):
    print("=" * 78)
    print("spring-taybct 卸载清理计划（只读预览，尚未执行任何操作）")
    print("=" * 78)
    print("台账 record_id : %s" % plan["record_id"])
    print("台账文件       : %s" % plan["ledger_path"])
    pj = plan.get("project") or {}
    print("项目目录       : %s（类型=%s，来源=%s）" % (pj.get("dir"), pj.get("type") or "未知", pj.get("mode") or "未知"))
    print("前端目录       : %s" % (pj.get("frontend_dir") or "(未启用/未记录)"))
    print("本次生效类别   : %s" % ", ".join(plan["include"]))
    print("环境卸载范围   : %s" % plan["components"])
    print("待执行选中动作 : %d 个" % plan["selected_count"])

    cat_titles = {
        "runtime": "0. 停止运行中的服务",
        "middleware": "1. 清理 AI 启动/创建的 Docker 容器与网络",
        "volumes": "2. 删除 AI 创建的 Docker 数据卷（清除数据库数据）",
        "images": "3. 清理 AI 拉取的 Docker 镜像",
        "daemon-json": "4. 还原/清理 Docker 镜像源 daemon.json",
        "project": "5. 删除 AI 创建的项目目录",
        "frontend": "6. 删除 AI 克隆的前端目录",
        "configs": "7. 回滚项目内 init 新建/修改的配置（保留项目目录时）",
        "env": "8. 卸载台账记录的 AI 安装环境组件（仅基线中原本没有的）",
    }
    for cat in cat_titles:
        items = [a for a in plan["actions"] if a["category"] == cat]
        if not items:
            continue
        sel_items = [a for a in items if a["selected"]]
        unsel_items = [a for a in items if not a["selected"]]
        print("\n%s（选中 %d / 共 %d）" % (cat_titles[cat], len(sel_items), len(items)))
        for a in sel_items:
            tag = "安全" if a["safe"] else "高风险/需确认"
            print("  [%s][%s][%s] %s" % (a["id"], tag, a["action"], a["target"]))
            print("       %s" % a["note"])
            for c in a["commands_preview"][:3]:
                print("       $ %s" % c)
        for a in unsel_items[:15]:
            print("  [未勾选][%s] %s -- 加 --include 包含该类别（env 还需匹配 --components）后才会执行" % (a["category"], a["target"]))
        if len(unsel_items) > 15:
            print("  ... 另有 %d 个未勾选项（详见 --json）" % (len(unsel_items) - 15))

    print("\n【严格保护、绝不触碰的用户原有内容】（共 %d 项）" % len(plan["protected"]))
    for p in plan["protected"][:60]:
        print("  - [%s] %s：%s" % (p["type"], p["target"], p["reason"]))
    if len(plan["protected"]) > 60:
        print("  ... 其余 %d 项详见 --json 的 protected 字段" % (len(plan["protected"]) - 60))

    if plan["manual_followups"]:
        print("\n【需人工跟进、脚本不自动执行的事项】")
        for m in plan["manual_followups"]:
            print("  - %s：%s" % (m["target"], m["reason"]))
            for c in m["commands"]:
                print("      $ %s" % c)

    if plan["warnings"]:
        print("\n【注意事项 / 警告】")
        for w in plan["warnings"]:
            print("  ! %s" % w)
    print("\n%s" % plan["note"])


def print_exec_human(rep):
    print("=" * 78)
    print("spring-taybct 卸载清理执行结果")
    print("=" * 78)
    print("记录 ID: %s" % rep["record_id"])
    print("状态统计: %s" % json.dumps(rep["summary_counts"], ensure_ascii=False))
    for r in rep["results"]:
        print("  [%s][%s/%s] %s -> %s" % (r["status"], r["category"], r["action"], r["target"], r["detail"][:300]))
    print("\n%s" % rep["restart_info"]["detail"])
    if rep.get("manual_followups"):
        print("\n仍需人工跟进：")
        for m in rep["manual_followups"]:
            print("  - %s: %s" % (m["target"], m["reason"]))
            for c in m["commands"]:
                print("      $ %s" % c)
    print("\n%s" % rep["ledger_note"])
    if rep.get("archive_info"):
        print(rep["archive_info"])
    print("详细执行报告: %s" % rep["report_path"])


def cmd_list(json_mode):
    records = []
    for lpath, data in _scan_ledgers():
        pj = data.get("project") or {}
        pdir = pj.get("dir") or ""
        cleanups = data.get("cleanups") or []
        records.append({
            "record_id": data.get("record_id") or lpath.stem,
            "path": str(lpath),
            "created_at": data.get("created_at"),
            "project_dir": pdir,
            "project_type": pj.get("type"),
            "mode": pj.get("mode"),
            "frontend_dir": pj.get("frontend_dir"),
            "project_dir_exists": bool(pdir and Path(pdir).exists()),
            "events": len(data.get("events") or []),
            "cleanup_runs": len(cleanups),
        })
    payload = {
        "ok": True,
        "record_root": str(record_root()),
        "count": len(records),
        "records": records,
        "note": "空目录或项目已删除的台账仍保留；选定目标后用 --record <record_id> 生成清理计划。",
    }
    if json_mode:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("AI 操作台账目录: %s（共 %d 条）" % (payload["record_root"], len(records)))
        for r in records:
            flag = "项目存在" if r["project_dir_exists"] else "项目目录已不存在"
            print("  - %s  [%s]  类型=%s  目录=%s  已清理%d次" % (
                r["record_id"], flag, r["project_type"] or "?", r["project_dir"], r["cleanup_runs"]))
        if not records:
            print("  （暂无台账。没有台账的项目无法区分 AI 安装与用户原有环境，不能用本技能自动清理系统环境。）")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="按 spring-taybct-init AI 台账删除项目并清理 AI 安装的环境与配置（默认只输出计划，--yes 才执行）")
    parser.add_argument("--list", action="store_true", help="列出本机所有 AI 操作台账（只读）")
    parser.add_argument("--record", default="", help="台账 record_id / latest / 台账文件路径")
    parser.add_argument("--project-dir", default="", help="项目目录（自动读 .taybct/ai-record.json 指针或匹配台账）")
    parser.add_argument("--include", default="default",
                        help="逗号分隔清理类别：default 或 runtime,middleware,daemon-json,project,frontend 以及可选 volumes,images,env（可用 all 表示全部）")
    parser.add_argument("--exclude", default="", help="从 include 中排除的类别（逗号分隔），如 daemon-json")
    parser.add_argument("--components", default=None,
                        help="当包含 env 时指定卸载哪些组件：逗号分隔（如 java,docker,nvm 或 all）。不填表示 include 含 env 时处理全部符合资格的台账环境项")
    parser.add_argument("--keep-project", action="store_true",
                        help="保留项目目录本身，只删除/还原 init 记录过的配置文件（--include 需包含 configs 或 default 自动逻辑；若显式传 --include 请带上 configs）")
    parser.add_argument("--backup-project", action="store_true",
                        help="删除 AI 创建的项目目录前，先把项目源码（排除 .git/target/node_modules 等）打包备份到台账 backups 目录")
    parser.add_argument("--restart-docker", action="store_true",
                        help="执行后若 daemon.json 有变更，尝试重启 Docker 使其生效（默认不自动重启，只提醒）")
    parser.add_argument("--archive-record", action="store_true",
                        help="执行且无 failed 项时，把台账移动到 ai-records/archive/（归档而非删除）")
    parser.add_argument("--yes", action="store_true",
                        help="真正执行计划（默认只输出只读计划）。必须事先获得用户明确确认！")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args(argv)

    if args.list:
        return cmd_list(args.json)

    try:
        ledger_path, data, related = resolve_record(args.record or None, args.project_dir or None)
    except Exception as exc:
        payload = {"ok": False, "error": str(exc), "record_root": str(record_root())}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % exc, file=sys.stderr)
            print("提示：可先运行 python uninstall.py --list --json 查看本机全部台账。", file=sys.stderr)
        return 2

    data["_related_records"] = related
    include_str = args.include
    if args.keep_project:
        cats, _ = parse_include(include_str)
        cats.add("configs")
        include_str = ",".join(sorted(cats))

    plan = build_plan(
        data, ledger_path, include_raw=include_str, components_raw=args.components,
        keep_project=args.keep_project, backup_project=args.backup_project, exclude_raw=args.exclude,
    )
    plan["related_records"] = related

    if not args.yes:
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print_plan_human(plan)
        return 0

    # --yes 执行：只做项目回滚时若 configs 被漏掉，上面 keep_project 已自动补入
    plan_for_exec = dict(plan)
    plan_for_exec["archive_record"] = args.archive_record
    # 执行 selected 计算：selected_extra_check 已经写入 plan 的 selected；但 categories 集合变更在 build_plan 内完成，
    # 这里按 plan 中的 selected 字段直接执行。注意 build_plan 对 configs 的 selected_extra_check 恒为 True。
    rep = execute_plan(data, ledger_path, plan_for_exec, restart_docker=args.restart_docker)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print_exec_human(rep)
    # 有 failed 返回 1，仅 manual_required/warning/skipped 返回 0
    return 1 if rep["summary_counts"].get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
