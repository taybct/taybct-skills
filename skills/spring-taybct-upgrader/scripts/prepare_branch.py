#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""升级前分支准备：新建本地升级分支、同步远端基线、配置框架 upstream 并 fetch tags。

红线：
- 默认 dry-run，只输出计划；加 --yes 才真正执行。
- 工作区有未提交变更时默认拒绝（除非用户明确同意 --allow-dirty）。
- 不 push、不删分支、不强推、不 reset --hard。
- 对非 git 的 archetype 项目，需显式 --init-git 才会初始化仓库并提交基线。

用法:
  python prepare_branch.py --dir D:/proj --to 3.5.7 --mode git-tag --yes --json
  python prepare_branch.py --dir D:/arch-proj --to 3.5.7 --mode work --init-git --yes --json
"""
import argparse
import json
import os
from pathlib import Path

from upg_common import (
    emit, git_cmd, load_project_cfg, run_capture, setup_stdio,
)


def get_branch(root):
    rc, out = git_cmd(root, "rev-parse", "--abbrev-ref", "HEAD")
    return out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else ""


def get_dirty(root):
    _, out = git_cmd(root, "status", "--porcelain")
    return [ln for ln in out.splitlines() if ln.strip()]


def detect_framework_remote(root, project_id):
    cfg = load_project_cfg(project_id)
    repo_key = "spring-taybct-%s" % project_id
    _, out = git_cmd(root, "remote", "-v")
    remotes = {}
    for ln in out.splitlines():
        p = ln.split()
        if len(p) >= 2:
            remotes[p[0]] = p[1]
    for name, url in remotes.items():
        low = url.lower()
        if repo_key in low:
            return name, remotes, False
    for name, url in remotes.items():
        if "taybct/spring-taybct" in low and name not in ("origin", "origin-cloud"):
            return name, remotes, False
    return "", remotes, True


def ensure_git_identity(root, executed):
    _, name = git_cmd(root, "config", "user.name")
    _, email = git_cmd(root, "config", "user.email")
    if not name.strip():
        git_cmd(root, "config", "user.name", "taybct-upgrader")
        executed.append("设置本地 git user.name=taybct-upgrader（仅当前仓库）")
    if not email.strip():
        git_cmd(root, "config", "user.email", "taybct-upgrader@local")
        executed.append("设置本地 git user.email=taybct-upgrader@local（仅当前仓库）")


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="升级前新建本地分支并准备框架更新源（默认 dry-run）")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--to", required=True, help="目标框架版本（如 3.5.7），用于分支命名与 git tag 校验")
    ap.add_argument("--from", dest="from_ver", default="", help="当前框架版本（省略则尝试从 pom 读取）")
    ap.add_argument("--project", choices=("cloud", "single"), help="项目类型（mode=git-tag 时必需或从远端推断）")
    ap.add_argument("--mode", choices=("auto", "git-tag", "work"), default="auto",
                    help="git-tag：检出/合并上游 tag；work：仅建升级分支（用于 archetype 三方合并或手工迁移）")
    ap.add_argument("--branch-name", help="自定义升级分支名（默认 chore/upgrade-taybct-<from>-to-<to>）")
    ap.add_argument("--init-git", action="store_true", help="目录非 git 仓库时先 git init 并提交基线 commit")
    ap.add_argument("--sync-remote", action="store_true", help="建分支前先 fetch 并合并当前分支对应的远端最新代码（遵循基线同步规约）")
    ap.add_argument("--allow-dirty", action="store_true", help="允许携带未提交变更（需用户明确同意）")
    ap.add_argument("--reuse-branch", action="store_true", help="升级分支已存在时切换到该分支继续（需确认其中内容）")
    ap.add_argument("--merge-tag", action="store_true", help="仅 mode=git-tag：建分支后执行 git merge --no-ff --no-commit <tag>（留待统一验证后再提交）")
    ap.add_argument("--yes", action="store_true", help="真正执行（默认只输出计划）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    root = Path(args.dir).expanduser().resolve()
    out = {"ok": False, "applied": args.yes, "dir": str(root), "stepsPlanned": [], "stepsExecuted": [],
           "warnings": [], "errors": [], "branch": "", "baseBranch": "", "frameworkRemote": "",
           "tag": args.to, "mergeConflicts": []}

    try:
        if not root.is_dir():
            raise RuntimeError("项目目录不存在: %s" % root)
        if run_capture(["git", "--version"])[0] != 0:
            raise RuntimeError("未找到 git 命令")

        has_git = (root / ".git").exists()
        from_ver = args.from_ver
        if not from_ver:
            try:
                from upg_common import parse_pom_info
                from_ver = parse_pom_info(root / "pom.xml")["springTaybctToolsVersion"] or "unknown"
            except Exception:
                from_ver = "unknown"

        branch_name = args.branch_name or ("chore/upgrade-taybct-%s-to-%s" % (from_ver, args.to))
        # git 分支名不允许某些字符，做安全替换
        branch_name = branch_name.replace("..", ".").replace(" ", "-")

        mode = args.mode
        project_id = args.project
        if mode == "auto":
            mode = "git-tag" if has_git and project_id else "work"
        if mode == "git-tag" and not project_id:
            raise RuntimeError("mode=git-tag 必须显式指定 --project cloud|single（防止误判合并到错误的仓库）")
        out["mode"] = mode
        out["branch"] = branch_name

        # 纯计划预演（非 git 目录时也能完整给出计划）
        if not has_git:
            if not args.init_git:
                raise RuntimeError("目录不是 git 仓库（%s）。为保证可回滚与分支隔离，建议加 --init-git 初始化并提交基线（或先由用户手工 git init）。" % root)
            out["stepsPlanned"].append("git init（初始化仓库）")
            out["stepsPlanned"].append("git add -A && git commit -m 'chore: baseline before taybct upgrade'（基线提交）")

        if has_git:
            base_branch = get_branch(root) or "HEAD(detached)"
            out["baseBranch"] = base_branch
            dirty = get_dirty(root)
            if dirty and not args.allow_dirty and not args.init_git:
                raise RuntimeError("工作区存在 %d 个未提交变更（如 %s）。请先让用户提交或 stash，或在用户明确同意后加 --allow-dirty。" % (len(dirty), dirty[:3]))

            if args.sync_remote:
                out["stepsPlanned"].append("git fetch + 合并当前分支远端跟踪分支最新代码（--sync-remote）")
            if mode == "git-tag":
                out["stepsPlanned"].append("确认框架 upstream remote 并 git fetch <upstream> --tags")
            out["stepsPlanned"].append("git checkout -b %s" % branch_name)
            if args.merge_tag and mode == "git-tag":
                out["stepsPlanned"].append("git merge --no-ff --no-commit %s（不自动提交，便于统一处理后提交）" % args.to)

        if not args.yes:
            out["ok"] = True
            emit(out, as_json=True)
            return 0

        executed = out["stepsExecuted"]
        if not has_git:
            rc, txt = run_capture(["git", "init"], cwd=root)
            if rc != 0:
                raise RuntimeError("git init 失败: " + txt)
            executed.append("git init")
            ensure_git_identity(root, executed)
            rc, txt = git_cmd(root, "add", "-A")
            if rc != 0:
                raise RuntimeError("git add 失败: " + txt)
            rc, txt = git_cmd(root, "commit", "-m", "chore: baseline before taybct upgrade")
            if rc != 0 and "nothing to commit" not in txt:
                raise RuntimeError("基线提交失败: " + txt)
            executed.append("git 基线提交")

        base_branch = get_branch(root) or "HEAD"
        out["baseBranch"] = base_branch
        ensure_git_identity(root, executed)

        if get_dirty(root) and not args.allow_dirty:
            # init-git 新建后若仍脏（如 gitignore 未覆盖），提醒但继续建分支通常安全；这里仍按红线拦截
            dirty = get_dirty(root)
            if len(dirty) > 0:
                raise RuntimeError("工作区仍有未提交变更（%s），请先处理或加 --allow-dirty。" % dirty[:5])

        if args.sync_remote:
            if get_branch(root) == "HEAD":
                raise RuntimeError("当前为 detached HEAD，无法合并分支远端跟踪分支；请去掉 --sync-remote 或先切到基线分支。")
            _, u = git_cmd(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
            tracking = u.strip()
            if tracking and "fatal" not in tracking.lower():
                remote_name = tracking.split("/")[0]
                rc, txt = git_cmd(root, "fetch", remote_name, "--prune", timeout=180)
                if rc != 0:
                    raise RuntimeError("git fetch %s 失败: %s" % (remote_name, txt[-400:]))
                rc, txt = git_cmd(root, "merge", "--no-edit", tracking, timeout=120)
                if rc != 0:
                    git_cmd(root, "merge", "--abort")
                    raise RuntimeError("合并远端最新基线 %s 存在冲突，已自动 merge --abort。请先让用户手工合并远端代码再升级。" % tracking)
                executed.append("合并远端基线 %s 完成" % tracking)
            else:
                out["warnings"].append("当前分支无远端跟踪分支，跳过远端基线合并。")

        fw_remote = ""
        if mode == "git-tag":
            cfg = load_project_cfg(project_id)
            found, remotes, need_add = detect_framework_remote(root, project_id)
            fw_remote = found
            if need_add:
                preferred = "upstream" if "upstream" not in remotes else "taybct-upstream"
                rc, txt = git_cmd(root, "remote", "add", preferred, cfg["git"]["url"])
                if rc != 0:
                    raise RuntimeError("添加框架远端 %s 失败: %s" % (preferred, txt))
                fw_remote = preferred
                executed.append("git remote add %s %s" % (preferred, cfg["git"]["url"]))
            rc, txt = git_cmd(root, "fetch", fw_remote, "--tags", "--prune", timeout=300)
            if rc != 0:
                raise RuntimeError("git fetch %s --tags 失败: %s" % (fw_remote, txt[-500:]))
            executed.append("git fetch %s --tags" % fw_remote)
            rc, _ = git_cmd(root, "rev-parse", "-q", "--verify", "refs/tags/%s" % args.to)
            if rc != 0:
                raise RuntimeError("远端 tag 中不存在目标版本 tag: %s（git 发版镜像并非每次发版都有同名 tag，可换用 archetype 三方合并流程）" % args.to)
            out["frameworkRemote"] = fw_remote

        # 创建或复用升级分支
        rc, _ = git_cmd(root, "rev-parse", "--verify", "refs/heads/%s" % branch_name)
        branch_exists = rc == 0
        if branch_exists and not args.reuse_branch:
            raise RuntimeError("本地分支 %s 已存在：请换 --branch-name，或确认后加 --reuse-branch。" % branch_name)
        if branch_exists:
            rc, txt = git_cmd(root, "checkout", branch_name)
        else:
            rc, txt = git_cmd(root, "checkout", "-b", branch_name)
        if rc != 0:
            raise RuntimeError("创建/切换升级分支失败: " + txt)
        executed.append("git checkout %s %s" % ("-" if branch_exists else "-b", branch_name))
        out["currentBranch"] = get_branch(root)

        if args.merge_tag:
            if mode != "git-tag":
                raise RuntimeError("--merge-tag 仅支持 mode=git-tag")
            rc, txt = git_cmd(root, "merge", "--no-ff", "--no-commit", args.to, timeout=180)
            executed.append("git merge --no-ff --no-commit %s（rc=%d）" % (args.to, rc))
            _, un = git_cmd(root, "diff", "--name-only", "--diff-filter=U")
            conflicts = [x for x in un.splitlines() if x.strip()]
            out["mergeConflicts"] = conflicts
            out["mergeOutput"] = txt[-2000:]
            if conflicts or rc != 0:
                out["ok"] = False
                out["needsConflictResolution"] = True
                out["note"] = "合并已停留在工作区（未 commit）。解决冲突文件并 git add 后，不要立即 commit，先继续执行 taybct.py upgrade 与验证。"
                emit(out, as_json=True)
                return 2

        out["ok"] = True
        out["nextSteps"] = [
            "在升级分支 %s 上执行后续合并/迁移（git status 可随时审阅未提交改动）" % branch_name,
            "完成后如需回滚：git checkout -- . 并切回原分支（仅未提交改动）",
        ]
        emit(out, as_json=True)
        return 0
    except Exception as exc:
        out["errors"].append(str(exc))
        emit(out, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
