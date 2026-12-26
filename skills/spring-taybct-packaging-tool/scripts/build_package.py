#!/usr/bin/env python3
"""执行 Gradle(默认优先) / Maven 打包，按需清理 *-sources.jar 并交付可执行 jar。"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SKIP_DIRS = {".git", ".gradle", ".mvn", "node_modules", ".idea", ".taybct"}
WINDOWS = os.name == "nt"


def run_cmd(args: list[str], cwd: Path, timeout: int = 1800) -> tuple[int, str]:
    if WINDOWS:
        line = subprocess.list2cmdline(args)
        proc = subprocess.run(["cmd", "/c", line], cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    else:
        proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return proc.returncode, output.strip()


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def find_jars(repo: Path) -> list[Path]:
    jars: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        parts = Path(dirpath).parts
        if "target" in parts or "build" in parts or "libs" in parts:
            for name in filenames:
                if name.endswith(".jar"):
                    jars.append(Path(dirpath) / name)
    return sorted(jars, key=lambda p: p.stat().st_mtime)


def classify(path: Path) -> str:
    name = path.name.lower()
    if name.endswith("-sources.jar"):
        return "sources"
    if name.endswith("-javadoc.jar"):
        return "javadoc"
    if name.endswith("-plain.jar"):
        return "plain"
    return "main"


def find_sources_jars(repo: Path, out: Path) -> list[Path]:
    """仅扫描构建目录与交付目录中的 *-sources.jar。"""
    found: set[Path] = set()
    for p in find_jars(repo):
        if classify(p) == "sources":
            found.add(p)
    if out.is_dir():
        for p in out.glob("*-sources.jar"):
            if p.is_file():
                found.add(p)
    return sorted(found, key=lambda p: str(p))


def remove_sources_jars(paths: list[Path], dry_run: bool = False) -> list[str]:
    handled: list[str] = []
    for p in paths:
        handled.append(str(p))
        if dry_run:
            continue
        try:
            p.unlink()
        except OSError as exc:
            print(f"WARN: 无法删除 {p}: {exc}", file=sys.stderr)
    return handled


def check_config(repo: Path, tool: str, sources_jar: bool, excludes: list[str]) -> list[dict]:
    issues: list[dict] = []
    files = [p for p in repo.rglob("*") if p.is_file() and p.name in
             ("pom.xml", "build.gradle", "build.gradle.kts") and not any(s in p.parts for s in SKIP_DIRS)]
    texts = {str(p.relative_to(repo)).replace("\\", "/"): read_text(p) for p in files}

    if tool == "gradle":
        boot = [r for r, t in texts.items() if ("build.gradle" in r or "build.gradle.kts" in r)
                and "org.springframework.boot" in t]
        if not boot:
            issues.append({"code": "need_config", "detail": "缺少 Gradle org.springframework.boot 插件配置",
                           "fix": "参考 references/build-config.md §4 补齐 bootJar 配置（先新建本地分支）"})
        if sources_jar and not any("withSourcesJar" in t or "sourcesJar" in t for r, t in texts.items()
                                   if "build.gradle" in r or "build.gradle.kts" in r):
            issues.append({"code": "need_config", "detail": "Gradle 未配置 sourcesJar / withSourcesJar",
                           "fix": "在 java 块添加 withSourcesJar()（先新建本地分支）"})
        if excludes:
            gradle_texts = [t for r, t in texts.items() if "build.gradle" in r or "build.gradle.kts" in r]
            missing = [e for e in excludes if not any(f"exclude" in t and (e in t or f"*.{e}" in t) for t in gradle_texts)]
            if missing:
                issues.append({"code": "need_config", "detail": f"Gradle 资源配置未包含排除规则: {missing}",
                               "fix": "在 processResources 中添加 exclude（先新建本地分支）"})
    elif tool == "maven":
        boot = [r for r, t in texts.items() if "pom.xml" in r and "spring-boot-maven-plugin" in t]
        if not boot:
            issues.append({"code": "need_config", "detail": "缺少 spring-boot-maven-plugin 配置",
                           "fix": "参考 references/build-config.md §5 补齐 repackage 配置（先新建本地分支）"})
        if sources_jar and not any("maven-source-plugin" in t for r, t in texts.items() if "pom.xml" in r):
            issues.append({"code": "need_config", "detail": "Maven 未配置 maven-source-plugin",
                           "fix": "添加 maven-source-plugin 的 jar-no-fork（先新建本地分支）"})
        if excludes:
            pom_texts = [t for r, t in texts.items() if "pom.xml" in r]
            missing = [e for e in excludes if not any("<excludes>" in t and (f"*.{e}" in t or e in t) for t in pom_texts)]
            if missing:
                issues.append({"code": "need_config", "detail": f"Maven 资源配置未包含排除规则: {missing}",
                               "fix": "在 <resources><excludes> 中添加（先新建本地分支）"})
    return issues


def resolve_tool(repo: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    has_gradle = any(p.name in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
                     for p in repo.rglob("*") if p.is_file() and not any(s in p.parts for s in SKIP_DIRS))
    has_maven = any(p.name == "pom.xml" for p in repo.rglob("*")
                    if p.is_file() and not any(s in p.parts for s in SKIP_DIRS))
    if has_gradle:
        return "gradle"
    if has_maven:
        return "maven"
    return "none"


def build_command(repo: Path, tool: str, sources_jar: bool, offline: bool) -> list[str]:
    if tool == "gradle":
        if WINDOWS and (repo / "gradlew.bat").exists():
            exe = [str(repo / "gradlew.bat")]
        elif (repo / "gradlew").exists():
            exe = [str(repo / "gradlew")]
        else:
            exe = ["gradle"]
        args = exe + ["clean", "bootJar"]
        if sources_jar:
            args.append("sourcesJar")
        if offline:
            args.append("--offline")
        return args
    exe = [str(repo / "mvnw.cmd" if WINDOWS else "mvnw")] if (repo / ("mvnw.cmd" if WINDOWS else "mvnw")).exists() else ["mvn"]
    args = exe + ["-B", "clean", "package", "-DskipTests"]
    if offline:
        args.append("-o")
    return args


def collect_artifacts(repo: Path, out: Path, sources_jar: bool, since: float | None) -> tuple[list[dict], int]:
    jars = find_jars(repo)
    if since is not None:
        recent = [p for p in jars if p.stat().st_mtime >= since]
        if recent:
            jars = recent
    main_count = sum(1 for p in jars if classify(p) == "main")
    picked = [p for p in jars if classify(p) in ("main", "sources") and (sources_jar or classify(p) == "main")]
    artifacts: list[dict] = []
    for p in picked:
        module = p.parent.parent.name if p.parent.name in ("libs", "target") else p.parent.name
        dest = out / p.name
        if dest.exists():
            dest = out / f"{module}-{p.name}"
        shutil.copy2(p, dest)
        artifacts.append({
            "kind": classify(p),
            "module": module,
            "name": p.name,
            "built_path": str(p),
            "delivered_path": str(dest),
            "size_bytes": dest.stat().st_size,
        })
    return artifacts, main_count


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, help="项目绝对路径")
    ap.add_argument("--tool", choices=["auto", "gradle", "maven"], default="gradle",
                    help="auto 也按 Gradle 优先；默认 gradle")
    ap.add_argument("--sources-jar", "--sources", dest="sources_jar", choices=["yes", "no"], default="no",
                    help="是否生成并交付 *-sources.jar；默认 no，且会删除已生成的 *-sources.jar")
    ap.add_argument("--exclude", default="", help="逗号分隔的资源排除扩展名或 glob，如 md,txt,**/application-local.yml")
    ap.add_argument("--out", required=True, help="产物交付目录")
    ap.add_argument("--json-out", help="JSON 报告输出路径")
    ap.add_argument("--offline", action="store_true", help="离线构建")
    ap.add_argument("--collect-only", action="store_true", help="跳过构建，只清理源码包并收集现有产物")
    ap.add_argument("--dry-run", action="store_true", help="只检查配置并打印命令/将删除的源码包，不执行构建或删除")
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: 项目目录不存在: {repo}", file=sys.stderr)
        return 2

    tool = resolve_tool(repo, args.tool)
    sources_jar = args.sources_jar == "yes"
    excludes = [x.strip() for x in args.exclude.split(",") if x.strip()]
    out = Path(args.out).expanduser().resolve()

    result = {
        "repo": str(repo), "tool": tool, "sources_jar": sources_jar, "excludes": excludes,
        "status": "ok", "command": [], "issues": [], "artifacts": [], "log_tail": "",
        "removed_sources_jars": [], "would_remove_sources_jars": [],
    }
    if tool == "none":
        result["status"] = "need_config"
        result["issues"].append({"code": "need_config", "detail": "未找到 Maven/Gradle 构建文件"})
    elif not args.collect_only:
        result["issues"] = check_config(repo, tool, sources_jar, excludes)
        cmd = build_command(repo, tool, sources_jar, args.offline)
        result["command"] = cmd
        if args.dry_run:
            result["status"] = "dry_run"
        elif result["issues"]:
            result["status"] = "need_config"

    # 清理逻辑不依赖构建是否执行：用户不需要 *-sources.jar 时始终清理
    if not sources_jar:
        pending = find_sources_jars(repo, out)
        if args.dry_run:
            result["would_remove_sources_jars"] = remove_sources_jars(pending, dry_run=True)
        else:
            result["removed_sources_jars"] = remove_sources_jars(pending)

    if result["status"] == "ok":
        out.mkdir(parents=True, exist_ok=True)
        since = None
        if not args.collect_only:
            since = time.time() - 1
            code, log = run_cmd(cmd, repo)
            result["log_tail"] = "\n".join(log.splitlines()[-60:])
            if code != 0:
                result["status"] = "build_failed"
                result["exit_code"] = code
            elif not sources_jar:
                # 构建可能新生成 *-sources.jar（如项目配置了 withSourcesJar），构建后立即删除
                result["removed_sources_jars"] += [
                    p for p in remove_sources_jars(find_sources_jars(repo, out))
                    if p not in result["removed_sources_jars"]
                ]
        if result["status"] == "ok":
            result["artifacts"], main_count = collect_artifacts(repo, out, sources_jar, since)
            if main_count == 0:
                result["status"] = "no_main_jar"

    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json_out:
        p = Path(args.json_out).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(text)
    return 0 if result["status"] in ("ok", "dry_run") else 1


if __name__ == "__main__":
    raise SystemExit(main())
