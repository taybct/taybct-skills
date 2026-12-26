#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用与用户项目完全相同的坐标生成参照 archetype 工程（默认 dry-run，--yes 才执行 Maven 生成）。

两种用法：
1. 双参照三方合并：给 --from 与 --to，生成 A(旧版) 和 B(新版) 到独立临时目录。
2. 仅新版参照（用于「生成新版干净项目迁移业务」模式）：只给 --to，生成 B(新版)。

用法:
  python generate_pair.py --project cloud --from 3.5.6 --to 3.5.7 \
      --group-id com.demo --artifact-id my-app --project-version 1.0.0 --package com.demo --yes --json
"""
import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from upg_common import (
    STABLE_RE, emit, load_project_cfg, parse_pom_info, run_capture, setup_stdio,
)
import release_meta


def run_mvn(args, cwd, timeout=1800):
    mvn = shutil.which("mvn")
    if not mvn:
        raise RuntimeError("未找到 Maven（mvn）。archetype 生成需要安装 Maven 并加入 PATH。")
    cmd = [mvn] + args
    if os.name == "nt" and mvn.lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c", mvn] + args
    try:
        p = subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return -1, "mvn archetype:generate 超时（%ss）" % timeout


def generate_one(cfg, arch_version, coords, base_cwd, label, catalog, extra_args, executed):
    run_dir = Path(base_cwd) / label
    run_dir.mkdir(parents=True, exist_ok=True)
    artifact = coords["artifactId"]
    cmd_args = [
        "-B", "-ntp", "archetype:generate",
        "-DarchetypeGroupId=%s" % cfg["archetype"]["groupId"],
        "-DarchetypeArtifactId=%s" % cfg["archetype"]["artifactId"],
        "-DarchetypeVersion=%s" % arch_version,
        "-DgroupId=%s" % coords["groupId"],
        "-DartifactId=%s" % artifact,
        "-Dversion=%s" % coords["projectVersion"],
        "-Dpackage=%s" % coords["package"],
        "-DinteractiveMode=false",
    ]
    if catalog:
        cmd_args.append("-DarchetypeCatalog=%s" % catalog)
    if extra_args:
        cmd_args.extend(extra_args.split())
    rc, out = run_mvn(cmd_args, run_dir)
    if rc != 0:
        raise RuntimeError("生成 %s（archetype %s）失败（exit=%s）：\n%s" % (label, arch_version, rc, "\n".join(out.splitlines()[-20:])))
    proj_root = run_dir / artifact
    if not (proj_root / "pom.xml").is_file():
        raise RuntimeError("Maven 报告成功但未找到生成目录: %s\n%s" % (proj_root, "\n".join(out.splitlines()[-10:])))
    executed.append("生成参照工程 %s → %s（archetype %s）" % (label, proj_root, arch_version))
    return str(proj_root.resolve()), out


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="生成同坐标旧/新 archetype 参照工程（默认 dry-run）")
    ap.add_argument("--project", choices=("cloud", "single"), help="项目类型；缺省尝试从 --dir 推断")
    ap.add_argument("--dir", help="用户项目根目录（用于自动推断 project 与坐标）")
    ap.add_argument("--from", dest="from_ver", help="起始框架版本（给则生成旧版 A；省略则只生成新版 B）")
    ap.add_argument("--to", required=True, help="目标框架版本（x.y.z 或 latest）")
    ap.add_argument("--group-id", help="覆盖 groupId（默认读用户项目根 pom）")
    ap.add_argument("--artifact-id", help="覆盖 artifactId（默认读用户项目根 pom）")
    ap.add_argument("--project-version", help="覆盖项目自身 version（默认读用户项目根 pom）")
    ap.add_argument("--package", help="覆盖基础 package（默认 groupId；若与用户实际包名不符务必显式指定）")
    ap.add_argument("--work-dir", help="参照工程父目录（默认系统临时目录下新建唯一目录）")
    ap.add_argument("--archetype-catalog", help="传递给 Maven 的 archetypeCatalog（如 local，用于本地测试/离线）")
    ap.add_argument("--maven-args", default="", help="附加给 mvn archetype:generate 的额外参数（空格分隔）")
    ap.add_argument("--yes", action="store_true", help="真正执行生成（默认只输出计划）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        root = Path(args.dir).resolve() if args.dir else None
        project = args.project
        pom = {}
        if root and (root / "pom.xml").is_file():
            pom = parse_pom_info(root / "pom.xml")
            if not project:
                from inspect_project import detect_scaffold
                from upg_common import read_spec
                project, _ = detect_scaffold(root, root / "pom.xml", read_spec(root))
        if project not in ("cloud", "single"):
            raise RuntimeError("无法确定 --project（cloud/single），请显式传入。")

        cfg = load_project_cfg(project)
        coords = {
            "groupId": args.group_id or pom.get("groupId") or "com.example",
            "artifactId": args.artifact_id or pom.get("artifactId") or ("spring-taybct-" + project),
            "projectVersion": args.project_version or pom.get("version") or "1.0.0",
            "package": args.package or args.group_id or pom.get("groupId") or "com.example",
        }
        if not coords["groupId"] or not coords["artifactId"]:
            raise RuntimeError("groupId / artifactId 不能为空")

        to_ver = (args.to or "").strip()
        if to_ver == "latest" or not to_ver:
            _, latest, err = release_meta.fetch_archetype_versions(cfg)
            if not latest:
                raise RuntimeError("无法解析最新 archetype 版本: %s" % err)
            to_ver = latest
        from_ver = (args.from_ver or "").strip()

        work_dir = Path(args.work_dir).expanduser().resolve() if args.work_dir else Path(tempfile.mkdtemp(prefix="taybct-upgrader-"))
        plan = {
            "ok": False,
            "applied": args.yes,
            "project": project,
            "frameworkFrom": from_ver or None,
            "frameworkTo": to_ver,
            "workDir": str(work_dir),
            "oldRoot": None,
            "newRoot": None,
            "coords": coords,
            "stepsPlanned": [],
            "stepsExecuted": [],
            "warnings": [],
        }
        if args.from_ver and not from_ver:
            plan["warnings"].append("--from 为空，忽略。")
        if coords["package"] == coords["groupId"]:
            plan["warnings"].append("package 取的是 groupId（%s）。若项目最初生成时用了不同的 --package，请务必先核对 Java 包名并用 --package 覆盖，否则 Java 源文件路径/包声明对不上！" % coords["groupId"])

        plan["stepsPlanned"].append("在 %s 下用坐标 groupId=%s artifactId=%s version=%s package=%s 生成目标版 archetype %s → newRun" % (
            work_dir, coords["groupId"], coords["artifactId"], coords["projectVersion"], coords["package"], to_ver))
        if from_ver:
            plan["stepsPlanned"].append("用相同坐标生成旧版 archetype %s → oldRun（用于三方合并基准 base）" % from_ver)
        else:
            plan["warnings"].append("未指定 --from：只生成新版 B。若用于三方合并（three_way_apply.py），必须同时提供旧版 A。")

        if not args.yes:
            plan["ok"] = True
            emit(plan, as_json=True)
            return 0

        executed = plan["stepsExecuted"]
        if from_ver:
            old_root, _ = generate_one(cfg, from_ver, coords, work_dir, "oldRun", args.archetype_catalog, args.maven_args, executed)
            plan["oldRoot"] = old_root
        new_root, _ = generate_one(cfg, to_ver, coords, work_dir, "newRun", args.archetype_catalog, args.maven_args, executed)
        plan["newRoot"] = new_root
        plan["ok"] = True
        emit(plan, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
