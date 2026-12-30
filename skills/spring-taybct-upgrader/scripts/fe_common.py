#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端底座升级共享工具（仅标准库）：缓存仓库、token 脱敏、基线哈希匹配、快照导出。"""
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import urllib.parse
from pathlib import Path

from upg_common import load_registry

CACHE_ROOT = Path(tempfile.gettempdir()) / "taybct-upgrader-frontend-cache"

AUTH_FAIL_MARKERS = (
    "authentication failed", "could not read username", "could not read password",
    "terminal prompts disabled", "permission denied", "access denied",
    "returned error: 401", "returned error: 403", "returned error: 404",
    "http basic: access denied", "invalid username or password", "repository not found",
)

FE_MATCH_SKIP_DIRS = {
    "node_modules", "dist", ".git", ".turbo", ".cache", ".vite", "coverage",
    ".taybct", "logs", ".idea", ".codegraph", ".scratch",
}


def load_frontend_cfg(base_type):
    cfg = load_registry().get("frontends", {}).get(base_type)
    if not cfg:
        raise RuntimeError("未知前端底座类型: %r（可选: gx-web-monorepo-template / vue-pure-admin）" % base_type)
    return cfg


def redact(text, secrets):
    s = str(text or "")
    for sec in secrets:
        if not sec:
            continue
        for v in {sec, urllib.parse.quote(sec, safe=""), urllib.parse.quote_plus(sec)}:
            if v:
                s = s.replace(v, "***")
    return s


