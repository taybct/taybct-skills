#!/usr/bin/env python3
"""Safe Git branch-flow helper for JavaDoc fixes.

Enforces the baseline branch mapping and the "new branch before any edit,
sync remote baseline, then merge back" workflow. Commands are dry-run by
default; pass --apply to execute them.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

BASELINE_MAP = {
    "spring-taybct-tools": "dev",
    "spring-taybct-cloud": "cloud",
    "spring-taybct-single": "single",
}
DEFAULT_FIX_BRANCH = "fix/javadoc-docs"
MERGE_MESSAGE = "docs(javadoc): fix javadoc generation issues"


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({proc.returncode}): "
            + proc.stdout.decode("utf-8", "replace").strip()
            + proc.stderr.decode("utf-8", "replace").strip()
        )
    return proc


def out(proc: subprocess.CompletedProcess) -> str:
    return proc.stdout.decode("utf-8", "replace").strip()


def branches(repo: Path) -> list[str]:
    return [b.strip().lstrip("* ") for b in out(git(repo, "branch", "--format=%(refname:short)")).splitlines()]


def current_branch(repo: Path) -> str:
    return out(git(repo, "branch", "--show-current"))


def status_lines(repo: Path) -> list[str]:
    return [l for l in out(git(repo, "status", "--short")).splitlines() if l.strip()]


def infer_base(repo: Path, explicit: str | None) -> str | None:
    if explicit:
        return explicit
    name = repo.name
    if name in BASELINE_MAP:
        return BASELINE_MAP[name]
    local = set(branches(repo))
    for cand in ("main", "master"):
        if cand in local:
            return cand
    remotes = out(git(repo, "remote")).splitlines()
    for remote in remotes:
        for cand in ("main", "master"):
            r = git(repo, "rev-parse", "--verify", f"refs/remotes/{remote}/{cand}", check=False)
            if r.returncode == 0:
                return cand
    return None


def choose_fix_branch(repo: Path, requested: str | None) -> str:
    if requested:
        if requested == current_branch(repo):
            raise RuntimeError("Fix branch must differ from the baseline/current branch.")
        return requested
    local = set(branches(repo))
    cand = DEFAULT_FIX_BRANCH
    idx = 2
    while cand in local:
        cand = f"{DEFAULT_FIX_BRANCH}-{idx}"
        idx += 1
    return cand


def run_cmd(repo: Path, cmd: list[str], apply: bool) -> int:
    print("$ " + subprocess.list2cmdline(cmd))
    if not apply:
        return 0
    proc = subprocess.run(cmd, cwd=str(repo), check=False)
    if proc.returncode != 0:
        print(f"[FAILED] exit={proc.returncode}; resolve conflicts manually if present.", file=sys.stderr)
    return proc.returncode


def require_clean(repo: Path, allow_dirty: bool) -> None:
    dirty = status_lines(repo)
    if dirty and not allow_dirty:
        print("[BLOCKED] Working tree has uncommitted changes:", file=sys.stderr)
        for line in dirty[:20]:
            print("  " + line, file=sys.stderr)
        print("Commit/stash unrelated changes or pass --allow-dirty explicitly.", file=sys.stderr)
        sys.exit(3)


def cmd_status(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base = infer_base(repo, args.base)
    remotes = out(git(repo, "remote")).splitlines()
    cur = current_branch(repo)
    dirty = status_lines(repo)
    info = {
        "repo": str(repo),
        "current_branch": cur,
        "baseline_branch": base,
        "clean": not dirty,
        "dirty_count": len(dirty),
        "untracked": [l[3:] for l in dirty if l.startswith("?? ")],
        "remotes": remotes,
        "fix_branch_exists": DEFAULT_FIX_BRANCH in branches(repo),
        "branches": branches(repo),
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base = infer_base(repo, args.base)
    if not base:
        raise RuntimeError("Cannot infer baseline branch; pass --base explicitly.")
    if base not in branches(repo):
        raise RuntimeError(f"Baseline branch '{base}' does not exist locally.")
    cur = current_branch(repo)
    if cur != base:
        raise RuntimeError(f"Current branch is '{cur}', expected baseline '{base}'. Checkout baseline first.")
    require_clean(repo, args.allow_dirty)
    fix = choose_fix_branch(repo, args.branch)
    print(f"[INFO] Baseline={base}, fix branch={fix}, apply={args.apply}")
    if args.apply:
        git(repo, "checkout", base)
    return run_cmd(repo, ["git", "-C", str(repo), "checkout", "-b", fix, base], args.apply)


def cmd_sync(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base = infer_base(repo, args.base)
    if not base:
        raise RuntimeError("Cannot infer baseline branch; pass --base explicitly.")
    cur = current_branch(repo)
    if cur == base:
        raise RuntimeError("Run sync from the fix branch, not directly on the baseline branch.")
    require_clean(repo, args.allow_dirty)
    remote = args.remote
    print(f"[INFO] Fix branch={cur}, remote baseline={remote}/{base}, apply={args.apply}")
    rc = run_cmd(repo, ["git", "-C", str(repo), "fetch", remote, base], args.apply)
    if rc != 0:
        return rc
    strategy = ["rebase", f"{remote}/{base}"] if args.rebase else ["merge", f"{remote}/{base}", "--no-edit"]
    rc = run_cmd(repo, ["git", "-C", str(repo), *strategy], args.apply)
    if rc != 0 and args.apply:
        conflicted = [l[3:] for l in status_lines(repo) if l.startswith("UU ") or l.startswith("AA ")]
        print("[CONFLICT] Files:", ", ".join(conflicted) or "(see git status)", file=sys.stderr)
        print("Resolve conflicts manually, re-run JavaDoc check, then continue with 'finish'.", file=sys.stderr)
    return rc


def cmd_finish(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base = infer_base(repo, args.base)
    if not base:
        raise RuntimeError("Cannot infer baseline branch; pass --base explicitly.")
    fix = args.branch or current_branch(repo)
    if fix == base:
        raise RuntimeError("Specify the fix branch to merge back (--branch <fix>).")
    require_clean(repo, args.allow_dirty)
    print(f"[INFO] Merge {fix} -> {base}, apply={args.apply}")
    rc = run_cmd(repo, ["git", "-C", str(repo), "checkout", base], args.apply)
    if rc != 0:
        return rc
    rc = run_cmd(repo, ["git", "-C", str(repo), "merge", "--no-ff", fix, "-m", args.message], args.apply)
    if rc != 0 and args.apply:
        conflicted = [l[3:] for l in status_lines(repo) if l.startswith("UU ") or l.startswith("AA ")]
        print("[CONFLICT] Files:", ", ".join(conflicted) or "(see git status)", file=sys.stderr)
        print("Resolve conflicts manually and re-run JavaDoc check on baseline.", file=sys.stderr)
    return rc


def main() -> int:
    parser = argparse.ArgumentParser(description="Git branch flow for JavaDoc fixes (dry-run by default).")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="Repository root")
    common.add_argument("--base", help="Baseline branch override")
    common.add_argument("--apply", action="store_true", help="Actually execute git commands")
    common.add_argument("--allow-dirty", action="store_true", help="Allow uncommitted changes")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", parents=[common], help="Show branch/working tree status and inferred baseline")

    p_start = sub.add_parser("start", parents=[common], help="Create local fix branch from baseline")
    p_start.add_argument("--branch", help="Fix branch name (default: fix/javadoc-docs[-N])")

    p_sync = sub.add_parser("sync", parents=[common], help="Fetch and merge remote baseline into fix branch")
    p_sync.add_argument("--remote", default="origin")
    p_sync.add_argument("--rebase", action="store_true", help="Rebase instead of merge")

    p_finish = sub.add_parser("finish", parents=[common], help="Checkout baseline and merge fix branch back")
    p_finish.add_argument("--branch", help="Fix branch name (default: current branch)")
    p_finish.add_argument("--message", default=MERGE_MESSAGE)

    args = parser.parse_args()
    handlers = {"status": cmd_status, "start": cmd_start, "sync": cmd_sync, "finish": cmd_finish}
    try:
        return handlers[args.command](args)
    except RuntimeError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
