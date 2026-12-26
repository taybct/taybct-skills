#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spring-taybct-upgrader 共享工具函数（仅标准库）。"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REGISTRY_PATH = SKILL_DIR / "references" / "projects.json"
STABLE_RE = re.compile(r"^\d+\.\d+\.\d+$")

# 任意层级跳过的构建/版本控制/运行状态目录
ANY_DEPTH_SKIP_DIRS = {".git", "target", "build", ".gradle", ".taybct", "__pycache__", "node_modules"}
# 仅根层级跳过的非分发目录（与 archetype.properties 的 excludePatterns 对齐，避免误伤同名包目录）
ROOT_ONLY_SKIP_DIRS = {".idea", ".vscode", "logs", "out", "temp", "files", "assets"}
SKIP_DIR_NAMES = ANY_DEPTH_SKIP_DIRS | ROOT_ONLY_SKIP_DIRS  # 兼容引用
SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}
SKIP_FILE_SUFFIXES = (".pyc", ".iml", ".class", ".log")

FRAMEWORK_URL_HINTS = ("spring-taybct-cloud", "spring-taybct-single", "taybct/spring-taybct")


def setup_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def load_registry():
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def load_project_cfg(project_id):
    for item in load_registry().get("projects", []):
        if item.get("id") == project_id:
            return item
    raise RuntimeError("未知项目类型: %r（可选: cloud / single）" % project_id)


def protected_cfg():
    return load_registry().get("protected", {})


def run_capture(cmd, cwd=None, timeout=120, input_bytes=None):
    try:
        p = subprocess.run(
            [str(c) for c in cmd],
            cwd=str(cwd) if cwd else None,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        out = (p.stdout or b"").decode("utf-8", errors="replace")
        err = (p.stderr or b"").decode("utf-8", errors="replace")
        combined = out + (("\n" + err) if err and err.strip() not in out else "")
        return p.returncode, combined
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）: %s" % (timeout, " ".join(str(c) for c in cmd[:4]))
    except FileNotFoundError:
        return -1, "未找到命令: %s（请确认已安装并加入 PATH）" % cmd[0]
    except Exception as exc:
        return -1, str(exc)


def git_cmd(cwd, *args, timeout=60):
    return run_capture(["git", "-C", str(cwd)] + [str(a) for a in args], timeout=timeout)


def parse_semver(v):
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(v or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def version_key(v):
    t = parse_semver(v)
    return t if t else (0, 0, 0)


def same_line(a, b):
    ta, tb = parse_semver(a), parse_semver(b)
    return bool(ta and tb and ta[:2] == tb[:2])


def http_get_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "spring-taybct-upgrader/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _strip_xml_ns(elem):
    if isinstance(elem.tag, str) and "}" in elem.tag:
        elem.tag = elem.tag.split("}", 1)[1]
    for child in list(elem):
        _strip_xml_ns(child)


def parse_pom_info(pom_path):
    pom_path = Path(pom_path)
    text = pom_path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        root = ET.fromstring(text)
        _strip_xml_ns(root)
    except ET.ParseError as exc:
        raise RuntimeError("pom.xml 解析失败（%s）: %s" % (pom_path, exc))

    parent = root.find("parent")
    parent_gid = parent.findtext("groupId", "").strip() if parent is not None else ""
    parent_ver = parent.findtext("version", "").strip() if parent is not None else ""

    group_id = (root.findtext("groupId") or "").strip() or parent_gid
    artifact_id = (root.findtext("artifactId") or "").strip()
    version = (root.findtext("version") or "").strip() or parent_ver

    tools_ver = ""
    props = root.find("properties")
    if props is not None:
        for child in list(props):
            if child.tag == "spring-taybct-tools.version" and child.text:
                tools_ver = child.text.strip()
                break
    return {
        "groupId": group_id,
        "artifactId": artifact_id,
        "version": version,
        "springTaybctToolsVersion": tools_ver,
    }


def read_gradle_tools_version(root):
    gp = Path(root) / "gradle.properties"
    if not gp.is_file():
        return ""
    for line in gp.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*taybct-project\.spring-taybct-tools\.version\s*=\s*(\S+)", line)
        if m:
            return m.group(1)
    return ""


def read_spec(root):
    p = Path(root) / "spec" / "framework-spec.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def read_taybct_const(root, name, default=""):
    p = Path(root) / "taybct.py"
    if not p.is_file():
        return default
    m = re.search(r'(?m)^\s*%s\s*=\s*["\']([^"\']+)["\']' % re.escape(name), p.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else default


def should_skip_dir(rel_dir_posix):
    rel_dir_posix = rel_dir_posix.replace("\\", "/").strip("/")
    if not rel_dir_posix or rel_dir_posix == ".":
        return False
    parts = rel_dir_posix.split("/")
    for d in parts:
        if d in ANY_DEPTH_SKIP_DIRS:
            return True
    return parts[0] in ROOT_ONLY_SKIP_DIRS


def should_skip(rel_posix):
    rel_posix = rel_posix.replace("\\", "/").strip("/")
    parts = rel_posix.split("/")
    parent = "/".join(parts[:-1])
    if should_skip_dir(parent):
        return True
    fn = parts[-1]
    if fn in SKIP_FILE_NAMES or fn.endswith(SKIP_FILE_SUFFIXES):
        return True
    return False


def is_key_file(rel_posix):
    name = rel_posix.replace("\\", "/").rsplit("/", 1)[-1]
    return name in set(protected_cfg().get("keyFileNames", []))


def is_db_file(rel_posix):
    low = rel_posix.lower()
    return any(low.endswith(ext) for ext in protected_cfg().get("dbExtensions", [".db"]))


def is_binary_bytes(data):
    if data is None:
        return False
    if b"\x00" in data[:8192]:
        return True
    try:
        data.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


def walk_rel_files(root):
    root = Path(root)
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = [
            d for d in dirnames
            if not should_skip_dir(d if rel_dir in (".", "") else rel_dir + "/" + d)
        ]
        for fn in filenames:
            rel = fn if rel_dir in (".", "") else rel_dir + "/" + fn
            if not should_skip(rel):
                result[rel] = Path(dirpath) / fn
    return result


def find_nacos_zip(root):
    root = Path(root)
    default = root / "_ini" / "nacos" / "nacos-config.zip"
    if default.is_file():
        return default
    ini = root / "_ini"
    if ini.is_dir():
        for p in ini.rglob("nacos-config.zip"):
            if p.is_file():
                return p
    return None


def emit(obj, as_json=True):
    setup_stdio()
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2))


def tail(text, n=25):
    return "\n".join((text or "").strip().splitlines()[-n:])
