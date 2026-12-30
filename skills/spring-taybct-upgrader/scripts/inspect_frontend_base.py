#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读识别前端目录的底座类型（gx-web-monorepo-template / vue-pure-admin / unknown）。

- 强特征打分（.template-origin、package.json name、@gx-web/* 或 @pureadmin/* 依赖、monorepo 布局、git remote 地址）。
- 证据不足或两类分数接近时返回 detectedType="unknown" + needUserChoose=true，供调用方用 AskUserQuestion 询问用户二选一。
- 若 --dir 是后端项目目录（无 package.json），自动搜索常见子目录并返回 frontendCandidates。

用法:
  python inspect_frontend_base.py --dir D:/path/to/frontend --json
"""
import argparse
import json
from pathlib import Path

from upg_common import emit, git_cmd, load_registry, run_capture, setup_stdio


def parse_kv_file(path):
    data = {}
    raw = []
    if not path.is_file():
        return data, raw
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        data[k.strip()] = v.strip()
        raw.append(line)
    return data, raw


def collect_remote_urls(root):
    urls = {}
    rc, out = git_cmd(root, "remote", "-v")
    if rc == 0:
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) >= 3 and parts[1] not in urls:
                urls[parts[0]] = parts[1]
    return urls


def find_package_subdirs(root, max_depth=3):
    results = []
    skip = {"node_modules", ".git", "dist", "target", "build", ".idea", ".taybct", "coverage", ".cache"}

    def walk(d, depth):
        if depth > max_depth:
            return
        try:
            children = sorted(d.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for c in children:
            if not c.is_dir() or c.name in skip:
                continue
            if (c / "package.json").is_file():
                try:
                    pkg = json.loads((c / "package.json").read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    pkg = {}
                results.append({
                    "dir": str(c),
                    "name": pkg.get("name", ""),
                    "monorepo": (c / "pnpm-workspace.yaml").is_file(),
                    "hasTemplateOrigin": (c / ".template-origin").is_file(),
                })
            walk(c, depth + 1)
    walk(Path(root), 1)
    return results


def score_types(root, pkg, remote_urls):
    deps = {}
    for k in ("dependencies", "devDependencies", "peerDependencies"):
        v = pkg.get(k)
        if isinstance(v, dict):
            deps.update(v)

    gx_score, gx_ev = 0, []
    pure_score, pure_ev = 0, []

    origin_data, _ = parse_kv_file(root / ".template-origin")
    if (root / ".template-origin").is_file():
        gx_score += 5
        gx_ev.append("存在 .template-origin 文件（gx 官方下游标记）")
    origin_repo = (origin_data.get("repo") or "").lower()
    if "gx-web-monorepo-template" in origin_repo:
        gx_score += 3
        gx_ev.append(".template-origin 的 repo 指向 gx-web-monorepo-template")

    name = (pkg.get("name") or "").strip().lower()
    if name == "gx-web-monorepo-template" or name.startswith("gx-web"):
        gx_score += 4
        gx_ev.append("package.json name=%s" % name)
    gx_dep_hits = [d for d in deps if d.startswith("@gx-web/")]
    if gx_dep_hits:
        gx_score += 3
        gx_ev.append("依赖含 @gx-web/* 包（%s）" % ", ".join(sorted(gx_dep_hits)[:5]))
    if (root / "pnpm-workspace.yaml").is_file() and (root / "apps" / "web").is_dir():
        gx_score += 2
        gx_ev.append("pnpm monorepo 布局（pnpm-workspace.yaml + apps/web）")

    if name == "vue-pure-admin":
        pure_score += 5
        pure_ev.append("package.json name=vue-pure-admin")
    pure_dep_hits = [d for d in deps if d.startswith("@pureadmin/")]
    if pure_dep_hits:
        pure_score += 3
        pure_ev.append("依赖含 @pureadmin/* 包（%s）" % ", ".join(sorted(pure_dep_hits)[:5]))
    if (root / "src" / "views").is_dir() and (root / "vite.config.ts").is_file() and not (root / "pnpm-workspace.yaml").is_file():
        pure_score += 2
        pure_ev.append("单应用结构（src/views + vite.config.ts，无 monorepo workspace）")

    remote_text = " ".join(remote_urls.values()).lower()
    if "gx-web-monorepo-template" in remote_text:
        gx_score += 4
        gx_ev.append("git remote 指向 gx-web-monorepo-template")
    if "mangocrisp/vue-pure-admin" in remote_text:
        pure_score += 4
        pure_ev.append("git remote 指向 mangocrisp/vue-pure-admin")
    elif "vue-pure-admin" in remote_text or "pure-admin" in remote_text:
        pure_score += 2
        pure_ev.append("git remote 指向 vue-pure-admin 相关仓库（需确认是否为 mangocrisp 适配源）")

    return gx_score, gx_ev, pure_score, pure_ev


def detect_dir(root):
    root = Path(root)
    out = {
        "ok": True,
        "dir": str(root),
        "hasPackageJson": (root / "package.json").is_file(),
        "detectedType": "unknown",
        "needUserChoose": True,
        "packageName": "",
        "packageVersion": "",
        "packageManager": "",
        "engines": {},
        "scripts": {},
        "templateOrigin": {},
        "templateOriginRaw": [],
        "git": {"isRepo": (root / ".git").exists(), "branch": "", "head": "", "dirtyCount": 0, "remotes": {}},
        "scores": {"gx-web-monorepo-template": 0, "vue-pure-admin": 0},
        "evidence": {"gx-web-monorepo-template": [], "vue-pure-admin": []},
        "toolchain": {},
    }
    reg = load_registry().get("frontends", {})
    out["choices"] = [
        {"value": k, "label": v.get("label", k), "repoUrl": v.get("repoUrl", "")}
        for k, v in reg.items()
    ]

    if out["hasPackageJson"]:
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8-sig", errors="replace"))
        except Exception as exc:
            out["ok"] = False
            out["error"] = "package.json 解析失败: %s" % exc
            return out
        out["packageName"] = pkg.get("name", "")
        out["packageVersion"] = pkg.get("version", "")
        out["packageManager"] = pkg.get("packageManager", "")
        out["engines"] = pkg.get("engines", {}) or {}
        out["scripts"] = list((pkg.get("scripts") or {}).keys())
    else:
        out["frontendCandidates"] = find_package_subdirs(root)
        return out

    origin_data, raw = parse_kv_file(root / ".template-origin")
    out["templateOrigin"] = origin_data
    out["templateOriginRaw"] = raw

    git_info = out["git"]
    if git_info["isRepo"]:
        rc, b = git_cmd(root, "rev-parse", "--abbrev-ref", "HEAD")
        git_info["branch"] = b.strip() if rc == 0 else ""
        rc, h = git_cmd(root, "rev-parse", "HEAD")
        git_info["head"] = h.strip() if rc == 0 else ""
        _, por = git_cmd(root, "status", "--porcelain")
        git_info["dirtyCount"] = len([ln for ln in por.splitlines() if ln.strip()])
        git_info["remotes"] = collect_remote_urls(root)
    else:
        git_info["remotes"] = {}

    gx_s, gx_ev, pure_s, pure_ev = score_types(root, pkg, git_info["remotes"])
    out["scores"] = {"gx-web-monorepo-template": gx_s, "vue-pure-admin": pure_s}
    out["evidence"] = {"gx-web-monorepo-template": gx_ev, "vue-pure-admin": pure_ev}

    # 置信判定：最高分 >= 5 且领先另一类型 >= 3
    if gx_s >= 5 and gx_s - pure_s >= 3:
        out["detectedType"] = "gx-web-monorepo-template"
        out["needUserChoose"] = False
    elif pure_s >= 5 and pure_s - gx_s >= 3:
        out["detectedType"] = "vue-pure-admin"
        out["needUserChoose"] = False

    # 包管理器与 Node 版本只读探测
    for cmd_name, argv in (("node", ["node", "--version"]), ("pnpm", ["pnpm", "--version"]), ("npm", ["npm", "--version"])):
        rc, ver = run_capture(argv, timeout=10)
        out["toolchain"][cmd_name] = ver.strip().splitlines()[0] if rc == 0 and ver.strip() else ""
    return out


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="前端底座类型只读识别")
    ap.add_argument("--dir", required=True, help="前端目录或包含前端子项目的后端目录")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    root = Path(args.dir).expanduser().resolve()
    if not root.is_dir():
        emit({"ok": False, "error": "目录不存在: %s" % root}, as_json=True)
        return 1
    try:
        info = detect_dir(root)
        emit(info, as_json=True)
        return 0 if info.get("ok") else 1
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
