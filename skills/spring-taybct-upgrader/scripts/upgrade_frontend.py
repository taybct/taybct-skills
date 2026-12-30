#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行前端底座升级（默认 dry-run，--yes 才改动项目；不自动 commit / push / 合回原分支）。

两条执行路径（--mode auto 自动选择）：
1. git-merge：本地有 .git 且与上游目标提交存在共同祖先时，新建 chore/upgrade-frontend-* 分支，
   fetch 上游到独立 remote（不覆盖已有 upstream），执行 git merge --no-ff --no-commit <目标commit>。
2. three-way：无 .git（且可用 --init-git 建基线）或 git 历史不连续（squash/下载 zip）时，
   用 --base（或高置信哈希自动匹配）导出基线快照 A 与目标快照 B，调用 three_way_apply.py --preset frontend。

两种路径共同规则：
- 冲突代码文件保留给 AI 语义解决（退出码 2）；lockfile 冲突一律取上游版本再靠 install 重新生成（绝不写冲突标记）。
- gx 类型自动维护 .template-origin（tag 目标更新 tag=；分支/commit 目标记录 branch=、commit=，保留原有键）。
- 不自动 git commit / push；安装（--install）与验证构建（--build）按真实执行结果汇报。

用法:
  # dry-run 预演（计算模式、基线候选、差异与冲突预览）
  python upgrade_frontend.py --dir D:/fe --type gx-web-monorepo-template --target main
  # 用户确认目标与基线后执行
  python upgrade_frontend.py --dir D:/fe --type gx-web-monorepo-template --target main \
    --sync-remote --install --build --yes --json
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from fe_common import (
    build_auth_url, clean_repo_url, commit_info, diff_range_summary, ensure_cache, export_archive,
    find_best_base_commits, git_run, load_frontend_cfg, norm_repo_key, resolve_cache_ref, slugify,
)
from upg_common import git_cmd, load_registry, setup_stdio, emit

SCRIPT_DIR = Path(__file__).resolve().parent


def parse_kv_file(path):
    d = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                d[k.strip()] = v.strip()
    return d


def local_git_state(root):
    state = {"isRepo": (Path(root) / ".git").exists(), "branch": "", "head": "", "trackedDirty": [], "remotes": {}}
    if not state["isRepo"]:
        return state
    rc, b = git_cmd(root, "rev-parse", "--abbrev-ref", "HEAD")
    state["branch"] = b.strip() if rc == 0 else ""
    rc, h = git_cmd(root, "rev-parse", "HEAD")
    state["head"] = h.strip() if rc == 0 else ""
    _, por = git_cmd(root, "status", "--porcelain", "--untracked-files=no")
    state["trackedDirty"] = [ln[3:].strip() for ln in por.splitlines() if ln.strip()]
    _, rv = git_cmd(root, "remote", "-v")
    for ln in rv.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and parts[0] not in state["remotes"]:
            state["remotes"][parts[0]] = parts[1]
    return state


def conflicted_files(root):
    rc, out = git_cmd(root, "diff", "--name-only", "--diff-filter=U", "-z")
    if rc != 0:
        return []
    return [p for p in out.split("\0") if p]


def is_lockfile(rel):
    return rel.replace("\\", "/").rsplit("/", 1)[-1] in ("pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lock", "bun.lockb")


def write_template_origin(root, cfg, target_kind, target_label, target_sha):
    origin_name = cfg.get("originFile") or ".template-origin"
    p = Path(root) / origin_name
    lines = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
    updates = {}
    kv = parse_kv_file(p)
    if not kv.get("repo"):
        updates["repo"] = cfg["repoUrl"]
    if target_kind == "tag":
        updates["tag"] = target_label
    else:
        if target_kind == "branch":
            updates["branch"] = target_label
        updates["commit"] = target_sha
    seen = set()
    new_lines = []
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append("%s=%s" % (k, updates[k]))
                seen.add(k)
            else:
                new_lines.append(ln)
        else:
            new_lines.append(ln)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append("%s=%s" % (k, v))
    p.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return str(p)


def run_proc(cmd, cwd, timeout=900):
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, env=env)
        out = (p.stdout or b"").decode("utf-8", errors="replace")
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except Exception as exc:
        return -1, str(exc)