def clean_repo_url(url):
    parsed = urllib.parse.urlsplit((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise RuntimeError("仅支持 http/https 前端仓库地址: %s" % url)
    host = parsed.netloc.rsplit("@", 1)[-1]
    path = parsed.path.rstrip("/")
    if not path.endswith(".git"):
        path += ".git"
    return urllib.parse.urlunsplit((parsed.scheme, host, path, "", ""))


def norm_repo_key(url):
    """用于比较两个 remote URL 是否指向同一仓库（忽略 .git、末尾斜杠与内嵌凭据）。"""
    try:
        return clean_repo_url(url).lower().replace(".git", "")
    except Exception:
        return (url or "").strip().rstrip("/").lower()


def build_auth_url(clean_url, token, username=None):
    clean_url = clean_repo_url(clean_url)
    if not token:
        return clean_url
    token = token.strip()
    if ":" in token and username is None:
        user, secret = token.split(":", 1)
    else:
        user = username or "oauth2"
        secret = token
    cred = "%s:%s" % (urllib.parse.quote(user, safe=""), urllib.parse.quote(secret, safe=""))
    parsed = urllib.parse.urlsplit(clean_url)
    return urllib.parse.urlunsplit((parsed.scheme, cred + "@" + parsed.netloc, parsed.path, "", ""))


def git_run(args, cwd=None, timeout=300, binary=False, secrets=()):
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(
            ["git"] + [str(a) for a in args],
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, env=env,
        )
        if binary:
            out_b = p.stdout or b""
            err_s = (p.stderr or b"").decode("utf-8", errors="replace")
            return p.returncode, out_b, redact(err_s, secrets)
        out_s = (p.stdout or b"").decode("utf-8", errors="replace")
        err_s = (p.stderr or b"").decode("utf-8", errors="replace")
        return p.returncode, out_s, redact(err_s, secrets)
    except subprocess.TimeoutExpired:
        return -1, b"" if binary else "", "git 命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, b"" if binary else "", "未找到 git 命令"
    except Exception as exc:
        return -1, b"" if binary else "", redact(str(exc), secrets)


def is_auth_failure(text):
    low = (text or "").lower()
    return any(m in low for m in AUTH_FAIL_MARKERS)


def cache_dir_for(repo_url):
    clean = clean_repo_url(repo_url)
    h = hashlib.md5(clean.encode("utf-8")).hexdigest()[:10]
    name = clean.rsplit("/", 1)[-1].replace(".git", "")
    return CACHE_ROOT / ("%s-%s.git" % (re.sub(r"[^\w.-]", "_", name), h))


def ensure_cache(repo_url, token=None, username=None, fetch=True):
    """在临时缓存目录维护上游完整 bare 仓库。token 仅用于 fetch URL 参数，绝不写入 config。"""
    clean = clean_repo_url(repo_url)
    cache = cache_dir_for(clean)
    secrets = [token] if token else []
    if not cache.is_dir():
        cache.parent.mkdir(parents=True, exist_ok=True)
        rc, _, err = git_run(["init", "--bare", str(cache)], timeout=60)
        if rc != 0:
            raise RuntimeError("初始化前端上游缓存仓库失败: %s" % err.strip())
    git_run(["-C", str(cache), "config", "remote.origin.url", clean], timeout=20)

    if fetch:
        fetch_url = build_auth_url(clean, token, username)
        rc, _, err = git_run(
            ["-C", str(cache), "fetch", "--prune", fetch_url,
             "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*"],
            timeout=600, secrets=secrets,
        )
        if rc != 0:
            return cache, {
                "fetched": False,
                "needToken": is_auth_failure(err),
                "error": (err or "git fetch 失败").strip()[-1200:],
            }
    # 查询远端默认分支名（HEAD -> refs/heads/...）
    default_branch = ""
    ls_url = build_auth_url(clean, token, username)
    rc, out, _ = git_run(["ls-remote", "--symref", ls_url, "HEAD"], timeout=45, secrets=secrets)
    if rc == 0 and out:
        m = re.search(r"ref:\s+refs/heads/([^\s]+)\s+HEAD", out)
        if m:
            default_branch = m.group(1)
    return cache, {"fetched": True, "cleanRepoUrl": clean, "defaultBranch": default_branch or "main"}


def resolve_cache_ref(cache, ref):
    """把用户传入的 tag / 分支 / commit 解析为缓存中的精确 commit SHA。
    返回 (sha, kind, label)，kind 为 tag / branch / commit。"""
    ref = (ref or "").strip()
    if not ref:
        return None, None, ""
    candidates = []
    label = ref
    if ref.startswith("refs/tags/"):
        candidates.append((ref + "^{commit}", "tag", ref[len("refs/tags/"):]))
    elif ref.startswith("refs/remotes/origin/"):
        candidates.append((ref + "^{commit}", "branch", ref.split("refs/remotes/origin/", 1)[1]))
    elif ref.startswith("origin/"):
        candidates.append(("refs/remotes/" + ref + "^{commit}", "branch", ref[len("origin/"):]))
    else:
        candidates.append(("refs/tags/" + ref + "^{commit}", "tag", ref))
        candidates.append(("refs/remotes/origin/" + ref + "^{commit}", "branch", ref))
        candidates.append((ref + "^{commit}", "commit", ref))
    for rev, kind, lbl in candidates:
        rc, out, _ = git_run(["-C", str(cache), "rev-parse", "--verify", rev], timeout=30)
        sha = out.strip()
        if rc == 0 and re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha, kind, lbl
    return None, None, label


def commit_info(cache, sha):
    rc, out, _ = git_run(
        ["-C", str(cache), "show", "-s", "--format=%H%x1f%h%x1f%cI%x1f%s", sha], timeout=30,
    )
    info = {"sha": sha, "shortSha": sha[:8], "date": "", "subject": ""}
    if rc == 0 and out.strip():
        parts = out.strip().splitlines()[0].split("\x1f")
        if len(parts) >= 4:
            info.update({"sha": parts[0], "shortSha": parts[1], "date": parts[2], "subject": parts[3]})
    pkg = read_pkg_at_ref(cache, sha)
    info["packageName"] = pkg.get("name", "")
    info["packageVersion"] = pkg.get("version", "")
    return info


def read_pkg_at_ref(cache, ref):
    rc, out, _ = git_run(["-C", str(cache), "show", "%s:package.json" % ref], timeout=30)
    if rc != 0 or not out.strip():
        return {}
    try:
        d = json.loads(out)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def ahead_behind(cache, base_sha, head_sha):
    """返回 head 相对 base 的 (ahead, behind)：ahead 为 head 独有提交数，behind 为 base 独有提交数。"""
    rc, out, _ = git_run(
        ["-C", str(cache), "rev-list", "--left-right", "--count", "%s...%s" % (base_sha, head_sha)],
        timeout=60,
    )
    if rc != 0:
        return None, None
    parts = out.split()
    if len(parts) >= 2:
        # A...B 左列 = 在 A 不在 B（head 相对 base 落后），右列 = 在 B 不在 A（head 领先）
        return int(parts[1]), int(parts[0])
    return None, None


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def local_blob_map(root):
    root = Path(root)
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = [d for d in dirnames if d not in FE_MATCH_SKIP_DIRS]
        for fn in filenames:
            if fn.endswith((".pyc", ".log")) or fn in (".DS_Store", "Thumbs.db"):
                continue
            fp = Path(dirpath) / fn
            rel = fn if rel_dir in (".", "") else rel_dir + "/" + fn
            try:
                if fp.stat().st_size > 5 * 1024 * 1024:
                    continue
                raw = fp.read_bytes()
                # Windows core.autocrlf 会把工作区文本检出为 CRLF；归一化为 LF 再算 git blob 哈希才能与上游 tree 对齐
                norm = raw.replace(b"\r\n", b"\n") if b"\0" not in raw[:8192] else raw
                result[rel] = blob_sha(norm)
            except OSError:
                continue
    return result


def tree_blob_map(cache, commit_sha):
    rc, out, _ = git_run(["-C", str(cache), "ls-tree", "-r", "-z", commit_sha], timeout=60)
    m = {}
    if rc != 0:
        return m
    for entry in out.split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta, path = entry.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[1] == "blob":
            m[path] = parts[2]
    return m


def find_best_base_commits(cache, target_sha, root, tag_shas=None, branch_scan=40, top_n=3):
    """用本地文件 git blob 哈希与候选 commit 的文件树做 Jaccard 相似度匹配，找出最可能的上游基线 commit。"""
    u_blobs = local_blob_map(root)
    cand = []
    seen = set()
    for sha in (tag_shas or []):
        if sha and sha not in seen:
            seen.add(sha)
            cand.append((sha, "tag"))
    rc, out, _ = git_run(
        ["-C", str(cache), "rev-list", "--first-parent", "--max-count=%d" % branch_scan, target_sha],
        timeout=60,
    )
    for line in out.splitlines():
        sha = line.strip()
        if re.fullmatch(r"[0-9a-f]{40}", sha) and sha not in seen:
            seen.add(sha)
            cand.append((sha, "commit"))
    scored = []
    for sha, src in cand:
        tb = tree_blob_map(cache, sha)
        if not tb:
            continue
        inter = sum(1 for p, h in u_blobs.items() if tb.get(p) == h)
        union = len(u_blobs) + len(tb) - inter
        jaccard = inter / union if union else 0.0
        scored.append({
            "commit": sha,
            "matchedFiles": inter,
            "localFiles": len(u_blobs),
            "baseFiles": len(tb),
            "score": round(jaccard, 4),
            "source": src,
        })
    scored.sort(key=lambda x: (x["score"], x["matchedFiles"]), reverse=True)
    top = scored[:max(1, top_n)]
    # 附上精确 tag 标签（若该 commit 恰是某 tag）
    tags_out = list_tags(cache)
    tag_by_sha = {}
    for t in tags_out:
        tag_by_sha.setdefault(t["commit"], []).append(t["name"])
    for item in top:
        info = commit_info(cache, item["commit"])
        item.update({"shortCommit": info["shortSha"], "date": info["date"], "subject": info["subject"], "packageVersion": info["packageVersion"]})
        item["tags"] = tag_by_sha.get(item["commit"], [])
    return top, len(u_blobs)


def list_tags(cache):
    rc, out, _ = git_run(
        ["-C", str(cache), "for-each-ref", "--format=%(refname)%1f%(objecttype)%1f%(objectname)%1f%(*objectname)", "refs/tags"],
        timeout=60,
    )
    tags = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        name = parts[0][len("refs/tags/"):] if parts[0].startswith("refs/tags/") else parts[0]
        commit = parts[3] if len(parts) > 3 and re.fullmatch(r"[0-9a-f]{40}", parts[3]) else parts[2]
        tags.append({"name": name, "commit": commit, "tagObject": parts[2]})
    return tags


def list_remote_branches(cache):
    rc, out, _ = git_run(
        ["-C", str(cache), "for-each-ref", "--format=%(refname:short)%1f%(objectname)", "refs/remotes/origin"],
        timeout=60,
    )
    branches = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 2 and parts[0] != "origin/HEAD":
            branches.append({"name": parts[0][len("origin/"):] if parts[0].startswith("origin/") else parts[0], "sha": parts[1]})
    return branches


def diff_range_summary(cache, base_sha, target_sha):
    rc1, cnt, _ = git_run(["-C", str(cache), "rev-list", "--count", "%s..%s" % (base_sha, target_sha)], timeout=60)
    rc2, stat, _ = git_run(["-C", str(cache), "diff", "--shortstat", base_sha, target_sha], timeout=120)
    rc3, log_out, _ = git_run(
        ["-C", str(cache), "log", "--format=%H%x1f%h%x1f%s%x1f%b%x1e", "%s..%s" % (base_sha, target_sha)],
        timeout=120,
    )
    breaking = []
    if rc3 == 0:
        for rec in log_out.split("\x1e"):
            rec = rec.strip()
            if not rec:
                continue
            parts = rec.split("\x1f")
            if len(parts) < 3:
                continue
            full_sha, short_sha, subj = parts[0], parts[1], parts[2]
            body = parts[3] if len(parts) > 3 else ""
            if re.search(r"\w+\([^)]*\)!:", subj) or re.search(r"\w+!:", subj) or "BREAKING CHANGE" in body or "BREAKING CHANGE" in subj:
                breaking.append({"sha": short_sha, "subject": subj, "note": (body[:200].replace("\n", " ") if "BREAKING CHANGE" in body else "")})
    commits_sample = []
    if rc3 == 0:
        for rec in log_out.split("\x1e")[:30]:
            parts = rec.strip().split("\x1f")
            if len(parts) >= 3 and parts[1]:
                commits_sample.append({"sha": parts[1], "subject": parts[2]})
    return {
        "commitsCount": int(cnt.strip()) if rc1 == 0 and cnt.strip().isdigit() else None,
        "shortStat": stat.strip() if rc2 == 0 else "",
        "breakingCount": len(breaking),
        "breakingCommits": breaking[:20],
        "recentCommits": commits_sample,
    }


def export_archive(cache, commit_sha, dest_dir):
    """把指定 commit 的文件树导出到 dest_dir（安全解压 git archive 输出，不写 .git）。"""
    rc, data, err = git_run(["-C", str(cache), "archive", "--format=tar", commit_sha], binary=True, timeout=300)
    if rc != 0:
        raise RuntimeError("git archive 导出失败 (%s): %s" % (commit_sha[:8], err))
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
        for m in tf.getmembers():
            name = m.name
            while name.startswith("./"):
                name = name[2:]
            if not name or name.startswith("/") or ".." in Path(name).parts or (len(name) >= 2 and name[1] == ":"):
                continue
            target = dest / name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                if src is not None:
                    target.write_bytes(src.read())
    return dest


def slugify(text, max_len=40):
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", (text or "").strip()).strip("-")
    return (s or "latest")[:max_len]
