#!/usr/bin/env python3
"""按项目注册表创建 spring-taybct 项目：Gitee 克隆（保留更新源）或 Maven archetype 生成。

用法:
  python create_project.py --project cloud --mode git --dir D:/dev/projects/my-cloud
  python create_project.py --project single --mode archetype --dir D:/dev/projects/my-single \
      --group-id com.example --artifact-id my-single --version 1.0.0 --package com.example
  python create_project.py --project cloud --mode git --dir ... --json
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


def load_projects():
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    projects = {}
    for item in data.get("projects", []):
        if isinstance(item, dict) and item.get("id"):
            projects[item["id"]] = item
    return projects


def run_capture(cmd, cwd=None, timeout=None):
    try:
        p = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "")
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, "未找到命令: %s" % cmd[0]
    except Exception as exc:
        return -1, str(exc)


def tail_lines(text, count=40):
    return "\n".join((text or "").strip().splitlines()[-count:])


def resolve_archetype_version(project, override):
    if override:
        return override, "指定版本", []
    arch = project.get("archetype", {})
    metadata_url = arch.get("metadataUrl")
    fallback = arch.get("fallbackVersion")
    if metadata_url:
        try:
            req = urllib.request.Request(metadata_url, headers={"User-Agent": "spring-taybct-init/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                xml_text = resp.read().decode("utf-8", errors="replace")
            root = ET.fromstring(xml_text)
            release = root.findtext(".//versioning/release")
            latest = root.findtext(".//versioning/latest")
            versions = [x.text.strip() for x in root.findall(".//versioning/versions/version") if x.text]
            version = (release or latest or (versions[-1] if versions else "")).strip()
            if version:
                return version, "Maven Central 最新版本", []
        except Exception as exc:
            if fallback:
                return fallback, "回退版本", ["获取 Maven Central 版本失败（%s），使用注册表回退版本 %s" % (exc, fallback)]
            raise RuntimeError("无法获取 archetype 版本（%s），请用 --archetype-version 指定" % exc)
    if fallback:
        return fallback, "注册表回退版本", []
    raise RuntimeError("注册表中缺少 archetype.metadataUrl / fallbackVersion，请用 --archetype-version 指定")


def project_readiness(target):
    missing = []
    for rel in ("taybct.py", "spec/framework-spec.json"):
        if not (target / rel).is_file():
            missing.append(rel)
    version = ""
    spec_file = target / "spec" / "framework-spec.json"
    if spec_file.is_file():
        try:
            spec = json.loads(spec_file.read_text(encoding="utf-8"))
            version = str(spec.get("framework", {}).get("version") or "")
        except Exception:
            pass
    if not version and (target / "pom.xml").is_file():
        m = re.search(r"<artifactId>[^<]+</artifactId>\s*<version>([^<$]+)</version>",
                      (target / "pom.xml").read_text(encoding="utf-8", errors="ignore"))
        if m:
            version = m.group(1).strip()
    return missing, version


def create_git(project, target, branch_override, warnings):
    git_cfg = project.get("git", {})
    url = git_cfg.get("url")
    branch = branch_override or git_cfg.get("branch") or ""
    if not url:
        raise RuntimeError("注册表中项目 %s 缺少 git.url" % project.get("id"))
    git = shutil.which("git")
    if not git:
        raise RuntimeError("未找到 git：请先安装 Git（python scripts/install_env.py --component git --yes）")
    if target.exists():
        if target.is_dir() and not any(target.iterdir()):
            pass
        else:
            raise RuntimeError("目标目录已存在且非空: %s（请换一个不存在的目录）" % target)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [git, "clone"]
    if branch:
        cmd += ["--branch", branch]
    cmd += [url, str(target)]
    rc, out = run_capture(cmd, timeout=1800)
    if rc != 0:
        raise RuntimeError("git clone 失败（exit=%s）：\n%s" % (rc, tail_lines(out)))
    return {
        "source": "git",
        "repo_url": url,
        "branch": branch or "默认分支",
        "update_source": True,
        "update_note": git_cfg.get("updateNote", "后续可在项目根执行 git pull 更新框架代码。"),
    }


def create_archetype(project, args, target, warnings):
    arch = project.get("archetype", {})
    group_id = arch.get("groupId")
    artifact_id = arch.get("artifactId")
    if not group_id or not artifact_id:
        raise RuntimeError("注册表中项目 %s 缺少 archetype.groupId / artifactId" % project.get("id"))
    mvn = shutil.which("mvn")
    if not mvn:
        raise RuntimeError("archetype 模式需要 Maven：请先安装 Maven（python scripts/install_env.py --component maven --yes）")

    artifact = args.artifact_id or target.name
    if artifact != target.name:
        raise RuntimeError(
            "Maven archetype 以 artifactId 作为生成目录名：--dir 的目录名（%s）必须与 --artifact-id（%s）一致"
            % (target.name, artifact)
        )
    if target.exists():
        if target.is_dir() and not any(target.iterdir()):
            target.rmdir()
        else:
            raise RuntimeError("目标目录已存在且非空: %s（请换一个不存在的目录）" % target)

    version, version_source, version_warnings = resolve_archetype_version(project, args.archetype_version)
    warnings.extend(version_warnings)
    gid = args.group_id or "com.example"
    project_version = args.version or "1.0.0"
    package = args.package or gid

    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        mvn, "-B", "-ntp", "archetype:generate",
        "-DarchetypeGroupId=%s" % group_id,
        "-DarchetypeArtifactId=%s" % artifact_id,
        "-DarchetypeVersion=%s" % version,
        "-DgroupId=%s" % gid,
        "-DartifactId=%s" % artifact,
        "-Dversion=%s" % project_version,
        "-Dpackage=%s" % package,
        "-DinteractiveMode=false",
    ]
    if args.archetype_catalog:
        cmd.append("-DarchetypeCatalog=%s" % args.archetype_catalog)
    rc, out = run_capture(cmd, cwd=target.parent, timeout=1800)
    if rc != 0:
        raise RuntimeError("mvn archetype:generate 失败（exit=%s）：\n%s" % (rc, tail_lines(out)))
    if not target.is_dir():
        raise RuntimeError("Maven 未生成预期目录: %s\n%s" % (target, tail_lines(out, 20)))
    return {
        "source": "archetype",
        "archetype": "%s:%s:%s" % (group_id, artifact_id, version),
        "archetype_version": version,
        "archetype_version_source": version_source,
        "group_id": gid,
        "artifact_id": artifact,
        "project_version": project_version,
        "package": package,
        "update_source": False,
        "update_note": "archetype 项目没有框架更新源；后续升级需用新版本 archetype 生成项目并迁移业务代码（参考 spec/changelog.json）。",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="创建 spring-taybct 项目（git 克隆或 Maven archetype）")
    parser.add_argument("--project", required=True, help="项目类型 id（见 references/projects.json，如 cloud / single）")
    parser.add_argument("--mode", required=True, choices=("git", "archetype"), help="创建方式")
    parser.add_argument("--dir", required=True, help="目标项目目录（必须不存在或为空）")
    parser.add_argument("--branch", help="git 模式分支（默认取注册表）")
    parser.add_argument("--group-id", help="archetype 模式 groupId（默认 com.example）")
    parser.add_argument("--artifact-id", help="archetype 模式 artifactId（默认取目标目录名）")
    parser.add_argument("--version", help="archetype 模式项目版本（默认 1.0.0）")
    parser.add_argument("--package", help="archetype 模式基础包名（默认同 groupId）")
    parser.add_argument("--archetype-version", help="指定 archetype 版本（默认解析 Maven Central 最新版本）")
    parser.add_argument("--archetype-catalog", help="传递给 Maven 的 archetypeCatalog（如 local，测试/离线用）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    try:
        projects = load_projects()
        if args.project not in projects:
            raise RuntimeError("未知项目类型: %s（可用: %s）" % (args.project, ", ".join(projects.keys())))
        project = projects[args.project]
        target = Path(args.dir).expanduser().resolve()
        warnings = []
        if args.mode == "git":
            source = create_git(project, target, args.branch, warnings)
        else:
            source = create_archetype(project, args, target, warnings)
        missing, framework_version = project_readiness(target)
        ready = not missing
        if missing:
            warnings.append(
                "项目缺少 %s，无法执行 init/run/verify：当前拉取/生成的版本可能尚未包含本地开发 CLI；"
                "请确认使用包含 taybct.py 与 spec/ 的框架版本（或向用户说明并改用其他来源）。" % "、".join(missing)
            )
        result = {
            "ok": True,
            "ready": ready,
            "project": args.project,
            "project_name": project.get("name", args.project),
            "mode": args.mode,
            "dir": str(target),
            "framework_version": framework_version,
            "missing": missing,
            "warnings": warnings,
            **source,
        }
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % exc)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("项目已创建: %s" % result["dir"])
        print("  类型: %s" % result["project_name"])
        print("  方式: %s" % ("git 克隆（保留更新源）" if args.mode == "git" else "Maven archetype 生成"))
        if args.mode == "git":
            print("  仓库: %s（分支 %s）" % (result["repo_url"], result["branch"]))
            print("  更新: %s" % result["update_note"])
        else:
            print("  archetype: %s（%s）" % (result["archetype"], result["archetype_version_source"]))
            print("  坐标: groupId=%s artifactId=%s version=%s package=%s" % (
                result["group_id"], result["artifact_id"], result["project_version"], result["package"]))
            print("  说明: 生成目录默认未初始化 git；如需版本管理可自行 git init")
        if result["framework_version"]:
            print("  框架版本: %s" % result["framework_version"])
        print("  可执行 init/run/verify: %s" % ("是" if result["ready"] else "否"))
        for warning in result["warnings"]:
            print("  [WARN] %s" % warning)
        if result["ready"]:
            print("下一步: cd \"%s\" && python taybct.py init" % result["dir"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