def resolve_pm_runner(root, explicit_pnpm_ver=""):
    """决定用哪个命令执行包管理器：返回 (pm_name, base_cmd_list, label, note)。
    若全局 pnpm 为 v11+ 而项目仍用 pnpm 10 以前的配置（package.json.pnpm / .npmrc shamefully-hoist），
    自动改用 npx --yes pnpm@10 运行（不修改项目任何配置文件），避免 v11 忽略旧配置导致 vue-demi 未提升/脚本未审批。
    """
    pkg_file = Path(root) / "package.json"
    pkg = json.loads(pkg_file.read_text(encoding="utf-8", errors="replace")) if pkg_file.is_file() else {}
    pm_field = pkg.get("packageManager") or ""
    pm_name = pm_field.split("@", 1)[0] if pm_field else ""
    has_pnpm_layout = (Path(root) / "pnpm-lock.yaml").is_file() or (Path(root) / "pnpm-workspace.yaml").is_file()
    if not pm_name:
        if has_pnpm_layout:
            pm_name = "pnpm"
        elif (Path(root) / "yarn.lock").is_file():
            pm_name = "yarn"
        else:
            pm_name = "npm"

    note = ""
    if pm_name == "pnpm":
        target_ver = explicit_pnpm_ver
        if not target_ver and pm_field.startswith("pnpm@"):
            pv = pm_field.split("@", 1)[1].strip()
            if pv:
                target_ver = pv
        global_pnpm = shutil.which("pnpm")
        global_major = None
        if global_pnpm and not target_ver:
            # 读 package.json.pnpm 与 .npmrc 判断是否依赖 pnpm<=10 旧配置语法
            npmrc_txt = (Path(root) / ".npmrc").read_text(encoding="utf-8", errors="replace") if (Path(root) / ".npmrc").is_file() else ""
            legacy_cfg = bool((pkg.get("pnpm") or {}).get("onlyBuiltDependencies")) or ("shamefully-hoist" in npmrc_txt)
            # 已显式在 pnpm-workspace.yaml 使用 allowBuilds 等新版配置的项目（如 gx）不触发回退
            ws_txt = (Path(root) / "pnpm-workspace.yaml").read_text(encoding="utf-8", errors="replace") if (Path(root) / "pnpm-workspace.yaml").is_file() else ""
            if legacy_cfg and "allowBuilds:" not in ws_txt:
                rc_v, v_out = run_proc([global_pnpm, "--version"], cwd=root, timeout=20)
                if rc_v == 0:
                    import re as _re
                    vs = _re.findall(r"(?m)^\s*(\d+)\.\d+\.\d+\s*$", v_out)
                    if vs:
                        global_major = int(vs[-1])
                if global_major is not None and global_major >= 11:
                    target_ver = "10"
                    note = ("检测到项目仍使用 pnpm 10 以前的配置写法（package.json.pnpm.onlyBuiltDependencies 或 .npmrc shamefully-hoist），"
                            "而本机全局 pnpm 为 v%d（pnpm 10/11 已改为 pnpm-workspace.yaml 新配置格式，直接用全局 v11 会忽略旧配置）。"
                            "已自动改用 npx --yes pnpm@10 执行安装与构建，不改动项目配置文件；若你已在终端用其他版本跑通，也可通过 --pnpm-version 显式指定。" % global_major)
        if target_ver:
            npx = shutil.which("npx")
            base = ([npx] if npx else ["npx"]) + ["--yes", "pnpm@%s" % target_ver]
            return pm_name, base, "pnpm@%s" % target_ver, note
        return pm_name, ([global_pnpm] if global_pnpm else ["pnpm"]), "pnpm", note

    exe = shutil.which(pm_name)
    return pm_name, ([exe] if exe else [pm_name]), pm_name, note


def run_pm_build_script(base_cmd, root, script_name):
    rc, out = run_proc(base_cmd + ["run", script_name], cwd=root, timeout=1200)
    # Windows 兜底：若脚本里含 Unix 环境变量赋值等 cmd 不认识的语法且 .npmrc 未启用 shell-emulator，改用 Git Bash script-shell 重跑一次
    if rc != 0 and os.name == "nt" and ("不是内部或外部命令" in out or "is not recognized as an internal" in out):
        bash_exe = shutil.which("bash")
        if bash_exe:
            bash_norm = bash_exe.replace("\\", "/")
            rc2, out2 = run_proc(base_cmd + ["--config.script-shell=%s" % bash_norm, "run", script_name], cwd=root, timeout=1200)
            return rc2, out2, True
    return rc, out, False


