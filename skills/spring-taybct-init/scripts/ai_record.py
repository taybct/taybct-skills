#!/usr/bin/env python3
"""spring-taybct-init AI 操作留痕（AI 做了什么、什么是用户原有的）。

目的：初始化过程中 AI 会安装系统工具、写 Docker 镜像源配置、拉取前端仓库、
创建项目、启动中间件、由 taybct.py init 生成/修改项目配置文件。
本脚本把「基线（操作前已有）」和「AI 操作事件」记录到本机台账，后续用户想
删除项目或还原环境时，可以据此只处理 AI 自己创建/修改的内容，不破坏用户原有环境。

台账默认位置：~/.taybct/ai-records/<record_id>.json（可用环境变量 TAYBCT_AI_RECORD_DIR 覆盖）
项目内指针：<项目>/.taybct/ai-record.json（指向台账，项目删除后台账仍保留）

常用命令：
  python ai_record.py baseline --project-dir D:/dev/my-cloud --project cloud --mode git --json
  python ai_record.py attach --record <record_id> --project-dir D:/dev/my-cloud --json
  python ai_record.py add --record <record_id> --category env --action install --target java --detail '{"ok":true}'
  python ai_record.py scan-init --record <record_id> --project-dir D:/dev/my-cloud --phase before --json
  python ai_record.py scan-init --record <record_id> --project-dir D:/dev/my-cloud --phase after --scaffold cloud --json
  python ai_record.py show --record <record_id> --json
  python ai_record.py cleanup-plan --record <record_id> --json
  python ai_record.py list --json
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCHEMA = "taybct.ai-record.v1"
EXCLUDE_DIRS = {".git", ".idea", ".gradle", "build", "target", "node_modules", "logs", "out", ".vscode", "__pycache__"}
CONFIG_EXTS = {".yml", ".yaml", ".properties", ".json", ".xml", ".sql", ".db", ".zip", ".jks", ".key", ".conf", ".ini", ".toml", ".env", ".sh", ".bat", ".cmd"}
CONFIG_NAME_HINTS = ("application", "bootstrap", "datasource", "nacos", "keys", "ports", "run.json", "taybct.sql")
KNOWN_CONFIG_PATTERNS = [
    ".taybct/ports.json",
    ".taybct/keys.json",
    ".taybct/run.json",
    ".taybct/images/*",
    ".taybct/jdbc/*",
    ".taybct/rabbitmq/*",
    "_ini/keys/*",
    "_ini/sqlite/*",
    "_ini/pgsql/*",
    "_ini/nacos/*",
    "_ini/logstash/*",
    "**/application-datasource.yml",
]
BACKUP_SIZE_LIMIT = 100 * 1024 * 1024
MANIFEST_SIZE_LIMIT = 2 * 1024 * 1024
EVENT_LIMIT = 400


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def record_root():
    override = os.environ.get("TAYBCT_AI_RECORD_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".taybct" / "ai-records"


def slugify(text):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-._")
    return slug[:40] or "project"


def new_record_id(project_dir):
    return "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), slugify(Path(project_dir).name))


def resolve_record_path(ref):
    """--record 支持记录 id、记录文件路径、或 latest。"""
    ref = str(ref or "").strip()
    if not ref:
        raise FileNotFoundError("未提供记录 id/路径")
    root = record_root()
    if ref == "latest":
        files = sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise FileNotFoundError("尚无任何记录：%s" % root)
        return files[0]
    p = Path(ref).expanduser()
    if p.is_file():
        return p.resolve()
    for cand in (root / ref, root / (ref + ".json"), root / ref / "record.json"):
        if cand.is_file():
            return cand.resolve()
    raise FileNotFoundError("找不到记录 %s（记录目录: %s）" % (ref, root))


def resolve_record_by_project(project_dir):
    p = Path(project_dir).expanduser().resolve()
    pointer = p / ".taybct" / "ai-record.json"
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            ledger = data.get("ledger_path")
            if ledger and Path(ledger).is_file():
                return Path(ledger).resolve()
            rid = data.get("record_id")
            if rid:
                return resolve_record_path(rid)
        except Exception:
            pass
    # 回退：在记录目录里找 project.dir 相同的最近记录
    root = record_root()
    best = None
    if root.is_dir():
        for f in root.glob("*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            pdir = str((data.get("project") or {}).get("dir") or "")
            if pdir and Path(pdir).resolve() == p:
                if best is None or f.stat().st_mtime > best.stat().st_mtime:
                    best = f
    if best is not None:
        return best.resolve()
    raise FileNotFoundError("项目 %s 没有 AI 操作记录（缺少 .taybct/ai-record.json）" % p)


def load_record(ref):
    path = resolve_record_path(ref)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError("记录文件 schema 不匹配: %s" % path)
    return path, data


def save_record(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = now_iso()
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _clean_detail(detail):
    if detail is None:
        return {}
    if isinstance(detail, dict):
        return detail
    return {"value": detail}


def append_event(ref, category, action, target="", by_ai=True, pre_existing=False,
                 detail=None, rollback=None, status="ok"):
    """向台账追加一条事件（脚本内部使用；失败抛出异常，调用方需自行兜底）。"""
    path, data = load_record(ref)
    events = data.setdefault("events", [])
    event = {
        "id": len(events) + 1,
        "at": now_iso(),
        "category": category,
        "action": action,
        "target": target,
        "by_ai": bool(by_ai),
        "pre_existing": bool(pre_existing),
        "status": status,
        "detail": _clean_detail(detail),
        "rollback": rollback or {},
    }
    events.append(event)
    save_record(path, data)
    return event


def safe_append_event(ref, **kwargs):
    """脚本集成用：记录失败不影响主流程，只打印告警。"""
    if not ref:
        return None
    try:
        return append_event(ref, **kwargs)
    except Exception as exc:
        sys.stderr.write("[WARN] 写入 AI 操作记录失败（不影响本次操作）: %s\n" % exc)
        return None


def _run(cmd, timeout=20, cwd=None):
    cmd = [str(x) for x in cmd]
    if os.name == "nt" and cmd and cmd[0].lower().endswith((".cmd", ".bat")):
        cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", cmd[0]] + cmd[1:]
    try:
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
            text=True, encoding="utf-8", errors="replace", cwd=str(cwd) if cwd else None,
        )
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        return -1, "not found"
    except Exception as exc:
        return -1, str(exc)


def _first_version(text):
    m = re.search(r"(\d+(?:\.\d+)+)", str(text or ""))
    if m:
        return m.group(1)
    lines = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    return lines[0][:60] if lines else ""


def _tool_version(name, exe, args):
    if name == "python":
        return {"available": True, "path": sys.executable, "version": platform.python_version()}
    path = shutil.which(exe)
    if not path:
        return {"available": False, "path": "", "version": ""}
    rc, out = _run([path] + list(args), timeout=15)
    if name == "java":
        m = re.search(r'version "([^"]+)"', out or "")
        version = m.group(1) if m else _first_version(out)
    else:
        version = _first_version(out)
    return {"available": True, "path": path, "version": version if rc == 0 or out else ""}


def detect_nvm_safe():
    try:
        import frontend_info
        nvm = frontend_info.detect_nvm()
        return {
            "available": bool(nvm.get("available")),
            "path": nvm.get("path") or "",
            "version": str(nvm.get("version") or ""),
            "kind": nvm.get("kind") or "",
        }
    except Exception:
        return {"available": False, "path": "", "version": "", "kind": ""}


def snapshot_tools():
    specs = [
        ("python", "python", ["--version"]),
        ("git", "git", ["--version"]),
        ("java", "java", ["-version"]),
        ("mvn", "mvn", ["-v"]),
        ("docker", "docker", ["--version"]),
        ("node", "node", ["-v"]),
        ("npm", "npm", ["--version"]),
        ("pnpm", "pnpm", ["--version"]),
        ("yarn", "yarn", ["--version"]),
        ("bun", "bun", ["--version"]),
        ("corepack", "corepack", ["--version"]),
    ]
    tools = {}
    for name, exe, args in specs:
        try:
            tools[name] = _tool_version(name, exe, args)
        except Exception as exc:
            tools[name] = {"available": False, "path": "", "version": "", "error": str(exc)}
    tools["nvm"] = detect_nvm_safe()
    return tools


def docker_snapshot():
    """只读采集 Docker 当前状态（容器/卷/网络/镜像/daemon.json 镜像源）。"""
    snap = {
        "docker_available": False,
        "daemon_ok": False,
        "running_containers": [],
        "all_containers": [],
        "volumes": [],
        "networks": [],
        "images": [],
        "daemon_json": {},
    }
    docker = shutil.which("docker")
    if not docker:
        return snap
    snap["docker_available"] = True
    rc, _ = _run([docker, "info"], timeout=30)
    snap["daemon_ok"] = rc == 0
    if not snap["daemon_ok"]:
        return snap

    def lines(cmd):
        rc2, out = _run(cmd, timeout=20)
        if rc2 != 0:
            return []
        return [x.strip() for x in (out or "").splitlines() if x.strip()]

    snap["running_containers"] = lines([docker, "ps", "--format", "{{.Names}}"])
    snap["all_containers"] = lines([docker, "ps", "-a", "--format", "{{.Names}}"])
    snap["volumes"] = lines([docker, "volume", "ls", "--format", "{{.Name}}"])
    snap["networks"] = lines([docker, "network", "ls", "--format", "{{.Name}}"])
    snap["images"] = lines([docker, "images", "--format", "{{.Repository}}:{{.Tag}}"])

    try:
        import docker_mirror
        cfg = docker_mirror.docker_config_path()
        existed = cfg.is_file()
        mirrors = docker_mirror.read_mirrors(cfg)
        sha = ""
        if existed:
            try:
                sha = hashlib.sha256(cfg.read_bytes()).hexdigest()
            except OSError:
                sha = ""
        snap["daemon_json"] = {
            "path": str(cfg),
            "existed": existed,
            "sha256": sha,
            "mirrors": mirrors,
        }
    except Exception as exc:
        snap["daemon_json"] = {"error": str(exc)}
    return snap


def dir_state(path):
    p = Path(path).expanduser().resolve()
    exists = p.exists()
    is_dir = p.is_dir() if exists else False
    empty = False
    entries = 0
    if is_dir:
        try:
            entries = sum(1 for _ in p.iterdir())
            empty = entries == 0
        except OSError:
            pass
    return {"path": str(p), "exists": exists, "is_dir": is_dir, "empty": empty, "entries": entries}


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_files(root, patterns):
    root = Path(root)
    seen = set()
    for pattern in patterns:
        for p in root.glob(pattern):
            if p.is_file():
                try:
                    rel = p.relative_to(root).as_posix()
                except ValueError:
                    continue
                if rel not in seen:
                    seen.add(rel)
                    yield p, rel


def _manifest(root):
    root = Path(root)
    data = {}
    if not root.is_dir():
        return data
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        try:
            rel_dir = Path(dirpath).relative_to(root).as_posix()
        except ValueError:
            rel_dir = ""
        # .taybct 只记录状态 json（ports.json / keys.json / run.json），跳过 images/extract 等大目录
        if rel_dir == ".taybct":
            dirnames[:] = []
        for name in filenames:
            if rel_dir == ".taybct" and name in ("ai-record.json",):
                continue
            p = Path(dirpath) / name
            try:
                st = p.stat()
                rel = p.relative_to(root).as_posix()
            except OSError:
                continue
            entry = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
            if st.st_size <= MANIFEST_SIZE_LIMIT:
                try:
                    entry["sha256"] = _sha256_file(p)
                except OSError:
                    pass
            data[rel] = entry
    return data


def _git_info(root):
    root = Path(root)
    if not (root / ".git").exists():
        return {"is_git": False, "head": "", "status": {}}
    rc, head = _run(["git", "-C", str(root), "rev-parse", "HEAD"], timeout=15)
    rc2, out = _run(["git", "-C", str(root), "status", "--porcelain"], timeout=20)
    status = {}
    if rc2 == 0:
        for line in (out or "").splitlines():
            if len(line) >= 4:
                status[line[3:].strip().strip('"')] = line[:2].strip()
    return {"is_git": True, "head": head.strip() if rc == 0 else "", "status": status}


def _compose_images(root):
    compose = Path(root) / "docker-compose.yml"
    if not compose.is_file():
        return []
    images = []
    try:
        text = compose.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    for m in re.finditer(r"^\s*image:\s*[\"']?([^\s\"'#]+)", text, re.M):
        img = m.group(1).strip()
        if img and img not in images:
            images.append(img)
    return images


def _is_config_path(rel):
    p = Path(rel)
    if p.suffix.lower() in CONFIG_EXTS:
        return True
    low = rel.lower()
    if low.startswith("_ini/") or low.startswith(".taybct/"):
        return True
    return any(h in low for h in CONFIG_NAME_HINTS)


def _uninstall_hints(component, os_kind):
    win = {
        "python": "winget uninstall --id Python.Python.3.12",
        "git": "winget uninstall --id Git.Git",
        "java": "winget uninstall --id EclipseAdoptium.Temurin.21.JDK",
        "maven": "winget uninstall --id Apache.Maven",
        "docker": "winget uninstall --id Docker.DockerDesktop",
        "nvm": "winget uninstall --id CoreyButler.NVMforWindows",
        "node": "winget uninstall --id OpenJS.NodeJS.LTS",
        "pnpm": "corepack disable（或 npm uninstall -g pnpm）",
        "yarn": "corepack disable（或 npm uninstall -g yarn）",
    }
    mac = {
        "python": "brew uninstall python@3.12",
        "git": "brew uninstall git",
        "java": "brew uninstall --cask temurin@21",
        "maven": "brew uninstall maven",
        "docker": "brew uninstall --cask docker",
        "nvm": "brew uninstall nvm",
        "node": "brew uninstall node",
        "pnpm": "brew uninstall pnpm",
        "yarn": "brew uninstall yarn",
    }
    if os_kind == "windows":
        return win.get(component, "通过安装时使用的包管理器卸载 %s" % component)
    if os_kind == "macos":
        return mac.get(component, "通过 Homebrew 卸载 %s" % component)
    linux = {
        "python": "sudo apt-get remove --purge python3 python3-pip",
        "git": "sudo apt-get remove --purge git",
        "java": "sudo apt-get remove --purge openjdk-21-jdk",
        "maven": "sudo apt-get remove --purge maven",
        "docker": "按 Docker 官方卸载文档移除 docker-ce / docker-compose-plugin",
        "nvm": "rm -rf \"$NVM_DIR\" 并移除 shell 配置中的 nvm 初始化行",
        "node": "sudo apt-get remove --purge nodejs npm",
        "pnpm": "corepack disable（或 sudo npm uninstall -g pnpm）",
        "yarn": "corepack disable（或 sudo npm uninstall -g yarn）",
    }
    return linux.get(component, "通过系统包管理器卸载 %s" % component)


def uninstall_hint(component, os_kind=None):
    os_kind = os_kind or ("windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux"))
    return _uninstall_hints(component, os_kind)


# ---------------------------------------------------------------------------
# 命令实现
# ---------------------------------------------------------------------------

def cmd_baseline(args):
    project_dir = Path(args.project_dir).expanduser().resolve()
    frontend_dir = Path(args.frontend_dir).expanduser().resolve() if args.frontend_dir else None
    rid = args.record_id or new_record_id(project_dir)
    root = record_root()
    path = root / (rid + ".json")
    if path.exists():
        raise RuntimeError("记录已存在: %s（请换 --record-id 或删除旧记录）" % path)
    data = {
        "schema": SCHEMA,
        "record_id": rid,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "skill": "spring-taybct-init",
        "os": {
            "kind": "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux"),
            "name": platform.platform(),
            "python": platform.python_version(),
        },
        "project": {
            "type": args.project,
            "mode": args.mode,
            "dir": str(project_dir),
            "frontend_dir": str(frontend_dir) if frontend_dir else "",
            "framework_version": "",
        },
        "baseline": {
            "captured_at": now_iso(),
            "tools": snapshot_tools(),
            "docker": docker_snapshot(),
            "dirs": {
                "project": dir_state(project_dir),
                "frontend": dir_state(frontend_dir) if frontend_dir else None,
            },
        },
        "events": [],
        "backup_dir": str(root / "backups" / rid),
    }
    save_record(path, data)
    payload = {
        "ok": True,
        "record_id": rid,
        "path": str(path),
        "baseline": data["baseline"],
    }
    _emit(args, payload, lambda: _print_baseline(payload))
    return 0


def _print_baseline(payload):
    print("AI 操作记录已创建: %s" % payload["record_id"])
    print("台账文件: %s" % payload["path"])
    b = payload["baseline"]
    present = [k for k, v in b["tools"].items() if v.get("available")]
    print("基线已有工具: %s" % (", ".join(present) or "无"))
    dj = (b.get("docker") or {}).get("daemon_json") or {}
    if dj.get("path"):
        print("Docker daemon.json: %s（存在=%s，镜像源=%s）" % (
            dj.get("path"), dj.get("existed"), ", ".join(dj.get("mirrors") or []) or "无"))
    print("项目目录: %s（存在=%s，为空=%s）" % (
        b["dirs"]["project"]["path"], b["dirs"]["project"]["exists"], b["dirs"]["project"]["empty"]))
    if b["dirs"].get("frontend"):
        fe = b["dirs"]["frontend"]
        print("前端目录: %s（存在=%s，为空=%s）" % (fe["path"], fe["exists"], fe["empty"]))
    print("后续所有安装/写配置/创建项目/init 操作请带 --record %s，完成后可执行 cleanup-plan 生成还原依据。" % payload["record_id"])


def cmd_attach(args):
    path, data = load_record(args.record)
    project_dir = Path(args.project_dir).expanduser().resolve()
    pointer_dir = project_dir / ".taybct"
    pointer_dir.mkdir(parents=True, exist_ok=True)
    pointer = pointer_dir / "ai-record.json"
    pointer.write_text(json.dumps({
        "record_id": data["record_id"],
        "ledger_path": str(path),
        "project_dir": str(project_dir),
        "updated_at": now_iso(),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    data.setdefault("project", {})["dir"] = str(project_dir)
    save_record(path, data)
    payload = {"ok": True, "record_id": data["record_id"], "path": str(path), "pointer": str(pointer)}
    _emit(args, payload, lambda: print("已写入项目记录指针: %s\n台账: %s" % (pointer, path)))
    return 0


def cmd_add(args):
    detail = {}
    if args.detail:
        try:
            detail = json.loads(args.detail)
        except Exception:
            detail = {"text": args.detail}
    rollback = {}
    if args.rollback:
        try:
            rollback = json.loads(args.rollback)
        except Exception:
            rollback = {"note": args.rollback}
    event = append_event(
        args.record, category=args.category, action=args.action, target=args.target,
        by_ai=not args.not_by_ai, pre_existing=args.pre_existing, detail=detail,
        rollback=rollback, status=args.status,
    )
    payload = {"ok": True, "event": event}
    _emit(args, payload, lambda: print("已记录事件 #%d: [%s/%s] %s（by_ai=%s, pre_existing=%s）" % (
        event["id"], event["category"], event["action"], event["target"],
        event["by_ai"], event["pre_existing"])))
    return 0


def _backup_known_files(root, patterns, backup_dir, record_id):
    backed = []
    for p, rel in _iter_files(root, patterns):
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_size > BACKUP_SIZE_LIMIT:
            backed.append({"path": rel, "skipped": "文件超过 %d 字节，未备份" % BACKUP_SIZE_LIMIT})
            continue
        dest = Path(backup_dir) / "files" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(p, dest)
            backed.append({"path": rel, "backup": str(dest), "size": st.st_size,
                           "sha256": _sha256_file(p)})
        except OSError as exc:
            backed.append({"path": rel, "error": str(exc)})
    return backed


def cmd_scan_init(args):
    path, data = load_record(args.record)
    project_dir = Path(args.project_dir).expanduser().resolve()
    scaffold = args.scaffold or (data.get("project") or {}).get("type") or ""
    if args.phase == "before":
        backup_dir = Path(data.get("backup_dir") or (record_root() / "backups" / data["record_id"]))
        backups = _backup_known_files(project_dir, KNOWN_CONFIG_PATTERNS, backup_dir, data["record_id"])
        manifest = _manifest(project_dir)
        git = _git_info(project_dir)
        docker = docker_snapshot()
        data["init_baseline"] = {
            "captured_at": now_iso(),
            "scaffold": scaffold,
            "manifest": manifest,
            "git": git,
            "docker": docker,
            "backups": backups,
        }
        if scaffold:
            data.setdefault("project", {})["type"] = scaffold
        save_record(path, data)
        payload = {
            "ok": True,
            "phase": "before",
            "record_id": data["record_id"],
            "files": len(manifest),
            "git": {"is_git": git["is_git"], "dirty": len(git["status"])},
            "backed_up": [b["path"] for b in backups if b.get("backup")],
            "docker": {
                "daemon_ok": docker.get("daemon_ok"),
                "running_containers": len(docker.get("running_containers") or []),
                "images": len(docker.get("images") or []),
            },
        }
        _emit(args, payload, lambda: print(
            "已记录 init 前基线: 文件 %d 个，备份配置 %d 个，git=%s，Docker 容器 %d 个" % (
                payload["files"], len(payload["backed_up"]), "是" if git["is_git"] else "否",
                payload["docker"]["running_containers"])))
        return 0

    # phase after
    base = data.get("init_baseline") or {}
    if not base:
        raise RuntimeError("尚未执行 scan-init --phase before，无法对比 init 前后变化")
    manifest_before = base.get("manifest") or {}
    manifest_after = _manifest(project_dir)
    git_before = base.get("git") or {"is_git": False, "status": {}}
    git_after = _git_info(project_dir)
    docker_before = base.get("docker") or {}
    docker_after = docker_snapshot()
    backups = {b["path"]: b for b in (base.get("backups") or []) if b.get("backup")}
    git_tracked = set()
    if git_after.get("is_git"):
        rc, out = _run(["git", "-C", str(project_dir), "ls-files"], timeout=20)
        if rc == 0:
            git_tracked = {x.strip() for x in (out or "").splitlines() if x.strip()}

    created = [rel for rel in manifest_after if rel not in manifest_before]
    deleted = [rel for rel in manifest_before if rel not in manifest_after]
    modified = []
    for rel, info in manifest_after.items():
        old = manifest_before.get(rel)
        if not old:
            continue
        if old.get("size") != info.get("size"):
            modified.append(rel)
        elif old.get("sha256") and info.get("sha256") and old["sha256"] != info["sha256"]:
            modified.append(rel)
        elif old.get("mtime_ns") != info.get("mtime_ns"):
            modified.append(rel)
    changed = sorted(set(created) | set(modified) | set(deleted))

    # 排除 init 之前用户已有的 git 脏改动（前后 status 相同的不算 AI 改动）
    pre_dirty = git_before.get("status") or {}
    after_dirty = git_after.get("status") or {}
    ai_dirty = {k: v for k, v in after_dirty.items() if k not in pre_dirty or pre_dirty[k] != v}
    if ai_dirty:
        for rel in ai_dirty:
            if rel not in changed and not rel.startswith("target/") and not rel.startswith("build/"):
                if (project_dir / rel).is_file():
                    changed.append(rel)
                elif rel in manifest_before:
                    changed.append(rel)
        changed = sorted(set(changed))

    recorded = 0
    truncated = 0
    events = []
    for rel in changed:
        if recorded >= EVENT_LIMIT:
            truncated += 1
            continue
        existed_before = rel in manifest_before
        action = "modify" if existed_before else ("delete" if rel in deleted else "create")
        if rel in deleted:
            action = "delete"
        category = "config" if _is_config_path(rel) else "project-file"
        old = manifest_before.get(rel) or {}
        new = manifest_after.get(rel) or {}
        detail = {
            "path": rel,
            "abs_path": str((project_dir / rel).resolve()),
            "existed_before": existed_before,
            "size_before": old.get("size"),
            "size_after": new.get("size"),
        }
        if existed_before and rel in backups:
            rollback = {"type": "restore-backup", "path": str((project_dir / rel).resolve()),
                        "backup_path": backups[rel]["backup"]}
        elif existed_before and rel in git_tracked:
            rollback = {"type": "git-restore", "path": rel}
        elif action == "create":
            rollback = {"type": "delete-file", "path": str((project_dir / rel).resolve())}
        else:
            rollback = {"type": "manual", "note": "init 前已存在且无备份/无 git 跟踪，请人工核对后再恢复"}
        events.append({
            "category": category, "action": action, "target": rel,
            "by_ai": True, "pre_existing": existed_before, "detail": detail, "rollback": rollback,
        })
        recorded += 1

    # 中间件容器 / 卷 / 网络 / 镜像对比
    prefix = "taybct-%s-" % scaffold if scaffold else "taybct-"
    before_running = set(docker_before.get("running_containers") or [])
    after_running = set(docker_after.get("running_containers") or [])
    mw = {"pre_existing_containers": [], "ai_started_containers": [], "new_volumes": [],
          "new_networks": [], "new_images": []}
    for name in sorted(after_running):
        if not name.startswith(prefix):
            continue
        if name in before_running:
            mw["pre_existing_containers"].append(name)
            events.append({
                "category": "middleware", "action": "pre-existing", "target": name,
                "by_ai": False, "pre_existing": True,
                "detail": {"container": name, "note": "init 前已在运行，属于用户原有环境"},
                "rollback": {},
            })
        else:
            mw["ai_started_containers"].append(name)
            events.append({
                "category": "middleware", "action": "start", "target": name,
                "by_ai": True, "pre_existing": False,
                "detail": {"container": name, "scaffold": scaffold},
                "rollback": {"type": "docker-remove-container", "name": name},
            })
    for key, action, rb_type in (("volumes", "volume-create", "docker-remove-volume"),
                                 ("networks", "network-create", "docker-remove-network")):
        before_set = set(docker_before.get(key) or [])
        after_set = set(docker_after.get(key) or [])
        for name in sorted(after_set - before_set):
            if not name.startswith("taybct-"):
                continue
            mw["new_" + key].append(name)
            events.append({
                "category": "middleware", "action": action, "target": name,
                "by_ai": True, "pre_existing": False,
                "detail": {key[:-1]: name},
                "rollback": {"type": rb_type, "name": name},
            })
    expected_images = _compose_images(project_dir)
    before_images = set(docker_before.get("images") or [])
    after_images = set(docker_after.get("images") or [])
    for img in expected_images:
        if img not in before_images and img in after_images:
            mw["new_images"].append(img)
            events.append({
                "category": "middleware", "action": "image-pull", "target": img,
                "by_ai": True, "pre_existing": False,
                "detail": {"image": img, "note": "基线中不存在，由 init 拉取"},
                "rollback": {"type": "docker-remove-image", "name": img},
            })

    for ev in events:
        append_event(path, **ev)

    append_event(
        path, category="init", action="run", target=str(project_dir), by_ai=True, pre_existing=False,
        detail={
            "scaffold": scaffold,
            "changed_files": len(changed),
            "created": sum(1 for x in changed if x in created),
            "modified": sum(1 for x in changed if x in modified),
            "deleted": sum(1 for x in changed if x in deleted),
            "middleware": mw,
            "truncated": truncated,
        },
        rollback={"type": "manual", "note": "按各 config/project-file/middleware 事件的 rollback 逐项还原"},
    )
    # 重新加载：append_event 已把事件写入磁盘，不能用开头加载的旧 data 覆盖
    _, data = load_record(path)
    data.setdefault("project", {})["type"] = scaffold or data["project"].get("type", "")
    save_record(path, data)

    # 写入项目指针（项目删除后全局台账仍保留）
    try:
        pointer_dir = project_dir / ".taybct"
        pointer_dir.mkdir(parents=True, exist_ok=True)
        (pointer_dir / "ai-record.json").write_text(json.dumps({
            "record_id": data["record_id"],
            "ledger_path": str(path),
            "project_dir": str(project_dir),
            "updated_at": now_iso(),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        sys.stderr.write("[WARN] 写入项目记录指针失败: %s\n" % exc)

    payload = {
        "ok": True,
        "phase": "after",
        "record_id": data["record_id"],
        "path": str(path),
        "changed_files": len(changed),
        "created": sorted(x for x in changed if x in created)[:EVENT_LIMIT],
        "modified": sorted(x for x in changed if x in modified)[:EVENT_LIMIT],
        "deleted": sorted(x for x in changed if x in deleted)[:EVENT_LIMIT],
        "truncated": truncated,
        "middleware": mw,
    }
    _emit(args, payload, lambda: print(
        "已记录 init 后变化: 新建 %d、修改 %d、删除 %d；AI 启动容器 %d 个，原有容器 %d 个，新卷 %d 个，新镜像 %d 个%s" % (
            payload["changed_files"] and len(payload["created"]), len(payload["modified"]), len(payload["deleted"]),
            len(mw["ai_started_containers"]), len(mw["pre_existing_containers"]),
            len(mw["new_volumes"]), len(mw["new_images"]),
            "（明细已截断，完整见台账）" if truncated else "")))
    return 0


def _summarize(data):
    base = data.get("baseline") or {}
    tools = base.get("tools") or {}
    events = data.get("events") or []
    summary = {
        "pre_existing_tools": sorted(k for k, v in tools.items() if v.get("available")),
        "missing_at_baseline_tools": sorted(k for k, v in tools.items() if not v.get("available")),
        "ai_installed_components": [],
        "ai_docker_config": [],
        "ai_projects": [],
        "ai_frontend_clones": [],
        "ai_middleware_containers": [],
        "pre_existing_middleware_containers": [],
        "ai_volumes": [],
        "ai_networks": [],
        "ai_images": [],
        "ai_config_created": [],
        "ai_config_modified": [],
        "pre_existing_config": [],
    }
    for ev in events:
        cat, action, target = ev.get("category"), ev.get("action"), ev.get("target", "")
        detail = ev.get("detail") or {}
        if cat == "env" and action in ("install", "node-install", "pm-activate"):
            summary["ai_installed_components"].append({"action": action, "target": target,
                                                       "pre_existing": ev.get("pre_existing", False),
                                                       "at": ev.get("at")})
        elif cat == "docker-config":
            summary["ai_docker_config"].append(ev)
        elif cat == "project" and action == "create":
            summary["ai_projects"].append(ev)
        elif cat == "frontend" and action == "clone":
            summary["ai_frontend_clones"].append(ev)
        elif cat == "middleware":
            if action == "start":
                summary["ai_middleware_containers"].append(target)
            elif action == "pre-existing":
                summary["pre_existing_middleware_containers"].append(target)
            elif action == "volume-create":
                summary["ai_volumes"].append(target)
            elif action == "network-create":
                summary["ai_networks"].append(target)
            elif action == "image-pull":
                summary["ai_images"].append(target)
        elif cat == "config":
            if action == "create":
                summary["ai_config_created"].append(target)
            elif action == "modify":
                summary["ai_config_modified"].append(target)
            elif action == "delete":
                summary["ai_config_modified"].append(target + "（被删除）")
    # 基线中已存在、init 后未改动的配置文件
    changed_targets = set(summary["ai_config_created"]) | set(summary["ai_config_modified"])
    base_backups = {b.get("path") for b in ((data.get("init_baseline") or {}).get("backups") or []) if b.get("path")}
    summary["pre_existing_config"] = sorted(base_backups - changed_targets)
    return summary


def cmd_show(args):
    if args.record:
        path, data = load_record(args.record)
    elif args.project_dir:
        path = resolve_record_by_project(args.project_dir)
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        raise RuntimeError("请提供 --record 或 --project-dir")
    summary = _summarize(data)
    payload = {
        "ok": True,
        "record_id": data.get("record_id"),
        "path": str(path),
        "project": data.get("project"),
        "baseline": data.get("baseline"),
        "summary": summary,
        "events": data.get("events") or [],
    }
    _emit(args, payload, lambda: _print_show(payload))
    return 0


def _print_show(payload):
    s = payload["summary"]
    print("AI 操作记录: %s" % payload["record_id"])
    print("台账文件: %s" % payload["path"])
    pj = payload.get("project") or {}
    print("项目: %s（%s，%s）" % (pj.get("dir"), pj.get("type") or "未知类型", pj.get("mode") or "未知来源"))
    print("\n[环境工具]")
    print("  操作前已存在: %s" % (", ".join(s["pre_existing_tools"]) or "无"))
    print("  操作前缺失: %s" % (", ".join(s["missing_at_baseline_tools"]) or "无"))
    if s["ai_installed_components"]:
        print("  AI 安装/变更:")
        for item in s["ai_installed_components"]:
            print("    - %s %s（%s）" % (item["action"], item["target"], item["at"]))
    else:
        print("  AI 安装/变更: 无")
    print("\n[Docker 镜像源配置]")
    if s["ai_docker_config"]:
        for ev in s["ai_docker_config"]:
            d = ev.get("detail") or {}
            print("  - %s：原有=%s，写入镜像源=%s，备份=%s" % (
                ev.get("target"), "是" if ev.get("pre_existing") else "否（AI 新建）",
                ", ".join(d.get("mirrors_after") or []) or "无", d.get("backup_path") or "无"))
    else:
        print("  未修改（保持用户原有配置）")
    print("\n[项目与前端]")
    for ev in s["ai_projects"]:
        d = ev.get("detail") or {}
        print("  - 项目由 AI 创建: %s（方式 %s，框架版本 %s；目录原存在=%s）" % (
            ev.get("target"), d.get("mode"), d.get("framework_version") or "未知", ev.get("pre_existing")))
    if not s["ai_projects"]:
        print("  - 未记录 AI 创建项目（可能是已有项目）")
    for ev in s["ai_frontend_clones"]:
        print("  - 前端由 AI 拉取: %s（仓库 %s）" % (ev.get("target"), (ev.get("detail") or {}).get("repo_url")))
    print("\n[中间件]")
    print("  AI 启动/创建的容器: %s" % (", ".join(s["ai_middleware_containers"]) or "无"))
    print("  操作前已在运行的容器（保留）: %s" % (", ".join(s["pre_existing_middleware_containers"]) or "无"))
    print("  AI 创建的卷: %s" % (", ".join(s["ai_volumes"]) or "无"))
    print("  AI 创建的网络: %s" % (", ".join(s["ai_networks"]) or "无"))
    print("  AI 拉取的镜像: %s" % (", ".join(s["ai_images"]) or "无"))
    print("\n[配置文件]")
    print("  AI 新建的配置: %s" % (", ".join(s["ai_config_created"][:20]) or "无") + (" 等 %d 个" % len(s["ai_config_created"]) if len(s["ai_config_created"]) > 20 else ""))
    print("  AI 修改的配置: %s" % (", ".join(s["ai_config_modified"][:20]) or "无") + (" 等 %d 个" % len(s["ai_config_modified"]) if len(s["ai_config_modified"]) > 20 else ""))
    print("  用户原有且未改动的配置: %s" % (", ".join(s["pre_existing_config"][:20]) or "无") + (" 等 %d 个" % len(s["pre_existing_config"]) if len(s["pre_existing_config"]) > 20 else ""))
    print("\n还原/清理依据: python ai_record.py cleanup-plan --record %s" % payload["record_id"])


def build_cleanup_plan(data):
    s = _summarize(data)
    steps = []
    warnings = []
    project = data.get("project") or {}
    project_dir = project.get("dir") or ""
    os_kind = (data.get("os") or {}).get("kind") or "windows"

    def add(category, action, target, note, commands=None, safe=True, pre_existing=False):
        steps.append({
            "order": len(steps) + 1,
            "category": category,
            "action": action,
            "target": target,
            "safe": bool(safe),
            "pre_existing": bool(pre_existing),
            "note": note,
            "commands": commands or [],
        })

    # 1. 运行中的后端进程 / 前端进程提示
    if project_dir:
        add("runtime", "stop-backend", project_dir,
            "如后端仍在运行，先执行 python taybct.py run --stop（仅停止 run 记录的进程）；前端开发服务器请手动停止对应终端/后台任务。",
            ["python taybct.py run --stop"], safe=True)

    # 2. Docker 镜像源配置恢复
    for ev in s["ai_docker_config"]:
        d = ev.get("detail") or {}
        cfg = ev.get("target") or d.get("path") or ""
        backup = d.get("backup_path") or ""
        existed_before = bool(ev.get("pre_existing"))
        if existed_before and backup:
            add("docker-config", "restore-daemon-json", cfg,
                "恢复 AI 写入前的 daemon.json 备份（保留用户原有字段与其他镜像源），然后重启 Docker。",
                ["copy \"%s\" \"%s\"" % (backup, cfg) if os_kind == "windows"
                 else "cp \"%s\" \"%s\"" % (backup, cfg),
                 "重启 Docker（Docker Desktop 重启 / sudo systemctl restart docker）并执行 docker info 校验"],
                safe=True)
        elif existed_before:
            warnings.append("daemon.json 原已存在但缺少备份路径，请人工核对 %s 后再还原。" % cfg)
        else:
            add("docker-config", "remove-created-daemon-json", cfg,
                "daemon.json 由 AI 新建；确认当前内容仅包含 AI 写入的 registry-mirrors 后删除该文件并重启 Docker。",
                ["确认文件内容后删除: %s" % cfg,
                 "重启 Docker（Docker Desktop 重启 / sudo systemctl restart docker）"],
                safe=False)

    # 3. 中间件：只处理 AI 启动/创建的对象，原有对象保持不动
    if s["ai_middleware_containers"]:
        names = " ".join(s["ai_middleware_containers"])
        add("middleware", "remove-containers", ", ".join(s["ai_middleware_containers"]),
            "仅删除由 init 启动的 taybct 容器；不要执行 docker compose down 以免误删同项目下用户原有容器。",
            ["docker rm -f " + names], safe=True)
    if s["ai_volumes"]:
        add("middleware", "remove-volumes", ", ".join(s["ai_volumes"]),
            "删除 AI 创建的命名卷（会清除其中数据，确认项目不再需要后再执行）。",
            ["docker volume rm " + " ".join(s["ai_volumes"])], safe=False)
    if s["ai_networks"]:
        add("middleware", "remove-networks", ", ".join(s["ai_networks"]),
            "删除 AI 创建的 compose 网络（需先删除对应容器）。",
            ["docker network rm " + " ".join(s["ai_networks"])], safe=True)
    if s["ai_images"]:
        add("middleware", "remove-images", ", ".join(s["ai_images"]),
            "可选：删除 init 拉取的中间件镜像（不影响用户原有镜像）。",
            ["docker rmi " + " ".join(s["ai_images"])], safe=False)
    if s["pre_existing_middleware_containers"]:
        warnings.append("以下容器在 init 前已运行，属于用户原有环境，清理计划不会停止/删除: %s"
                        % ", ".join(s["pre_existing_middleware_containers"]))

    # 4. 前端目录（AI 拉取的）
    for ev in s["ai_frontend_clones"]:
        target = ev.get("target") or ""
        safe = not ev.get("pre_existing")
        add("frontend", "remove-dir", target,
            "删除 AI 拉取的前端模板仓库目录%s。" % ("" if safe else "（注意：目录在拉取前已存在，请人工核对）"),
            ["删除目录: %s（Windows: Remove-Item -Recurse -Force；macOS/Linux: rm -rf）" % target], safe=safe)

    # 5. 项目目录（AI 创建的）
    for ev in s["ai_projects"]:
        target = ev.get("target") or project_dir
        safe = not ev.get("pre_existing")
        add("project", "remove-dir", target,
            "删除 AI 创建的项目目录%s。台账文件不在项目目录内，删除项目后仍保留，可用于环境还原。" % ("" if safe else "（注意：目录创建前已存在，请人工核对）"),
            ["删除目录: %s（Windows: Remove-Item -Recurse -Force；macOS/Linux: rm -rf）" % target], safe=safe)

    # 6. 配置文件：AI 新建 / 修改的项目文件
    config_created = [ev for ev in (data.get("events") or []) if ev.get("category") == "config" and ev.get("action") == "create"]
    config_modified = [ev for ev in (data.get("events") or []) if ev.get("category") == "config" and ev.get("action") == "modify"]
    if config_created or config_modified:
        add("config", "restore-project-configs", "项目内配置",
            "项目内由 init 新建/修改的配置文件：删除项目即一并清理；若要保留项目只还原配置，按下列事件逐项回滚（新建→删除，修改→用备份/git 还原）。",
            ["详见台账 events 中 category=config 的 rollback 字段"], safe=True)
    for ev in config_created[:50]:
        rb = ev.get("rollback") or {}
        if rb.get("type") == "delete-file":
            add("config", "delete-file", ev.get("target"),
                "init 新建的配置文件，删除项目时可忽略；仅还原项目时删除该文件。",
                ["删除文件: %s" % rb.get("path")], safe=True)
    for ev in config_modified[:50]:
        rb = ev.get("rollback") or {}
        if rb.get("type") == "restore-backup":
            add("config", "restore-backup", ev.get("target"),
                "init 修改过的原有配置文件，用 AI 操作前备份还原。",
                ["copy \"%s\" \"%s\"" % (rb.get("backup_path"), rb.get("path")) if os_kind == "windows"
                 else "cp \"%s\" \"%s\"" % (rb.get("backup_path"), rb.get("path"))], safe=True)
        elif rb.get("type") == "git-restore":
            add("config", "git-restore", ev.get("target"),
                "init 修改过的 git 跟踪文件，在项目根执行 git checkout 还原。",
                ["git checkout -- \"%s\"" % ev.get("target")], safe=True)
        else:
            warnings.append("配置文件 %s 在 init 前已存在但没有备份/git 跟踪，请人工核对后恢复。" % ev.get("target"))
    if s["pre_existing_config"]:
        warnings.append("以下原有配置文件在 init 后未改动，清理时无需处理: %s" % ", ".join(s["pre_existing_config"][:20]))

    # 7. AI 安装的系统环境
    for item in s["ai_installed_components"]:
        target = item["target"]
        action = item["action"]
        if action == "install":
            cmd = uninstall_hint(target, os_kind)
            add("env", "uninstall-hint", target,
                "该组件由 AI 安装；确认没有其他项目依赖后，可参考命令卸载（脚本不会自动执行）。",
                [cmd], safe=False)
        elif action == "node-install":
            add("env", "nvm-uninstall-hint", target,
                "该 Node 版本由 AI 通过 nvm 安装；如无其他项目使用，可执行 nvm uninstall。",
                ["nvm uninstall %s" % target.replace("node@", "").replace("lts", "lts")], safe=False)
        elif action == "pm-activate":
            add("env", "pm-deactivate-hint", target,
                "包管理器由 AI 通过 corepack 激活；如需撤销可执行 corepack disable（可能影响其他项目，请先确认）。",
                ["corepack disable"], safe=False)

    pre_existing = {
        "tools": s["pre_existing_tools"],
        "middleware_containers": s["pre_existing_middleware_containers"],
        "config_files": s["pre_existing_config"],
    }
    return {
        "ok": True,
        "record_id": data.get("record_id"),
        "project_dir": project_dir,
        "summary": s,
        "steps": steps,
        "pre_existing_protected": pre_existing,
        "warnings": warnings,
        "note": "本计划只列出建议命令，脚本不会自动执行任何删除/还原操作；执行前请逐项确认，尤其 safe=false 的步骤。",
    }


def cmd_cleanup_plan(args):
    if args.record:
        path, data = load_record(args.record)
    elif args.project_dir:
        path = resolve_record_by_project(args.project_dir)
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        raise RuntimeError("请提供 --record 或 --project-dir")
    plan = build_cleanup_plan(data)
    plan["path"] = str(path)
    _emit(args, plan, lambda: _print_cleanup_plan(plan))
    return 0


def _print_cleanup_plan(plan):
    print("清理/还原计划（仅建议，不会自动执行）")
    print("记录: %s  台账: %s" % (plan["record_id"], plan["path"]))
    print("项目: %s" % plan["project_dir"])
    print("\n受保护的用户原有内容（不会处理）:")
    pre = plan["pre_existing_protected"]
    print("  原有工具: %s" % (", ".join(pre["tools"]) or "无"))
    print("  原有中间件容器: %s" % (", ".join(pre["middleware_containers"]) or "无"))
    print("  原有配置文件: %s" % (", ".join(pre["config_files"]) or "无"))
    print("\n步骤:")
    for step in plan["steps"]:
        tag = "安全" if step["safe"] else "需确认"
        print("  %d. [%s][%s/%s] %s" % (step["order"], tag, step["category"], step["action"], step["target"]))
        print("     %s" % step["note"])
        for cmd in step["commands"]:
            print("     $ %s" % cmd)
    for warning in plan["warnings"]:
        print("[WARN] %s" % warning)
    print("\n%s" % plan["note"])


def cmd_list(args):
    root = record_root()
    items = []
    if root.is_dir():
        for f in sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            items.append({
                "record_id": data.get("record_id") or f.stem,
                "path": str(f),
                "created_at": data.get("created_at"),
                "project": data.get("project"),
                "events": len(data.get("events") or []),
            })
    payload = {"ok": True, "record_dir": str(root), "records": items}
    _emit(args, payload, lambda: print("\n".join(
        "%s  %s  %s  events=%d" % (x["record_id"], (x["project"] or {}).get("dir", ""),
                                   x["created_at"], x["events"]) for x in items) or "暂无记录"))
    return 0


def _emit(args, payload, human):
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        human()


def main(argv=None):
    parser = argparse.ArgumentParser(description="spring-taybct-init AI 操作留痕与清理/还原依据")
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="在任何 AI 操作前记录环境基线")
    p_base.add_argument("--project-dir", required=True)
    p_base.add_argument("--frontend-dir", default="")
    p_base.add_argument("--project", default="cloud", help="cloud / single")
    p_base.add_argument("--mode", default="git", choices=("git", "archetype"))
    p_base.add_argument("--record-id", default="")
    p_base.add_argument("--json", action="store_true")
    p_base.set_defaults(func=cmd_baseline)

    p_att = sub.add_parser("attach", help="在项目 .taybct/ai-record.json 写入记录指针")
    p_att.add_argument("--record", required=True)
    p_att.add_argument("--project-dir", required=True)
    p_att.add_argument("--json", action="store_true")
    p_att.set_defaults(func=cmd_attach)

    p_add = sub.add_parser("add", help="手动追加一条 AI 操作事件")
    p_add.add_argument("--record", required=True)
    p_add.add_argument("--category", required=True)
    p_add.add_argument("--action", required=True)
    p_add.add_argument("--target", default="")
    p_add.add_argument("--pre-existing", action="store_true", help="目标在 AI 操作前已存在")
    p_add.add_argument("--not-by-ai", action="store_true", help="非 AI 操作（仅登记基线信息）")
    p_add.add_argument("--status", default="ok")
    p_add.add_argument("--detail", default="")
    p_add.add_argument("--rollback", default="")
    p_add.add_argument("--json", action="store_true")
    p_add.set_defaults(func=cmd_add)

    p_scan = sub.add_parser("scan-init", help="记录 init 前后的文件/中间件变化")
    p_scan.add_argument("--record", required=True)
    p_scan.add_argument("--project-dir", required=True)
    p_scan.add_argument("--phase", required=True, choices=("before", "after"))
    p_scan.add_argument("--scaffold", default="", help="cloud / single（after 时用于过滤容器前缀）")
    p_scan.add_argument("--json", action="store_true")
    p_scan.set_defaults(func=cmd_scan_init)

    p_show = sub.add_parser("show", help="查看记录摘要（AI 创建 vs 用户原有）")
    p_show.add_argument("--record", default="")
    p_show.add_argument("--project-dir", default="")
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(func=cmd_show)

    p_plan = sub.add_parser("cleanup-plan", help="生成删除项目/还原环境的建议步骤（不执行）")
    p_plan.add_argument("--record", default="")
    p_plan.add_argument("--project-dir", default="")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=cmd_cleanup_plan)

    p_list = sub.add_parser("list", help="列出本机所有 AI 操作记录")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
