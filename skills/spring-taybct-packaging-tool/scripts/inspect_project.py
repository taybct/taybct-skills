#!/usr/bin/env python3
"""只读探测 Spring Boot / TayBct 项目的构建配置、资源、文档与 Git 基线。"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

SKIP_DIRS = {
    ".git", ".gradle", ".idea", ".vscode", "node_modules", "target", "build",
    "out", ".mvn", "__pycache__", "dist", "logs", ".taybct",
}
TEXT_EXTS = {".xml", ".gradle", ".kts", ".properties", ".yml", ".yaml", ".md", ".txt", ".sh", ".bat", ".sql", ".json"}
SENSITIVE_EXTS = {".jks", ".key", ".pem", ".p12", ".pfx", ".keystore", ".crt"}


def read_text(path: Path, limit: int = 2_000_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def walk_files(root: Path, max_files: int = 20000):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            count += 1
            if count > max_files:
                return
            yield Path(dirpath) / name


def git_info(repo: Path) -> dict:
    def run(*args: str) -> str:
        try:
            r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=15)
            return r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    branch = run("branch", "--show-current")
    status = run("status", "--short")
    remotes = [line for line in run("remote").splitlines() if line]
    remotes_detail = {}
    for remote in remotes:
        remotes_detail[remote] = run("remote", "get-url", remote)
    base = infer_base_branch(repo, remotes_detail, branch)
    return {
        "is_git_repo": bool(branch or remotes),
        "branch": branch,
        "clean": status == "",
        "uncommitted_count": len(status.splitlines()) if status else 0,
        "remotes": remotes_detail,
        "base_branch": base,
    }


def infer_base_branch(repo: Path, remotes: dict, current: str) -> str:
    lower = repo.name.lower()
    if "spring-taybct-tools" in lower:
        return "dev"
    if "spring-taybct-cloud" in lower:
        return "cloud"
    if "spring-taybct-single" in lower:
        return "single"
    try:
        out = subprocess.run(["git", "branch", "-a"], cwd=repo, capture_output=True, text=True, timeout=10)
        names = [x.strip().lstrip("* ").replace("remotes/origin/", "") for x in out.stdout.splitlines()]
    except (OSError, subprocess.SubprocessError):
        names = []
    for cand in ("main", "master"):
        if cand == current or cand in names:
            return cand
    return "main"


def detect_build(repo: Path) -> dict:
    root_pom = repo / "pom.xml"
    root_gradle_groovy = repo / "build.gradle"
    root_gradle_kts = repo / "build.gradle.kts"
    root_settings_groovy = repo / "settings.gradle"
    root_settings_kts = repo / "settings.gradle.kts"

    has_maven = root_pom.exists() or any(p.name == "pom.xml" for p in walk_files(repo))
    has_gradle = any(
        p.name in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
        for p in walk_files(repo)
    )

    if has_maven and has_gradle:
        tool, note = "gradle", "检测到 Maven 与 Gradle 双构建，按规则默认使用 Gradle"
    elif has_gradle:
        tool, note = "gradle", "仅检测到 Gradle"
    elif has_maven:
        tool, note = "maven", "仅检测到 Maven"
    else:
        tool, note = "none", "未检测到 Maven/Gradle 构建文件"

    wrapper = {
        "gradle": [str(p.relative_to(repo)).replace("\\", "/") for p in
                   (repo / "gradlew", repo / "gradlew.bat") if p.exists()],
        "maven": [str(p.relative_to(repo)).replace("\\", "/") for p in
                  (repo / "mvnw", repo / "mvnw.cmd") if p.exists()],
    }

    maven_modules, gradle_modules = [], []
    gradle_boot_plugins = []
    maven_boot_plugins = []
    maven_source_plugins = []
    gradle_sources = []
    source_in_jar_configs = []
    java_versions = []
    main_classes = []

    for f in walk_files(repo):
        rel = str(f.relative_to(repo)).replace("\\", "/")
        if f.name == "pom.xml":
            txt = read_text(f)
            maven_modules += re.findall(r"<module>\s*([^<\s]+)\s*</module>", txt)
            if "spring-boot-maven-plugin" in txt:
                maven_boot_plugins.append(rel)
            if "maven-source-plugin" in txt:
                maven_source_plugins.append(rel)
            if "maven-resources-plugin" in txt and "copy-resources" in txt and "src/main/java" in txt:
                source_in_jar_configs.append(rel)
            for m in re.findall(r"<java\.version>\s*([^<\s]+)", txt):
                java_versions.append(f"{rel}: {m}")
            for m in re.findall(r"<maven\.compiler\.(?:source|target|release)>\s*([^<\s]+)", txt):
                java_versions.append(f"{rel}: {m}")
        elif f.name in ("build.gradle", "build.gradle.kts"):
            txt = read_text(f)
            if "org.springframework.boot" in txt:
                gradle_boot_plugins.append(rel)
            if "withSourcesJar" in txt or "sourcesJar" in txt:
                gradle_sources.append(rel)
            if "BOOT-INF/classes/src/main/java" in txt or ("bootJar" in txt and "src/main/java" in txt):
                source_in_jar_configs.append(rel)
            for m in re.findall(r"(?:JavaLanguageVersion\.of\(|sourceCompatibility\s*=\s*|languageVersion\s*=\s*)(?:JavaLanguageVersion\.of\()?['\"]?(1[78]|21|22|23|11|8)", txt):
                java_versions.append(f"{rel}: {m}")
        elif f.name in ("settings.gradle", "settings.gradle.kts"):
            txt = read_text(f)
            gradle_modules += re.findall(r"include\s+['\"]([^'\"]+)['\"]", txt)
        elif f.name.endswith(".java") and "SpringBootApplication" in read_text(f, 200_000):
            main_classes.append(rel)

    return {
        "tool": tool,
        "note": note,
        "has_maven": has_maven,
        "has_gradle": has_gradle,
        "root_pom": root_pom.exists(),
        "root_gradle": root_gradle_groovy.exists() or root_gradle_kts.exists(),
        "wrapper": wrapper,
        "maven_modules": sorted(set(maven_modules)),
        "gradle_modules": sorted(set(gradle_modules)),
        "maven_boot_plugins": sorted(set(maven_boot_plugins)),
        "gradle_boot_plugins": sorted(set(gradle_boot_plugins)),
        "maven_source_plugins": sorted(set(maven_source_plugins)),
        "gradle_sources": sorted(set(gradle_sources)),
        "springboot_main_classes": sorted(set(main_classes)),
        "java_version_hints": java_versions[:30],
        "packaging_config_present": bool(maven_boot_plugins or gradle_boot_plugins),
        "sources_config_present": bool(maven_source_plugins or gradle_sources),
        "sources_jar_config_present": bool(maven_source_plugins or gradle_sources),
        "source_in_jar_configs": sorted(set(source_in_jar_configs)),
        "source_in_jar_config_present": bool(source_in_jar_configs),
    }


def detect_resources(repo: Path) -> dict:
    res_dirs, ext_counter, sensitive, notable = [], Counter(), [], []
    for f in walk_files(repo):
        rel = str(f.relative_to(repo)).replace("\\", "/")
        parts = Path(rel).parts
        if "src" in parts and "resources" in parts:
            i = parts.index("resources")
            res_root = "/".join(parts[: i + 1])
            if res_root not in res_dirs:
                res_dirs.append(res_root)
            ext = f.suffix.lower() or "(无扩展名)"
            ext_counter[ext] += 1
            if ext in SENSITIVE_EXTS:
                sensitive.append({"path": rel, "size": f.stat().st_size})
            if ext in {".md", ".txt", ".sql", ".bak", ".log", ".csv", ".xlsx", ".pem", ".p12"}:
                notable.append({"path": rel, "ext": ext, "size": f.stat().st_size})
    return {
        "resource_dirs": sorted(res_dirs),
        "file_count": sum(ext_counter.values()),
        "extension_counts": dict(ext_counter.most_common()),
        "sensitive_files": sensitive[:50],
        "candidate_exclude_files": notable[:80],
    }


def detect_docs(repo: Path) -> dict:
    readmes, docs, docker_files, compose_files, run_scripts, ini_files = [], [], [], [], [], []
    for f in walk_files(repo):
        rel = str(f.relative_to(repo)).replace("\\", "/")
        name = f.name
        low = rel.lower()
        if re.match(r"^readme(\.|$|_)", name, re.I):
            readmes.append(rel)
        elif low.startswith("docs/") and f.suffix.lower() in TEXT_EXTS:
            docs.append(rel)
        elif name == "Dockerfile" or name.startswith("Dockerfile."):
            docker_files.append(rel)
        elif name.startswith("docker-compose") and f.suffix.lower() in {".yml", ".yaml"}:
            compose_files.append(rel)
        elif re.match(r"^run(-[\w-]+)?\.(sh|bat|cmd)$", name, re.I):
            run_scripts.append(rel)
        elif low.startswith("_ini/"):
            ini_files.append(rel)
    return {
        "readmes": sorted(readmes),
        "docs": sorted(docs)[:60],
        "dockerfiles": sorted(docker_files),
        "docker_compose": sorted(compose_files),
        "run_scripts": sorted(run_scripts),
        "ini_configs": sorted(ini_files)[:60],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, help="项目绝对路径")
    ap.add_argument("--out", help="JSON 报告输出路径")
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: 项目目录不存在: {repo}", file=sys.stderr)
        return 2

    report = {
        "repo": str(repo),
        "repo_name": repo.name,
        "build": detect_build(repo),
        "resources": detect_resources(repo),
        "docs": detect_docs(repo),
        "git": git_info(repo),
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