def do_install_and_build(root, cfg, do_install, do_build, explicit_pnpm_ver=""):
    results = {"steps": [], "installOk": None, "buildOk": None, "verifyScriptsRun": []}
    pm_name, base_cmd, label, pm_note = resolve_pm_runner(root, explicit_pnpm_ver)
    if pm_note:
        results["packageManagerNote"] = pm_note
    pkg = json.loads((Path(root) / "package.json").read_text(encoding="utf-8", errors="replace"))
    node_v = ""
    nexe = shutil.which("node")
    if nexe:
        rc, out = run_proc([nexe, "--version"], cwd=root, timeout=20)
        node_v = out.strip() if rc == 0 else ""
    results["packageManager"] = label
    results["nodeVersion"] = node_v
    results["engines"] = pkg.get("engines", {})

    if do_build:
        do_install = True  # 构建前保证依赖与 lockfile 已同步

    if do_install:
        if pm_name == "pnpm":
            # confirmModulesPurge=false：切换 pnpm 版本需重建 node_modules 时不因无 TTY 中止
            iargs = ["install", "--prefer-offline", "--config.confirmModulesPurge=false"]
        elif pm_name == "npm":
            iargs = ["install", "--no-audit", "--no-fund"]
        else:
            iargs = ["install"]
        rc, out = run_proc(base_cmd + iargs, cwd=root, timeout=1800)
        results["installOk"] = rc == 0
        results["steps"].append({"name": "%s %s" % (label, " ".join(iargs)), "rc": rc, "outputTail": "\n".join(out.splitlines()[-40:])})
        if rc != 0 and pm_name == "pnpm" and "ERR_PNPM_IGNORED_BUILDS" in out:
            iargs2 = iargs + ["--config.strict-dep-builds=false"]
            rc2, out2 = run_proc(base_cmd + iargs2, cwd=root, timeout=1800)
            results["installOk"] = rc2 == 0
            results["steps"].append({"name": "%s %s" % (label, " ".join(iargs2)), "rc": rc2, "outputTail": "\n".join(out2.splitlines()[-40:])})
            results["installNote"] = "pnpm 严格构建审批在非交互 shell 下报错，已用 --config.strict-dep-builds=false 降级为警告继续（未开启被拦脚本）。若需特定依赖 postinstall，请用户在终端运行 approve-builds 或在 pnpm-workspace.yaml 显式配置。"
        if not results["installOk"]:
            results["buildOk"] = False
            return results

    if do_build:
        scripts = pkg.get("scripts") or {}
        candidates = []
        for s in cfg.get("verifyScripts", []):
            if s in scripts and s not in candidates:
                candidates.append(s)
        if not candidates:
            for s in ("web:ts-check", "typecheck", "type-check", "ts:check", "web:build", "build"):
                if s in scripts and s not in candidates:
                    candidates.append(s)
        results["verifyScriptsAvailable"] = list(scripts.keys())
        if not candidates:
            results["buildOk"] = False
            results["steps"].append({"name": "verify", "rc": -1, "outputTail": "package.json 中未找到可执行的验证脚本（web:ts-check / typecheck / build）"})
            return results

        def _run_script(s, required):
            rc, out, used_bash = run_pm_build_script(base_cmd, root, s)
            results["steps"].append({
                "name": "%s run %s" % (label, s), "required": required, "rc": rc, "usedBashScriptShell": used_bash,
                "outputTail": "\n".join(out.splitlines()[-50:]),
            })
            results["verifyScriptsRun"].append(s)
            return rc == 0

        required_ok = True
        for s in candidates:
            if not _run_script(s, True):
                required_ok = False

        info_candidates = [s for s in cfg.get("informationalScripts", []) if s in scripts and s not in candidates]
        if info_candidates:
            info_ok = True
            for s in info_candidates:
                if not _run_script(s, False):
                    info_ok = False
            results["informationalOk"] = info_ok
            if not info_ok:
                results["informationalNote"] = "非阻断参考脚本（如 typecheck）未通过。vue-pure-admin 上游自带的 online-doc（DocsAPI 全局变量）等演示代码在纯净 tag 上本身就有类型检查基线报错；请对比升级前基线的 typecheck 结果确认没有因冲突解决新引入的错误，最终以 build 必过项为准。"
        results["buildOk"] = required_ok
    return results


