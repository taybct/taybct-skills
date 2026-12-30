#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查询前端底座仓库的 Gitee Release、git tag 与分支最新状态，辅助 AI 判断升级目标与基线。

设计要点（已按真实仓库特征核对）：
- vue-pure-admin：taybct-* tag / Gitee Release 才是适配 taybct 的正式版本；v* tag 是上游官方 pure-admin 版本（不默认推荐）。
  分支名不代表新旧（实测 spring-taybct 分支可能远旧于 main，而 dev 可能比 main 多未发布修复），一律用 commit 日期 + 祖先关系计算。
- gx-web-monorepo-template：官方 architecture.md 以 tag 为正式升级单位，但上游某阶段可能尚未推送 tag；
  无 tag 时如实报告并回退到默认分支最新 commit 或指定 commit 供用户确认。
- token 通过 --token 或环境变量 TAYBCT_FRONTEND_TOKEN 提供（私有库 gx 在匿名 API 404 或 git 鉴权失败时需要），全程脱敏。

用法:
  python frontend_release.py --type vue-pure-admin [--dir D:/frontend] [--json]
  TAYBCT_FRONTEND_TOKEN=<token> python frontend_release.py --type gx-web-monorepo-template --dir D:/frontend --json
"""
import argparse
import json
import os
import re
import urllib.request

from fe_common import (
    ahead_behind, commit_info, diff_range_summary, ensure_cache, find_best_base_commits,
    list_remote_branches, list_tags, load_frontend_cfg, read_pkg_at_ref, resolve_cache_ref,
)
from upg_common import emit, git_cmd, setup_stdio


def fetch_gitee_releases(owner, repo, token=None):
    url = "https://gitee.com/api/v5/repos/%s/%s/releases?per_page=50&direction=desc" % (owner, repo)
    if token:
        url += "&access_token=" + token
    req = urllib.request.Request(url, headers={"User-Agent": "spring-taybct-upgrader/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        code = getattr(exc, "code", None)
        note = "Gitee Releases API 不可访问（%s）" % ("HTTP %s" % code if code else str(exc))
        if code in (401, 403, 404):
            note += "：可能是私有仓库匿名不可读或暂无 Release，已回退到 git tag / 分支分析"
        return [], note
    result = []
    if isinstance(data, list):
        for r in data:
            if r.get("draft"):
                continue
            result.append({
                "tag": r.get("tag_name", ""),
                "name": r.get("name", ""),
                "targetCommitish": r.get("target_commitish", ""),
                "createdAt": r.get("created_at", ""),
                "prerelease": bool(r.get("prerelease")),
                "body": (r.get("body") or "")[:1500],
            })
    return result, "" if result else "Gitee Releases API 返回空列表（该仓库未发布 Release）"


def parse_kv_file(path):
    d = {}
    p = path / ".template-origin"
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                d[k.strip()] = v.strip()
    return d


def semver_tuple(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)


def branch_row(cache, name, sha, ref_base_sha):
    info = commit_info(cache, sha)
    ahead, behind = ahead_behind(cache, ref_base_sha, sha) if ref_base_sha else (None, None)
    ahead_main, behind_main = (None, None)
    main_rc, main_out = git_cmd(cache, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
    if main_rc == 0 and main_out.strip():
        ahead_main, behind_main = ahead_behind(cache, main_out.strip(), sha)
    notes = []
    if behind is not None and ahead is not None:
        if ahead == 0 and behind == 0:
            notes.append("与推荐目标提交一致")
        elif ahead == 0 and behind > 0:
            notes.append("完全落后推荐目标 %d 个提交" % behind)
        elif ahead > 0 and behind == 0:
            notes.append("领先推荐目标 %d 个提交（含未发布改动）" % ahead)
        else:
            notes.append("与推荐目标分叉：领先 %d / 落后 %d 个提交" % (ahead, behind))
    if behind_main is not None and ahead_main is not None and name != "main":
        if ahead_main == 0 and behind_main > 0:
            notes.append("相对 main 落后 %d 个提交" % behind_main)
        elif ahead_main > 0 and behind_main == 0:
            notes.append("相对 main 领先 %d 个未合并提交" % ahead_main)
    info.update({"branch": name, "aheadOfTarget": ahead, "behindTarget": behind, "note": "；".join(notes)})
    return info


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="前端底座 Release 与分支状态分析（只读）")
    ap.add_argument("--type", required=True, choices=["gx-web-monorepo-template", "vue-pure-admin"])
    ap.add_argument("--dir", help="本地前端目录（提供后计算基线候选与基线到目标的差异）")
    ap.add_argument("--token", default=os.environ.get("TAYBCT_FRONTEND_TOKEN", ""), help="Gitee 访问 token（默认读 TAYBCT_FRONTEND_TOKEN）")
    ap.add_argument("--username", help="token 对应的 Gitee 用户名（可选）")
    ap.add_argument("--no-fetch", action="store_true", help="仅使用本地已有缓存（不重新 fetch 上游）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    cfg = load_frontend_cfg(args.type)
    token = args.token or ""

    try:
        cache, meta = ensure_cache(cfg["gitUrl"], token=token or None, username=args.username, fetch=not args.no_fetch)
        if not meta.get("fetched"):
            out = {"ok": False, "needToken": meta.get("needToken", False), "error": meta.get("error"), "baseType": args.type, "repoUrl": cfg["repoUrl"]}
            if meta.get("needToken"):
                out["hint"] = "上游仓库鉴权失败：请提供有读取权限的 Gitee token（--token 或环境变量 TAYBCT_FRONTEND_TOKEN，只读权限即可），或先在本机 git 凭据中登录。"
            emit(out, as_json=True)
            return 1

        default_branch = meta.get("defaultBranch") or cfg.get("defaultBranch") or "main"
        tags_raw = list_tags(cache)
        branches_raw = list_remote_branches(cache)
        branch_sha_by_name = {b["name"]: b["sha"] for b in branches_raw}

        rel_re = cfg.get("releaseTagRegex")
        up_re = cfg.get("upstreamTagRegex")
        release_tags, upstream_tags = [], []
        for t in tags_raw:
            sha, _, _ = resolve_cache_ref(cache, t["name"])
            if not sha:
                continue
            info = commit_info(cache, sha)
            info["tag"] = t["name"]
            info["prerelease"] = bool(re.search(r"-(alpha|beta|rc|pre)\b", t["name"], re.I))
            if rel_re and not re.search(rel_re, t["name"]):
                if up_re and re.search(up_re, t["name"]):
                    upstream_tags.append(info)
                else:
                    upstream_tags.append(info) if args.type == "vue-pure-admin" else release_tags.append(info)
            else:
                release_tags.append(info)

        # 排序：releaseTags 按版本号再按提交日期降序；upstreamTags 同样
        release_tags.sort(key=lambda x: (semver_tuple(x["tag"]), x["date"]), reverse=True)
        upstream_tags.sort(key=lambda x: (semver_tuple(x["tag"]), x["date"]), reverse=True)

        releases, rel_note = fetch_gitee_releases(cfg["owner"], cfg["repo"], token or None)

        # 选推荐目标
        chosen = None
        recommended_mode = "tag"
        recommendation_reason = ""
        warning = ""
        # 优先稳定版 release tag（且本地 tag 能解析）
        stable_rel_tags = [t for t in release_tags if not t["prerelease"]]
        pool = stable_rel_tags or release_tags
        tag_by_name = {t["tag"]: t for t in release_tags}
        release_by_tag = {r["tag"]: r for r in releases}

        if pool:
            picked = None
            for r in releases:
                if r["tag"] in tag_by_name and not r["prerelease"] and tag_by_name[r["tag"]] in pool:
                    picked = tag_by_name[r["tag"]]
                    break
            if picked is None:
                picked = pool[0]
            chosen_sha = picked["sha"]
            chosen = dict(picked)
            chosen["kind"] = "tag"
            rel_info = release_by_tag.get(picked["tag"])
            reason_parts = ["taybct 适配 tag %s" % picked["tag"]]
            if args.type == "vue-pure-admin":
                reason_parts.append("对应上游 pure-admin %s" % (picked.get("packageVersion") or "未知"))
            if rel_info and rel_info.get("body"):
                first_line = next((ln.strip() for ln in rel_info["body"].splitlines() if ln.strip().startswith("#") or ln.strip()), "")
                reason_parts.append("关联 Gitee Release（%s）" % first_line[:60])
            else:
                reason_parts.append("无匹配 Gitee Release，按 tag 版本与提交时间选出")
            recommendation_reason = "，".join(reason_parts)
        else:
            # 上游无 tag（gx 当前情况）：回退默认分支 HEAD
            db_sha = branch_sha_by_name.get(default_branch)
            if not db_sha:
                emit({"ok": False, "error": "上游既无 tag 也未找到默认分支 %s" % default_branch}, as_json=True)
                return 1
            chosen_sha = db_sha
            chosen = commit_info(cache, chosen_sha)
            chosen.update({"kind": "branch-head", "tag": default_branch, "refName": default_branch, "prerelease": False})
            recommended_mode = "branch-head"
            recommendation_reason = "上游仓库当前没有任何 git tag；默认分支 %s 最新提交 %s（%s）" % (default_branch, chosen["shortSha"], chosen["date"])
            warning = ("上游暂未发布 git tag。按 gx 官方 docs/architecture.md 正式升级以 tag 为单位；当前无 tag 时只能回退到分支最新提交（或指定 commit）升级，"
                       "需向用户明确展示本次采用的 commit 并征得确认，且注意基线到目标之间的破坏性提交（BREAKING CHANGE）。")

        # 关键分支状态分析（相对推荐目标 & main）
        key_names = list(dict.fromkeys(list(cfg.get("keyBranches") or []) + [default_branch, "main"]))
        branch_status = []
        for bn in key_names:
            sha = branch_sha_by_name.get(bn)
            if sha:
                row = branch_row(cache, bn, sha, chosen_sha)
                if args.type == "vue-pure-admin" and row["aheadOfTarget"] == 0 and (row["behindTarget"] or 0) > 0:
                    row["staleBranchWarning"] = True
                branch_status.append(row)

        # 本地基线分析
        baseline = {
            "originFile": {}, "packageVersionMatches": [], "hashMatchCandidates": [], "suggestedBase": None,
        }
        diff_summary = None
        base_for_diff_sha = None

        if args.dir:
            from pathlib import Path
            pdir = Path(args.dir).expanduser().resolve()
            origin_data = parse_kv_file(pdir)
            baseline["originFile"] = origin_data

            # 1. hash 匹配候选（用推荐目标历史 + release tags 作为候选池）
            tag_pool = [t["sha"] for t in release_tags]
            # 额外把 origin/main HEAD 加入 target 链扫描起点由 target_sha 自身 rev-list 覆盖；
            # 若推荐目标是分支 HEAD，其 first-parent 历史已覆盖最近提交。
            top_matches, local_files = find_best_base_commits(
                cache, branch_sha_by_name.get(default_branch, chosen_sha) if args.type == "vue-pure-admin" else chosen_sha,
                pdir, tag_shas=tag_pool, branch_scan=45, top_n=3,
            )
            # 若上面用 main 扫描导致未包含目标独有 commit，再补一次 target_sha 链
            if branch_sha_by_name.get(default_branch) != chosen_sha:
                extra, _ = find_best_base_commits(cache, chosen_sha, pdir, tag_shas=tag_pool, branch_scan=25, top_n=2)
                merged = {c["commit"]: c for c in top_matches + extra}
                top_matches = sorted(merged.values(), key=lambda x: x["score"], reverse=True)[:3]
            baseline["hashMatchCandidates"] = top_matches
            baseline["localTrackedCandidateFiles"] = local_files

            # 2. package.json version 匹配（vue-pure-admin 有效）
            local_pkg_ver = ""
            pkg_file = pdir / "package.json"
            if pkg_file.is_file():
                try:
                    local_pkg_ver = json.loads(pkg_file.read_text(encoding="utf-8", errors="replace")).get("version", "")
                except Exception:
                    pass
            if local_pkg_ver:
                baseline["packageVersionMatches"] = [
                    {"tag": t["tag"], "sha": t["sha"], "date": t["date"], "packageVersion": t["packageVersion"]}
                    for t in release_tags if t.get("packageVersion") == local_pkg_ver
                ]

            # 综合选建议基线：优先 .template-origin 精确 tag/commit；其次高置信 hash 匹配；其次 packageVersion 唯一匹配
            suggested = None
            exp_tag = origin_data.get("tag", "").strip()
            exp_commit = origin_data.get("commit", "").strip()
            if exp_tag:
                s, kind, lbl = resolve_cache_ref(cache, exp_tag)
                if s:
                    ci = commit_info(cache, s)
                    suggested = {"sha": s, "ref": exp_tag, "kind": "tag", "date": ci["date"], "packageVersion": ci["packageVersion"], "confidence": "exact", "reason": ".template-origin 文件明确记录的基线 tag"}
            if not suggested and exp_commit:
                s, kind, lbl = resolve_cache_ref(cache, exp_commit)
                if s:
                    ci = commit_info(cache, s)
                    suggested = {"sha": s, "ref": exp_commit, "kind": "commit", "date": ci["date"], "confidence": "exact", "reason": ".template-origin 记录的 commit"}
            if not suggested and top_matches and top_matches[0]["score"] >= 0.6:
                m0 = top_matches[0]
                suggested = {"sha": m0["commit"], "ref": (m0.get("tags") or [m0["commit"]])[0], "kind": "tag" if m0.get("tags") else "commit", "tags": m0.get("tags", []), "date": m0["date"], "confidence": "high" if m0["score"] >= 0.85 else "medium",
                             "score": m0["score"], "reason": "本地文件哈希与上游提交相似度最高（Jaccard=%.2f，%d 个文件精确一致）" % (m0["score"], m0["matchedFiles"])}
            if not suggested and baseline["packageVersionMatches"]:
                pm = baseline["packageVersionMatches"][0]
                multi = len(baseline["packageVersionMatches"]) > 1
                suggested = {"sha": pm["sha"], "ref": pm["tag"], "kind": "tag", "date": pm["date"], "confidence": "low" if multi else "medium",
                             "reason": "package.json version=%s 匹配%s tag %s（建议人工确认基线）" % (local_pkg_ver, "多个中的最新一个" if multi else "唯一", pm["tag"])}
            baseline["suggestedBase"] = suggested
            if suggested:
                base_for_diff_sha = suggested["sha"]

        diff_summary = diff_range_summary(cache, base_for_diff_sha, chosen_sha) if base_for_diff_sha and base_for_diff_sha != chosen_sha else None

        recent_main = []
        if branch_sha_by_name.get(default_branch):
            from fe_common import git_run
            rc, out, _ = git_run(["-C", str(cache), "log", "--format=%h%x1f%cI%x1f%s", "--max-count=10", branch_sha_by_name[default_branch]], timeout=30)
            if rc == 0:
                for ln in out.splitlines():
                    ps = ln.split("\x1f")
                    if len(ps) == 3:
                        recent_main.append({"sha": ps[0], "date": ps[1], "subject": ps[2]})

        # 清理 upstreamTags 输出体积：只保留最近 10 个并提示不默认推荐
        upstream_tag_brief = [
            {"tag": t["tag"], "sha": t["shortSha"], "date": t["date"], "packageVersion": t["packageVersion"]}
            for t in upstream_tags[:10]
        ]

        out = {
            "ok": True,
            "baseType": args.type,
            "repoUrl": cfg["repoUrl"],
            "defaultBranch": default_branch,
            "giteeReleases": releases[:15],
            "giteeReleasesNote": rel_note,
            "hasTags": bool(release_tags or (args.type != "vue-pure-admin" and tags_raw)),
            "releaseTags": release_tags[:20],
            "upstreamOfficialTagsExcluded": upstream_tag_brief if args.type == "vue-pure-admin" else [],
            "upstreamTagsNote": "以上 v* tag 为上游官方 pure-admin 源码 tag，未经 taybct 适配（可能覆盖 taybct 认证/请求层改造），除非用户明确要求合上游官方代码，否则不要选" if args.type == "vue-pure-admin" and upstream_tag_brief else "",
            "recommendedTarget": {
                "ref": chosen.get("tag") if chosen.get("kind") == "tag" else chosen.get("refName", default_branch),
                "sha": chosen_sha,
                "kind": chosen.get("kind"),
                "mode": recommended_mode,
                "date": chosen["date"],
                "packageVersion": chosen.get("packageVersion", ""),
                "reason": recommendation_reason,
            },
            "recommendedWarning": warning,
            "branchStatus": branch_status,
            "recentDefaultBranchCommits": recent_main,
            "baseline": baseline,
            "baseToTargetDiff": diff_summary,
            "branchSelectionRule": "以 recommendedTarget（正式 Release/tag）为默认建议；若用户明确要未发布修复，可从 branchStatus 选择比推荐目标领先的分支（如 dev），并展示其领先提交。不要凭分支名猜新旧。",
        }
        emit(out, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc), "baseType": args.type}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
