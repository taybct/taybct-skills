#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查询可选升级版本、判断同线/跨线、拉取目标版本 changelog 并合并区间迁移项。

解决 taybct.py upgrade 的痛点：本地 spec/changelog.json 缺目标版本条目时只有警告、丢迁移清单。

用法:
  # 只列可选版本
  python release_meta.py --project cloud --json
  # 分析 from -> to 区间迁移项，并生成合并后的 changelog 供后续写入项目
  python release_meta.py --project single --from 3.5.5 --to 3.5.7 --save-changelog /tmp/changelog.json --json
"""
import argparse
import json
import re
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from upg_common import (
    STABLE_RE, emit, git_cmd, http_get_text, load_project_cfg, parse_semver,
    run_capture, same_line, setup_stdio, version_key,
)


def fetch_git_tags(url, timeout=60):
    git = run_capture(["git", "--version"])[0]
    if git != 0:
        return [], "未找到 git 命令"
    rc, out = run_capture(["git", "ls-remote", "--tags", url], timeout=timeout)
    if rc != 0:
        return [], "获取远端 tag 失败：" + " ".join(out.strip().splitlines()[-3:])
    tags = set()
    for ln in out.splitlines():
        parts = ln.split("\t")
        if len(parts) < 2 or not parts[1].startswith("refs/tags/"):
            continue
        name = parts[1][len("refs/tags/"):]
        if name.endswith("^{}"):
            name = name[:-3]
        if STABLE_RE.match(name):
            tags.add(name)
    return sorted(tags, key=version_key, reverse=True), ""


def fetch_archetype_versions(cfg, timeout=25):
    arch = cfg.get("archetype", {})
    url = arch.get("metadataUrl")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "spring-taybct-upgrader/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_text = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
        release = (root.findtext(".//versioning/release") or "").strip()
        latest = (root.findtext(".//versioning/latest") or "").strip()
        versions = [
            x.text.strip() for x in root.findall(".//versioning/versions/version")
            if x.text and STABLE_RE.match(x.text.strip())
        ]
        ordered = sorted(set(versions), key=version_key, reverse=True)
        best = release if STABLE_RE.match(release or "") else (latest if STABLE_RE.match(latest or "") else (ordered[0] if ordered else ""))
        return ordered, best, ""
    except Exception as exc:
        fb = arch.get("fallbackVersion", "")
        return ([fb] if fb else []), fb, "获取 Maven Central archetype 版本失败（%s），使用回退版本" % exc


def fetch_target_changelog(cfg, project_root, target, local_repo=None):
    """按优先级读取目标版本的原始 spec/changelog.json：本地 tag → 本地仓库 tag → Gitee tag raw。"""
    errors = []
    roots_to_try = []
    if project_root:
        roots_to_try.append(Path(project_root))
    if local_repo:
        roots_to_try.append(Path(local_repo))
    for r in roots_to_try:
        if (r / ".git").exists():
            rc, out = run_capture(["git", "-C", str(r), "show", "%s:spec/changelog.json" % target], timeout=30)
            if rc == 0 and out.strip():
                try:
                    return json.loads(out), "git show %s:spec/changelog.json (%s)" % (target, r)
                except Exception as exc:
                    errors.append("本地 %s 解析失败: %s" % (r, exc))
    raw_base = (cfg.get("git") or {}).get("rawBase")
    if raw_base:
        url = "%s/%s/spec/changelog.json" % (raw_base.rstrip("/"), urllib.parse.quote(target, safe=""))
        try:
            text = http_get_text(url, timeout=25)
            return json.loads(text), url
        except Exception as exc:
            errors.append("远端 raw 获取失败: %s" % exc)
    return None, "；".join(errors) or "无可用 changelog 来源"


def merge_changelogs(local_cl, target_cl, target_ver):
    """以目标版本 changelog 为主（权威覆盖区间内同名版本），并保留本地额外历史条目。"""
    local_entries = (local_cl or {}).get("entries") or []
    target_entries = (target_cl or {}).get("entries") or []
    by_ver = {}
    order = []
    for e in local_entries:
        if isinstance(e, dict) and e.get("version"):
            v = e["version"]
            if v not in by_ver:
                order.append(v)
            by_ver[v] = e
    for e in target_entries:
        if isinstance(e, dict) and e.get("version"):
            v = e["version"]
            if v not in by_ver:
                order.append(v)
            by_ver[v] = e
    ordered = sorted(by_ver.values(), key=lambda e: version_key(e.get("version")), reverse=True)
    base = dict(target_cl or local_cl or {})
    base["current"] = target_ver
    base["entries"] = ordered
    return base


def collect_range(changelog, from_ver, to_ver):
    fc, tc = parse_semver(from_ver), parse_semver(to_ver)
    entries = []
    for e in (changelog.get("entries") or []):
        vt = parse_semver(e.get("version"))
        if vt and fc and tc and fc < vt <= tc:
            entries.append(e)
    entries.sort(key=lambda e: version_key(e.get("version")))
    migrations, manual, handover, breaking = [], [], [], []
    for e in entries:
        v = e.get("version", "")
        if e.get("breaking"):
            breaking.append(v)
        for m in e.get("migrations") or []:
            if isinstance(m, dict):
                migrations.append({"version": v, "type": m.get("type", ""), "summary": m.get("summary", ""), "reference": m.get("reference", "")})
            else:
                migrations.append({"version": v, "type": "note", "summary": str(m), "reference": ""})
        for t in e.get("manualConfirm") or []:
            manual.append({"version": v, "text": str(t)})
        for t in e.get("handover") or []:
            handover.append({"version": v, "text": str(t)})
    target_entry = next((e for e in (changelog.get("entries") or []) if e.get("version") == to_ver), None)
    return {
        "versionsInRange": [e.get("version") for e in entries],
        "breakingVersions": breaking,
        "migrations": migrations,
        "manualConfirm": manual,
        "handoverNotes": handover,
        "targetBaseline": (target_entry or {}).get("baseline") or {},
        "targetArtifacts": (target_entry or {}).get("artifacts") or {},
    }


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="查询可选版本与区间升级元数据")
    ap.add_argument("--project", required=True, choices=("cloud", "single"))
    ap.add_argument("--dir", help="用户项目目录（读取本地 changelog / 本地 tag，可选）")
    ap.add_argument("--from", dest="from_ver", help="起始版本（不填则从 --dir 的 pom/spec 读取）")
    ap.add_argument("--to", help="目标版本（x.y.z 或 latest）")
    ap.add_argument("--local-repo", help="额外用于 git show 目标 tag changelog 的本地框架仓库")
    ap.add_argument("--save-changelog", help="把合并后的 spec/changelog.json 写入指定路径（供升级覆盖前审阅）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        cfg = load_project_cfg(args.project)
        warnings = []
        tags, tag_err = fetch_git_tags(cfg["git"]["url"])
        if tag_err:
            warnings.append(tag_err)
        arch_versions, arch_latest, arch_err = fetch_archetype_versions(cfg)
        if arch_err:
            warnings.append(arch_err)

        latest_git = tags[0] if tags else ""
        latest_overall = max([v for v in [latest_git, arch_latest] if parse_semver(v)], key=version_key, default="")

        local_cl = None
        project_root = Path(args.dir).resolve() if args.dir else None
        if project_root and (project_root / "spec" / "changelog.json").is_file():
            local_cl = json.loads((project_root / "spec" / "changelog.json").read_text(encoding="utf-8"))

        from_ver = (args.from_ver or "").strip()
        if not from_ver and project_root:
            try:
                from upg_common import parse_pom_info, read_spec
                pom = parse_pom_info(project_root / "pom.xml")
                from_ver = pom["springTaybctToolsVersion"] or (read_spec(project_root).get("framework") or {}).get("version") or ""
            except Exception:
                pass

        result = {
            "ok": True,
            "project": args.project,
            "available": {
                "gitLatest": latest_git,
                "gitTags": tags[:30],
                "archetypeLatest": arch_latest,
                "archetypeVersions": arch_versions[:30],
                "latestOverall": latest_overall,
            },
            "from": from_ver,
            "to": "",
            "sameLine": None,
            "crossLineWarning": "",
            "targetChangelogSource": "",
            "changelogComplete": None,
            "mergedChangelogSavedTo": "",
            "warnings": warnings,
        }

        if args.to:
            to_ver = latest_overall if args.to == "latest" else args.to.strip()
            if not parse_semver(to_ver):
                raise RuntimeError("目标版本格式不正确: %r（应为 x.y.z 或 latest）" % args.to)
            result["to"] = to_ver
            result["tagExistsInGit"] = to_ver in tags if tags else None
            result["versionExistsInArchetype"] = to_ver in arch_versions if arch_versions else None

            if from_ver:
                result["sameLine"] = same_line(from_ver, to_ver)
                if not result["sameLine"]:
                    result["crossLineWarning"] = (
                        "跨版本线升级（%s → %s）：taybct.py upgrade 不支持跨线自动处理；"
                        "仅允许半自动流程（三方模板合并或手工迁移），遇到 breaking=true 必须暂停交用户确认。"
                        % (from_ver, to_ver)
                    )
                fc, tc = parse_semver(from_ver), parse_semver(to_ver)
                result["isDowngrade"] = bool(tc < fc)

            target_cl, src = fetch_target_changelog(cfg, project_root, to_ver, args.local_repo)
            result["targetChangelogSource"] = src
            merged = merge_changelogs(local_cl, target_cl, to_ver)
            result["changelogComplete"] = bool(target_cl)
            if not target_cl:
                warnings.append("未能获取目标版本官方 spec/changelog.json，合并结果仅基于本地 changelog，目标区间迁移项可能不完整：请补充 --local-repo 或检查网络后重试。")

            if from_ver and result["sameLine"] is not None:
                result.update(collect_range(merged, from_ver, to_ver))
            else:
                result.update({"versionsInRange": [], "breakingVersions": [], "migrations": [], "manualConfirm": [], "handoverNotes": [], "targetBaseline": {}, "targetArtifacts": {}})

            if args.save_changelog:
                out_path = Path(args.save_changelog).expanduser().resolve()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                result["mergedChangelogSavedTo"] = str(out_path)

        emit(result, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