def fetch_upstream_to_local(root, cfg, token, username):
    """在用户本地 git 仓库拉取上游 refs：优先复用已指向该仓库的 remote，否则用独立名字，绝不覆盖已有 upstream 指向。"""
    clean_git = clean_repo_url(cfg["gitUrl"])
    _, remotes_out = git_cmd(root, "remote", "-v")
    remotes = {}
    for ln in remotes_out.splitlines():
        parts = ln.split()
        if len(parts) >= 2:
            remotes.setdefault(parts[0], parts[1])
    remote_name = None
    for name, url in remotes.items():
        if norm_repo_key(url) == norm_repo_key(clean_git):
            remote_name = name
            break
    if not remote_name:
        remote_name = "taybct-base"
        if remote_name in remotes:
            remote_name = "taybct-frontend-base"
        git_cmd(root, "remote", "add", remote_name, clean_git)

    fetch_specs = ["--tags", "+refs/heads/*:refs/remotes/%s/*" % remote_name]
    rc, out = git_cmd(root, "fetch", remote_name, *fetch_specs, timeout=600)
    if rc != 0 and token:
        auth_url = build_auth_url(clean_git, token, username)
        rc, out = git_cmd(root, "fetch", auth_url, *fetch_specs, timeout=600)
    return remote_name, rc, out[-1500:]


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="前端底座升级执行（默认 dry-run）")
    ap.add_argument("--dir", required=True, help="前端项目根目录")
    ap.add_argument("--type", required=True, choices=["gx-web-monorepo-template", "vue-pure-admin"])
    ap.add_argument("--target", required=True, help="目标 tag / 分支 / commit（应来自 frontend_release.py 分析并经用户确认）")
    ap.add_argument("--base", help="基线 tag / 分支 / commit（three-way 模式使用；省略时高置信自动匹配）")
    ap.add_argument("--mode", choices=["auto", "git-merge", "three-way"], default="auto")
    ap.add_argument("--branch-name", help="本地升级分支名（默认 chore/upgrade-frontend-<target>）")
    ap.add_argument("--sync-remote", action="store_true", help="建升级分支后先 fetch origin 并合并当前业务分支的远端最新代码")
    ap.add_argument("--init-git", action="store_true", help="目录无 .git 时先 git init 并做基线 commit（便于回滚与追踪）")
    ap.add_argument("--install", action="store_true", help="合并后执行包管理器 install 刷新 lockfile 与依赖（--yes 时生效）")
    ap.add_argument("--build", action="store_true", help="合并后执行 install 与类型检查/生产构建验证（--yes 时生效）")
    ap.add_argument("--pnpm-version", default="", help="显式指定 pnpm 版本（如 10 或 10.34.10，通过 npx 运行，不全局安装）")
    ap.add_argument("--force-branch", action="store_true", help="允许覆盖工作区未提交改动门禁（须用户明确同意）")
    ap.add_argument("--token", default=os.environ.get("TAYBCT_FRONTEND_TOKEN", ""))
    ap.add_argument("--username")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        root = Path(args.dir).expanduser().resolve()
        if not root.is_dir():
            raise RuntimeError("前端目录不存在: %s" % root)
        if not (root / "package.json").is_file():
            raise RuntimeError("%s 下没有 package.json，请传入前端根目录（或先确认前端子目录）" % root)

        cfg = load_frontend_cfg(args.type)
        st = local_git_state(root)
        branch_name = args.branch_name or ("chore/upgrade-frontend-" + slugify(args.target))
        base_branches = set(load_registry().get("protected", {}).get("baseBranches", []))

        # git merge --no-commit 未提交现场本身包含大量暂存改动；若已有 MERGE_HEAD（且已在本分支上），允许续跑以完成冲突处理后验证
        rc_mh0, mh0 = git_cmd(root, "rev-parse", "--verify", "MERGE_HEAD") if st["isRepo"] else (1, "")
        in_merge_continue = (rc_mh0 == 0 and bool(mh0.strip()))
        if st["isRepo"] and st["trackedDirty"] and not args.force_branch and not in_merge_continue:
            raise RuntimeError("前端工作区有未提交的已跟踪文件改动（%d 个，如 %s），请先提交或 stash，或用 --force-branch 明确确认" % (len(st["trackedDirty"]), st["trackedDirty"][:5]))

        cache, meta = ensure_cache(cfg["gitUrl"], token=args.token or None, username=args.username, fetch=True)
        if not meta.get("fetched"):
            out = {"ok": False, "needToken": meta.get("needToken", False), "error": meta.get("error")}
            if meta.get("needToken"):
                out["hint"] = "请提供 Gitee 只读 token（--token 或环境变量 TAYBCT_FRONTEND_TOKEN），或配置好本机 git 凭据后重试"
            emit(out, as_json=True)
            return 1

        target_sha, target_kind, target_label = resolve_cache_ref(cache, args.target)
        if not target_sha:
            raise RuntimeError("无法在上游仓库解析目标引用: %r（请确认 tag/分支/commit 拼写；分支可写 main 或 origin/main）" % args.target)
        target_info = commit_info(cache, target_sha)

        # 推断模式（dry-run 也尽量精确判断共同祖先）
        planned_mode = args.mode
        mode_reason = ""
        if st["isRepo"]:
            if args.mode == "three-way":
                planned_mode = "three-way"
                mode_reason = "用户指定 --mode three-way"
            else:
                # 先在本地找是否存在与 target_sha 的共同祖先：若本地已有该 commit 对象可直接判断
                rc_cat, _ = git_cmd(root, "cat-file", "-t", target_sha)
                if rc_cat == 0:
                    rc_mb, _ = git_cmd(root, "merge-base", "HEAD", target_sha)
                    has_common = rc_mb == 0
                    if args.mode == "git-merge" and not has_common:
                        raise RuntimeError("本地与目标 %s 无共同 git 祖先，git-merge 不可用；请改用 --mode auto 或 --mode three-way" % target_label)
                    planned_mode = "git-merge" if (has_common or args.mode == "auto") else "three-way"
                    if not has_common:
                        planned_mode = "three-way"
                        mode_reason = "本地 HEAD 与目标提交无共同祖先（squash/重写过历史），自动改用快照三方合并"
                    else:
                        mode_reason = "本地 HEAD 与目标提交有共同祖先，走原生 git merge --no-commit"
                else:
                    # 本地还没有 target_sha 对象（常见于首次配 upstream）：检查本地 remote tracking 分支是否与 target 同源
                    has_common_hint = False
                    for rname in list(st["remotes"].keys()):
                        for ref_try in ("refs/remotes/%s/%s" % (rname, target_label), "refs/remotes/%s/main" % rname, "refs/tags/%s" % target_label):
                            rc_r, sha_r = git_cmd(root, "rev-parse", "--verify", ref_try + "^{commit}")
                            if rc_r == 0 and sha_r.strip():
                                rc_m, _ = git_cmd(root, "merge-base", "HEAD", sha_r.strip())
                                if rc_m == 0:
                                    has_common_hint = True
                                    break
                        if has_common_hint:
                            break
                    if args.mode == "git-merge":
                        planned_mode = "git-merge"
                        mode_reason = "将在 --yes 时 fetch 上游后执行 git merge（若无共同祖先会报错提示改用 three-way）"
                    else:
                        planned_mode = "git-merge"
                        mode_reason = "本地有 .git，计划走 git-merge（--yes 时 fetch 上游后精确校验共同祖先；若无共同祖先自动回退 three-way）"
        else:
            planned_mode = "three-way" if args.mode != "git-merge" else "three-way"
            mode_reason = "目录无 .git，走快照三方合并" + ("（--yes 时先 git init 建基线 commit）" if args.init_git else "")

        # 基线解析（three-way 用，git-merge 仅用于展示差异）
        base_sha, base_kind, base_label = (None, None, None)
        base_auto_candidates = []
        base_explicit = False
        if args.base:
            base_sha, base_kind, base_label = resolve_cache_ref(cache, args.base)
            if not base_sha:
                raise RuntimeError("无法在上游仓库解析 --base 基线引用: %r" % args.base)
            base_explicit = True
        else:
            tag_shas = []
            for line in git_run(["-C", str(cache), "tag", "--list"])[1].splitlines():
                t = line.strip()
                if args.type == "vue-pure-admin" and not t.startswith("taybct-"):
                    continue
                s, _, _ = resolve_cache_ref(cache, t)
                if s:
                    tag_shas.append(s)
            top, _ = find_best_base_commits(cache, target_sha, root, tag_shas=tag_shas, branch_scan=45, top_n=3)
            base_auto_candidates = top
            if top and top[0]["score"] >= 0.75:
                base_sha = top[0]["commit"]
                base_kind, base_label = "commit", base_sha
        diff_summary = diff_range_summary(cache, base_sha, target_sha) if base_sha and base_sha != target_sha else None

        out = {
            "ok": True,
            "dryRun": not args.yes,
            "baseType": args.type,
            "dir": str(root),
            "gitBefore": st,
            "branchName": branch_name,
            "target": {"input": args.target, "sha": target_sha, "kind": target_kind, "label": target_label, "info": target_info},
            "mode": planned_mode,
            "modeReason": mode_reason,
            "base": {"sha": base_sha, "kind": base_kind, "label": base_label, "explicit": base_explicit, "autoCandidates": base_auto_candidates},
            "baseToTargetDiff": diff_summary,
            "warnings": [],
        }
        if target_kind == "branch" and args.type == "gx-web-monorepo-template":
            out["warnings"].append("目标为分支（gx 上游暂无 tag）：gx 官方建议以 tag 为正式升级单位，请确认用户同意按当前分支提交 %s 升级" % target_sha[:8])

        # 校验 branch_name 合法性
        if st["isRepo"] and branch_name != st["branch"] and branch_name in base_branches:
            raise RuntimeError("升级分支名不能是主干/基线分支 %s" % branch_name)

        # 若 three-way 且基线未定，在 dry-run 给出候选并提示 --base
        if planned_mode == "three-way" and not base_sha:
            out["ok"] = False
            out["needsBaseConfirm"] = True
            out["error"] = "未能高置信确定三方合并基线（best score=%.2f < 0.75）。请对照 base.autoCandidates 或 frontend_release.py 结果向用户确认基线，并显式传 --base <tag或commit> 后重试。" % (base_auto_candidates[0]["score"] if base_auto_candidates else 0.0)
            emit(out, as_json=True)
            return 1 if args.yes else 0

        # dry-run 对 three-way 跑一次预演（不写盘）
        tmp_dirs = []
        if not args.yes:
            if planned_mode == "three-way" and base_sha:
                work = Path(tempfile.mkdtemp(prefix="fe-tw-dry-"))
                tmp_dirs.append(work)
                try:
                    a_dir = export_archive(cache, base_sha, work / "A")
                    b_dir = export_archive(cache, target_sha, work / "B")
                    cmd = [sys.executable, str(SCRIPT_DIR / "three_way_apply.py"), "--project-dir", str(root), "--old-dir", str(a_dir), "--new-dir", str(b_dir), "--preset", "frontend", "--json"]
                    if branch_name in base_branches or st["branch"] in base_branches:
                        cmd.append("--force-branch")  # 仅 dry-run 允许预览，--yes 会先切新分支
                    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
                    preview = json.loads(p.stdout) if p.stdout.strip() else {"raw": p.stdout[-500:]}
                    out["threeWayPreview"] = {
                        "summary": preview.get("summary"),
                        "conflictCount": preview.get("conflictCount"),
                        "conflicts": preview.get("conflicts"),
                        "itemsSample": (preview.get("items") or [])[:30],
                    }
                finally:
                    for td in tmp_dirs:
                        shutil.rmtree(td, ignore_errors=True)
            out["nextAction"] = "向用户展示目标（%s / %s）、基线与差异摘要、预计冲突，确认后加 --yes 执行（可选 --sync-remote --install --build）" % (target_label, target_sha[:8])
            emit(out, as_json=True)
            return 0

        # ===== 以下为 --yes 真正写盘 =====
        created_branch = False
        if st["isRepo"]:
            if st["branch"] == branch_name:
                created_branch = False
            else:
                rc_chk, _ = git_cmd(root, "show-ref", "--verify", "refs/heads/%s" % branch_name)
                if rc_chk == 0:
                    raise RuntimeError("本地分支 %s 已存在且当前不在该分支上，请换 --branch-name 或先自行 checkout 后再执行" % branch_name)
                rc, msg = git_cmd(root, "checkout", "-b", branch_name, timeout=60)
                if rc != 0:
                    raise RuntimeError("创建升级分支 %s 失败: %s" % (branch_name, msg))
                created_branch = True
            if args.sync_remote and st["branch"] and st["branch"] != branch_name and "origin" in st["remotes"]:
                git_cmd(root, "fetch", "origin", timeout=300)
                rc_rb, rb_sha = git_cmd(root, "rev-parse", "--verify", "refs/remotes/origin/%s^{commit}" % st["branch"])
                if rc_rb == 0 and rb_sha.strip():
                    rc_mg, m_out = git_cmd(root, "merge", "--no-edit", rb_sha.strip(), timeout=300)
                    out["syncRemoteMerge"] = {"mergedRef": "origin/" + st["branch"], "rc": rc_mg, "outputTail": m_out[-800:]}
                    if rc_mg != 0:
                        out.update({"ok": False, "phase": "sync-remote", "conflictedFiles": conflicted_files(root), "branch": branch_name})
                        out["nextSteps"] = [
                            "这是合并你自己的远端业务代码（origin/%s）产生的冲突，先解决并 git add 后执行 git commit（或 git merge --continue）" % st["branch"],
                            "完成后再重新执行本脚本（已在新分支上，可加相同参数），或手动继续后续底座合并",
                        ]
                        emit(out, as_json=True)
                        return 2
        elif args.init_git:
            # 先建最小 .gitignore 防 node_modules 进基线提交
            gi = root / ".gitignore"
            if not gi.is_file():
                gi.write_text("node_modules/\ndist/\n.taybct/\n", encoding="utf-8")
            rc, init_out = run_proc(["git", "init"], cwd=root, timeout=60)
            if rc != 0:
                raise RuntimeError("git init 失败: %s" % init_out)
            run_proc(["git", "add", "-A"], cwd=root, timeout=300)
            rc_c, c_out = run_proc(["git", "-c", "user.name=taybct-upgrader", "-c", "user.email=upgrader@local", "commit", "--allow-empty", "-m", "chore: 前端升级前基线快照"], cwd=root, timeout=300)
            if rc_c != 0:
                raise RuntimeError("基线 commit 失败: %s" % c_out)
            run_proc(["git", "checkout", "-b", branch_name], cwd=root, timeout=60)
            st = local_git_state(root)
            created_branch = True

        out["branch"] = st["branch"] if not created_branch else branch_name
        if created_branch:
            out["branch"] = branch_name
        out["createdBranch"] = created_branch

        # git-merge 可用性在写盘前最终确认
        actual_mode = planned_mode
        if actual_mode == "git-merge" and st["isRepo"]:
            remote_name, f_rc, f_out = fetch_upstream_to_local(root, cfg, args.token, args.username)
            out["upstreamRemote"] = {"name": remote_name, "fetchRc": f_rc, "outputTail": f_out if f_rc != 0 else ""}
            if f_rc != 0:
                raise RuntimeError("从上游仓库拉取 tag/分支失败（rc=%s）：%s" % (f_rc, f_out))
            rc_mb, _ = git_cmd(root, "merge-base", "HEAD", target_sha)
            has_common = rc_mb == 0
            if not has_common:
                if args.mode == "git-merge":
                    raise RuntimeError("fetch 后确认本地与目标 %s 无共同祖先，无法 git merge；请改用 --mode three-way（可带 --base）" % target_label)
                actual_mode = "three-way"
                out["mode"] = actual_mode
                out["modeReason"] = "fetch 后确认无共同 git 祖先，自动回退到快照三方合并"

        code_conflicts = []
        lockfiles_resolved = []
        if actual_mode == "git-merge":
            rc_mh, mh_out = git_cmd(root, "rev-parse", "--verify", "MERGE_HEAD")
            merging_in_progress = (rc_mh == 0 and bool(mh_out.strip()))
            if merging_in_progress:
                if mh_out.strip() != target_sha:
                    raise RuntimeError("当前已有另一个合并处于未提交状态（MERGE_HEAD=%s），请先完成或中止该合并后再升级到新目标" % mh_out.strip()[:12])
                m_out = "Continuing existing --no-commit merge of target (MERGE_HEAD present); skipping duplicate git merge."
                out["continuedMergeInProgress"] = True
            else:
                rc_m, m_out = git_cmd(root, "merge", "--no-ff", "--no-commit", target_sha, timeout=600)
            raw_conflicts = conflicted_files(root)
            for cf in raw_conflicts:
                if is_lockfile(cf):
                    # lockfile 直接取上游版本，后续 install 再按合并后的 package.json 校准
                    git_cmd(root, "checkout", "--theirs", "--", cf)
                    git_cmd(root, "add", "--", cf)
                    lockfiles_resolved.append(cf)
                else:
                    code_conflicts.append(cf)
            out["mergeOutputTail"] = m_out[-1500:]
            out["alreadyUpToDate"] = ("Already up to date" in m_out)
            if target_kind == "tag":
                write_template_origin(root, cfg, target_kind, target_label, target_sha)
            else:
                # git-merge 到分支/commit 时也更新来源记录（保留用户已有其他字段）
                write_template_origin(root, cfg, "branch" if target_kind == "branch" else "commit", target_label, target_sha)
        else:
            # 若 base 仍未定（如前面 git-merge 回退到 three-way 且此前无 base），现场再算一次并校验置信度
            if not base_sha:
                tag_shas = []
                for line in git_run(["-C", str(cache), "tag", "--list"])[1].splitlines():
                    t = line.strip()
                    if args.type == "vue-pure-admin" and not t.startswith("taybct-"):
                        continue
                    s, _, _ = resolve_cache_ref(cache, t)
                    if s:
                        tag_shas.append(s)
                top, _ = find_best_base_commits(cache, target_sha, root, tag_shas=tag_shas, branch_scan=45, top_n=3)
                if top and top[0]["score"] >= 0.75:
                    base_sha = top[0]["commit"]
                    base_auto_candidates = top
                    out["base"] = {"sha": base_sha, "kind": "commit", "label": base_sha, "explicit": False, "autoCandidates": top}
                else:
                    out.update({"ok": False, "needsBaseConfirm": True, "error": "git-merge 回退到 three-way 时未能高置信确定基线，请显式传 --base 后重跑", "baseCandidates": top})
                    emit(out, as_json=True)
                    return 1
            work = Path(tempfile.mkdtemp(prefix="fe-tw-apply-"))
            try:
                a_dir = export_archive(cache, base_sha, work / "A")
                b_dir = export_archive(cache, target_sha, work / "B")
                cmd = [
                    sys.executable, str(SCRIPT_DIR / "three_way_apply.py"),
                    "--project-dir", str(root), "--old-dir", str(a_dir), "--new-dir", str(b_dir),
                    "--preset", "frontend", "--yes", "--json",
                ]
                if args.force_branch:
                    cmd.append("--force-branch")
                p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=600)
                try:
                    tw = json.loads(p.stdout)
                except Exception:
                    raise RuntimeError("three_way_apply 输出非 JSON: %s %s" % (p.stdout[-500:], p.stderr[-300:]))
                out["threeWayResult"] = {
                    "ok": tw.get("ok"),
                    "summary": tw.get("summary"),
                    "conflictCount": tw.get("conflictCount"),
                    "conflicts": tw.get("conflicts"),
                    "backupDir": tw.get("backupDir"),
                    "sidecarRoot": tw.get("sidecarRoot"),
                }
                if p.returncode not in (0, 2):
                    raise RuntimeError("three_way_apply 失败: %s" % (tw.get("error") or p.stderr[-300:]))
                code_conflicts = list(tw.get("conflicts") or [])
                if args.type == "gx-web-monorepo-template":
                    write_template_origin(root, cfg, target_kind, target_label, target_sha)
            finally:
                shutil.rmtree(work, ignore_errors=True)

        out["lockfilesAutoResolvedFromUpstream"] = lockfiles_resolved
        rc_lk, lk_diff = git_cmd(root, "diff", "--name-only", "HEAD", "--", "pnpm-lock.yaml", "package-lock.json", "yarn.lock")
        if rc_lk == 0 and lk_diff.strip():
            out["mergedLockfiles"] = [x for x in lk_diff.splitlines() if x.strip()]
            out["lockfilesNeedInstallRefresh"] = True
        out["codeConflicts"] = code_conflicts
        out["conflictCount"] = len(code_conflicts)
        out["uncommitted"] = True  # git merge --no-commit 或三方合并均未自动提交

        if code_conflicts:
            out["ok"] = False
            out["needsConflictResolution"] = True
            out["nextSteps"] = [
                "逐文件解决上述冲突并删除 <<<<<<< / ======= / >>>>>>> 标记（可用 git diff --name-only --diff-filter=U 核对未解决文件）",
                "冲突红线：保留 .env / .env.production 等里面的后端接口地址、代理目标、端口与用户的自定义环境变量，不要把 .npmrc 里的私有 registry token 冲掉",
                "阅读上游合并进来的 AGENTS.md / AGENT.md（若存在）与 docs/architecture.md，按新底座范式适配业务代码（gx 重点关注 packages/biz 契约工厂、@gx-web/* catalog 版本与破坏性提交）",
                "对照上方 baseToTargetDiff.breakingCommits 与 baseToTargetDiff.recentCommits 中的 BREAKING CHANGE / ! 提交逐项检查业务影响",
                "冲突全部解决后执行 git add -A（先 git status 复核，排除临时报告文件）并运行包管理器 install + 类型检查/构建；是否 git commit 由用户决定（脚本绝不擅自 commit/push）",
            ]
            emit(out, as_json=True)
            return 2

        # 无代码冲突：按需安装与构建验证
        out["verification"] = {"installOk": None, "buildOk": None, "steps": []}
        if args.install or args.build:
            out["verification"] = do_install_and_build(root, cfg, args.install, args.build, args.pnpm_version)
            if not out["verification"].get("buildOk") and out["verification"].get("buildOk") is not None:
                out["ok"] = False
                out["nextSteps"] = ["依赖安装或类型检查/构建未通过：查看 verification.steps 的 outputTail 定位真实原因并修复，修复后再验证，不要把失败说成成功"]
                emit(out, as_json=True)
                return 4

        out["nextSteps"] = [
            "复核改动（git status / git diff --cached / git diff）与业务功能，尤其是被三方合并或 git merge 改动过的页面、路由、store 与 axios 封装",
            "确认无误后由用户决定是否 git commit（git-merge 模式当前处于 merge 未提交状态，解决冲突并确认后可用 git commit 完成合并提交）",
            "是否合并回原业务分支、是否 push 到远端均由用户自行决定，本技能不擅自执行",
        ]
        emit(out, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
