#!/usr/bin/env python3
"""列出 spring-taybct 项目可选的框架版本：git 标签（tag）与 Maven archetype 版本。

默认输出版本清单，供阶段 0 让用户选择框架版本（默认最新，可选历史版本，如 3.5.5）：
  - git 模式：选中的版本对应 git tag，克隆时检出该 tag；
  - archetype 模式：选中的版本对应 Maven Central 上的 archetype 版本。

用法:
  python list_versions.py --project cloud
  python list_versions.py --project cloud --json
  python list_versions.py --project single --source git
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REGISTRY_PATH = SKILL_DIR / "references" / "projects.json"
STABLE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def run_capture(cmd, timeout=60):
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return proc.returncode, (proc.stdout or "")
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, "未找到命令: %s" % cmd[0]
    except Exception as exc:
        return -1, str(exc)


def load_project(project_id):
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    for item in data.get("projects", []):
        if isinstance(item, dict) and item.get("id") == project_id:
            return item
    ids = [x.get("id") for x in data.get("projects", []) if isinstance(x, dict)]
    raise RuntimeError("未知项目类型: %s（可用: %s）" % (project_id, ", ".join(ids)))


def git_tags(project):
    url = (project.get("git") or {}).get("url")
    if not url:
        return None, "注册表中缺少 git.url", []
    git = shutil.which("git")
    if not git:
        return None, "未找到 git 命令", []
    rc, out = run_capture([git, "ls-remote", "--tags", url], timeout=60)
    if rc != 0:
        return None, "获取 git 标签失败：%s" % " ".join((out or "").strip().splitlines()[-3:]), []
    tags = set()
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        ref = parts[1].strip()
        if not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        if name.endswith("^{}"):
            name = name[:-3]
        if STABLE_VERSION_RE.match(name):
            tags.add(name)
    ordered = sorted(tags, key=version_key, reverse=True)
    if not ordered:
        return url, "仓库中暂无稳定版本 tag（x.y.z）", ordered
    return url, None, ordered


def archetype_versions(project):
    arch = project.get("archetype") or {}
    metadata_url = arch.get("metadataUrl")
    fallback = arch.get("fallbackVersion")
    if not metadata_url:
        return None, "注册表中缺少 archetype.metadataUrl", ([fallback] if fallback else [])
    try:
        req = urllib.request.Request(metadata_url, headers={"User-Agent": "spring-taybct-init/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            xml_text = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
        versions = [
            x.text.strip() for x in root.findall(".//versioning/versions/version")
            if x.text and STABLE_VERSION_RE.match(x.text.strip())
        ]
        ordered = sorted(set(versions), key=version_key, reverse=True)
        if ordered:
            return arch.get("artifactId"), None, ordered
        if fallback:
            return arch.get("artifactId"), "Maven Central 无稳定版本记录，回退注册表版本", [fallback]
        return arch.get("artifactId"), "Maven Central 无稳定版本记录", []
    except Exception as exc:
        if fallback:
            return arch.get("artifactId"), "获取 Maven Central 版本失败（%s），回退注册表版本" % exc, [fallback]
        return arch.get("artifactId"), "获取 Maven Central 版本失败（%s）" % exc, []


def collect(project, source=None):
    result = {
        "ok": True,
        "project": project.get("id"),
        "project_name": project.get("name", project.get("id")),
        "default": "latest",
        "sources": {},
        "warnings": [],
    }
    if source in (None, "git"):
        url, error, tags = git_tags(project)
        entry = {"available": bool(tags), "latest": tags[0] if tags else None, "tags": tags[:30], "total": len(tags)}
        if url:
            entry["url"] = url
        if error:
            entry["error"] = error
            result["warnings"].append("git 标签：%s" % error)
        result["sources"]["git"] = entry
    if source in (None, "archetype"):
        artifact, error, versions = archetype_versions(project)
        entry = {"available": bool(versions), "latest": versions[0] if versions else None,
                 "versions": versions[:30], "total": len(versions)}
        if artifact:
            entry["artifactId"] = artifact
        if error:
            entry["error"] = error
            result["warnings"].append("archetype 版本：%s" % error)
        result["sources"]["archetype"] = entry
    if not any(v.get("available") for v in result["sources"].values()):
        result["ok"] = False
    return result


def print_human(result):
    print("项目: %s（%s）" % (result["project_name"], result["project"]))
    labels = {"git": "git 克隆（按 tag）", "archetype": "Maven archetype"}
    for name, entry in result["sources"].items():
        print("\n[%s]" % labels.get(name, name))
        if entry.get("available"):
            items = entry.get("tags") or entry.get("versions") or []
            print("  最新版本（默认）: %s" % entry["latest"])
            history = items[1:11]
            if history:
                more = " 等" if entry.get("total", len(items)) > len(history) + 1 else ""
                print("  可选历史版本: %s%s（共 %d 个稳定版本）" % (", ".join(history), more, entry.get("total", len(items))))
            else:
                print("  可选历史版本: 无（仅 1 个稳定版本）")
        else:
            print("  不可用: %s" % entry.get("error", "未获取到版本"))
    for warning in result.get("warnings", []):
        print("\n[WARN] %s" % warning)
    if result["ok"]:
        print("\n选择方式: 默认使用最新；若用户指定历史版本（如 3.5.5），创建时传 --framework-version <版本>。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="列出 spring-taybct 项目可选框架版本（git tag / archetype 版本）")
    parser.add_argument("--project", required=True, help="项目类型 id（见 references/projects.json，如 cloud / single）")
    parser.add_argument("--source", choices=("git", "archetype"), help="只查某个来源")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    try:
        project = load_project(args.project)
        result = collect(project, args.source)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % exc)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_human(result)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
