#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后端基础增删改查生成主控：读库/需求 JSON -> model.json -> FreeMarker 渲染 -> 阿里规范排版 -> 12 条规则检查 -> 可选编译。

复用本地 spring-taybct-MybatisX-maker 技能的脚本（emit_model.py / Render.java / format.py / check_rules.py / prepare_deps.py）。
默认落位：
- cloud：spring-taybct-modules/*-module-business（可用 --module 覆盖，用户指定其他模块时按用户）
- single：run（启动模块）

调用示例：
  python gen_backend.py --project-root D:/proj --scaffold cloud \
    --spec book-spec.json --apply-ddl --verify --json
  python gen_backend.py --module D:/proj/run --scaffold single \
    --tables t_book --db-port 5432 --verify --json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    CACHE_ROOT,
    cmd,
    default_db_port,
    detect_base_package,
    detect_scaffold,
    find_backend_maker_skill,
    find_gradle_root,
    find_maven_cmd,
    java_bin,
    module_rel_path,
)
from resolve_templates import resolve_backend_templates  # noqa: E402
from spec_to_model import build_model, execute_ddl, render_ddl  # noqa: E402


def find_target_module(project_root: Path | None, scaffold: str, explicit: str) -> Path:
    if explicit:
        p = Path(explicit).resolve()
        if not (p / "src" / "main" / "java").is_dir():
            raise RuntimeError(f"目标模块路径异常（缺少 src/main/java）: {p}")
        return p
    if not project_root:
        raise RuntimeError("未给 --module 时必须提供 --project-root 以便定位默认业务模块")
    root = project_root.resolve()
    if scaffold == "single":
        p = root / "run"
    else:
        cands = sorted(p for p in root.glob("*-modules/*-module-business") if (p / "src/main/java").is_dir())
        if not cands:
            cands = sorted(p for p in root.glob("*-modules/*business*") if (p / "src/main/java").is_dir())
        if not cands:
            raise RuntimeError(f"未在 {root} 下找到 business 业务模块目录，请用 --module 显式指定")
        p = cands[0]
    if not (p / "src/main/java").is_dir():
        raise RuntimeError(f"未找到模块源码目录 {p}（缺少 src/main/java）")
    return p.resolve()


def expected_files(module: Path, model: dict, base_package: str) -> list[Path]:
    java_root = module / "src/main/java"
    xml_root = module / "src/main/resources"
    base_dir = java_root / Path(*base_package.split("."))
    out: list[Path] = []
    for t in model["tables"]:
        cls = t["className"]
        out.extend([
            base_dir / "domain" / f"{cls}.java",
            base_dir / "controller" / f"{cls}Controller.java",
            base_dir / "service" / f"I{cls}Service.java",
            base_dir / "service" / "impl" / f"{cls}ServiceImpl.java",
            base_dir / "mapper" / f"{cls}Mapper.java",
            xml_root / "mapper" / f"{cls}Mapper.xml",
            base_dir / "dto" / "add" / f"{cls}AddDTO.java",
            base_dir / "dto" / "update" / f"{cls}UpdateDTO.java",
            base_dir / "dto" / "query" / "dto" / f"{cls}QueryDTO.java",
            base_dir / "dto" / "query" / "body" / f"{cls}QueryBody.java",
            base_dir / "poi" / "imp" / f"{cls}ImpDTO.java",
            base_dir / "poi" / "exp" / f"{cls}ExpVO.java",
        ])
    return out


def check_app_scan_root(module: Path, base_package: str) -> tuple[bool, str]:
    """确保基础包在启动类 @SpringBootApplication 默认扫描范围内。"""
    import re
    java_root = module / "src/main/java"
    for app in java_root.rglob("*Application.java"):
        text = app.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"@SpringBootApplication\b", text) and "scanBasePackages" not in text:
            m = re.search(r"^package\s+([\w.]+)\s*;", text, re.M)
            if m:
                pkg = m.group(1)
                return base_package == pkg or base_package.startswith(pkg + "."), (
                    f"启动类 {app.name} 包为 {pkg}，basePackage={base_package}"
                    + ("在扫描范围内" if (base_package == pkg or base_package.startswith(pkg + ".")) else "不在默认扫描范围内，Controller/Service 不会被装配！")
                )
    return True, "已配置 scanBasePackages 或未识别到标准启动类，跳过包扫描检查"


def main() -> int:
    ap = argparse.ArgumentParser(description="spring-taybct 后端 CRUD 生成")
    ap.add_argument("--project-root", default="", help="后端项目根目录（含 pom.xml/settings.gradle/.taybct）")
    ap.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    ap.add_argument("--module", default="", help="目标模块绝对路径（cloud 默认 module-business，single 默认 run）")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--tables", default="", help="数据库已存在的表名，逗号分隔（读取数据库元数据）")
    src.add_argument("--spec", default="", help="表结构 JSON 规格文件路径（按需求新建表结构）")
    ap.add_argument("--templates", default="", help="后端 ftl 模板目录（默认本地校验通过后使用，否则用 Gitee 官方缓存）")
    ap.add_argument("--tpl-ref", default="main", help="模板 Gitee 分支/tag，默认 main")
    ap.add_argument("--base-package", default="", help="基础包名（默认从模块启动类 package 探测）")
    ap.add_argument("--allow-outside-scan", action="store_true", help="允许 basePackage 不在启动类默认扫描包内（不推荐）")
    ap.add_argument("--author", default="xijieyin")
    ap.add_argument("--strip-prefix", default="t_")
    ap.add_argument("--base-service", default="")
    ap.add_argument("--db-type", choices=["pg", "mysql"], default="pg")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0, help="数据库端口（默认读取 .taybct/ports.json 或 5432/3306）")
    ap.add_argument("--database", default="taybct")
    ap.add_argument("--schema", default="public")
    ap.add_argument("--user", default="postgres")
    ap.add_argument("--password", default="", help="数据库密码（推荐走环境变量 DB_PASSWORD；默认本地 PG password）")
    ap.add_argument("--apply-ddl", action="store_true", help="--spec 模式下先执行 CREATE TABLE IF NOT EXISTS 建表（绝不 DROP 已有表）")
    ap.add_argument("--no-audit", action="store_true", help="--spec 模式不自动补审计基础字段")
    ap.add_argument("--work-dir", default="", help="中间产物目录（默认缓存目录 work/<模块名>）")
    ap.add_argument("--dry-run", action="store_true", help="只渲染+排版+检查到预览目录，不写入项目")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖模块中已有同名文件（必须先经用户确认）")
    ap.add_argument("--verify", action="store_true", help="生成后编译目标模块（优先 Maven，回退 Gradle）")
    ap.add_argument("--offline", action="store_true", help="编译时附加离线参数")
    ap.add_argument("--maker-skill", default="", help="spring-taybct-MybatisX-maker 技能目录（默认自动查找）")
    ap.add_argument("--json", action="store_true", help="末尾输出 JSON 汇总结果")
    args = ap.parse_args()

    project_root = Path(args.project_root).resolve() if args.project_root else None
    scaffold = args.scaffold or (detect_scaffold(project_root) if project_root else "") or "cloud"
    module = find_target_module(project_root, scaffold, args.module)
    if project_root is None:
        for parent in [module, *module.parents]:
            if (parent / "pom.xml").is_file() or (parent / "settings.gradle").is_file():
                project_root = parent
                break

    base_package = args.base_package or detect_base_package(module)
    if not base_package:
        print(json.dumps({"ok": False, "stage": "base_package", "error": "无法自动探测基础包名，请用 --base-package 指定"}, ensure_ascii=False))
        return 2

    scan_ok, scan_msg = check_app_scan_root(module, base_package)
    print(f"[backend] 包扫描检查: {scan_msg}")
    if not scan_ok and not args.allow_outside_scan:
        print(json.dumps({"ok": False, "stage": "package_scan", "error": scan_msg}, ensure_ascii=False))
        return 2

    templates, tpl_source = resolve_backend_templates(module, args.templates, args.tpl_ref, args.maker_skill)
    print(f"[backend] 模板目录: {templates}（{tpl_source}）")

    maker_skill = find_backend_maker_skill(args.maker_skill)
    maker_scripts = maker_skill / "scripts"
    work_dir = Path(args.work_dir).resolve() if args.work_dir else (CACHE_ROOT / "work" / module.name)
    work_dir.mkdir(parents=True, exist_ok=True)
    model_json = work_dir / "model.json"
    ddl_path = work_dir / "schema.sql"

    db_port = args.port or default_db_port(project_root, args.db_type)
    db_password = args.password or os.environ.get("DB_PASSWORD") or ("password" if args.db_type == "pg" else "")

    # 1. 构建 model.json
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        model = build_model(spec, base_package, args.author, args.strip_prefix, not args.no_audit, args.base_service)
        model_json.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        ddl_sql = render_ddl(model, args.db_type, args.schema)
        ddl_path.write_text(ddl_sql, encoding="utf-8")
        if args.apply_ddl and not args.dry_run:
            execute_ddl(model, ddl_sql, args.db_type, args.host, db_port, args.database, args.schema, args.user, db_password)
            print(f"[backend] 已在 {args.database} 执行建表 DDL（CREATE TABLE IF NOT EXISTS）")
    else:
        tables = [t.strip() for t in args.tables.split(",") if t.strip()]
        cmd([
            sys.executable, str(maker_scripts / "dump_model.py"),
            "--db-type", args.db_type, "--host", args.host, "--port", str(db_port),
            "--database", args.database, "--schema", args.schema,
            "--user", args.user, "--password", db_password,
            "--tables", ",".join(tables), "--base-package", base_package,
            "--author", args.author, "--strip-prefix", args.strip_prefix,
            "--base-service", args.base_service, "--output", str(model_json),
        ], check=True)

    model = json.loads(model_json.read_text(encoding="utf-8"))

    # 2. 覆盖保护检查（写项目前）
    target_java = (work_dir / "preview" / "java") if args.dry_run else (module / "src/main/java")
    target_xml = (work_dir / "preview" / "resources") if args.dry_run else (module / "src/main/resources")
    cands = []
    if not args.dry_run:
        cands = [p for p in expected_files(module, model, base_package) if p.exists()]
    if cands and not args.overwrite:
        msg = f"目标模块已存在 {len(cands)} 个同名文件，未加 --overwrite 已中止（需先经用户确认覆盖）"
        for c in cands:
            print(f"  [conflict] {c}")
        print(json.dumps({"ok": False, "exitCode": 3, "stage": "conflict", "error": msg,
                          "conflicts": [str(p) for p in cands]}, ensure_ascii=False))
        return 3

    # 3. 生成 ModelData.java 并编译 Render.java
    from common import find_freemarker_classpath  # noqa: E402
    deps_cp = find_freemarker_classpath(maker_skill)
    build_src = work_dir / "src"
    build_classes = work_dir / "classes"
    build_classes.mkdir(parents=True, exist_ok=True)
    cmd([sys.executable, str(maker_scripts / "emit_model.py"), str(model_json), "--out", str(build_src / "ModelData.java")], check=True)
    cmd([
        java_bin("javac"), "-encoding", "UTF-8", "-cp", deps_cp,
        "-d", str(build_classes), str(maker_scripts / "java" / "Render.java"), str(build_src / "ModelData.java"),
    ], check=True, capture=True)

    # 4. 渲染
    proc = subprocess.run([
        java_bin("java"), "-cp", os.pathsep.join([deps_cp, str(build_classes)]), "Render",
        "--templates", str(templates), "--java-out", str(target_java), "--xml-out", str(target_xml),
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        print(json.dumps({"ok": False, "stage": "render", "error": "FreeMarker 渲染失败"}, ensure_ascii=False))
        return 2
    files = [line.split("\t", 1)[1].strip() for line in proc.stdout.splitlines() if line.startswith("[render] OK\t")]
    files_txt = work_dir / "files.txt"
    files_txt.write_text("\n".join(files) + "\n", encoding="utf-8")
    print(f"[backend] 已渲染 {len(files)} 个文件")

    # 5. 阿里规范排版
    cmd([sys.executable, str(maker_scripts / "format.py"), "--files", str(files_txt)], check=True)

    # 6. 12 条规则与排版检查
    report_md = work_dir / "check-report.md"
    chk = cmd([
        sys.executable, str(maker_scripts / "check_rules.py"),
        "--model", str(model_json), "--java-root", str(target_java),
        "--xml-root", str(target_xml), "--report", str(report_md),
    ])
    rule_ok = chk.returncode == 0

    # 7. 可选编译验证
    compile_ok: bool | None = None
    compile_log_tail = ""
    if args.verify and not args.dry_run:
        build_root = module
        for parent in [module, *module.parents]:
            if (parent / "pom.xml").is_file() or (parent / "settings.gradle").is_file():
                build_root = parent
                break
        mvn = find_maven_cmd(build_root)
        if mvn:
            rel = module_rel_path(module, build_root)
            # 同时构建上游依赖（-am），避免模块间 SNAPSHOT 未安装
            mvn_cmd = mvn + ["-B", "-DskipTests", "-pl", rel, "-am"] + (["-o"] if args.offline else []) + ["compile"]
            p = cmd(mvn_cmd, cwd=build_root, capture=True)
            compile_ok = p.returncode == 0
            if not compile_ok:
                compile_log_tail = ((p.stdout or "") + "\n" + (p.stderr or ""))[-3000:]
                print(compile_log_tail)
        else:
            g_root = find_gradle_root(module)
            if g_root:
                rel = module_rel_path(module, g_root).replace("/", ":")
                gw = g_root / ("gradlew.bat" if os.name == "nt" else "gradlew")
                g_cmd = [str(gw), f":{rel}:compileJava"] + (["--offline"] if args.offline else [])
                p = cmd(g_cmd, cwd=g_root, capture=True)
                compile_ok = p.returncode == 0
                if not compile_ok:
                    compile_log_tail = ((p.stdout or "") + "\n" + (p.stderr or ""))[-3000:]
            else:
                compile_ok = False
                compile_log_tail = "未找到 mvn / gradlew，无法执行编译验证"

    # 同步保存一份 last-model.json，供前端生成直接复用
    last_model = work_dir / "last-model.json"
    shutil.copyfile(model_json, last_model)

    summary = {
        "ok": bool(rule_ok and (compile_ok is not False)),
        "scaffold": scaffold,
        "module": str(module),
        "basePackage": base_package,
        "templates": str(templates),
        "templatesSource": tpl_source,
        "modelJson": str(model_json),
        "tables": [{"tableName": t["tableName"], "className": t["className"], "remark": t["remark"]} for t in model["tables"]],
        "generatedFileCount": len(files),
        "files": files,
        "dryRun": args.dry_run,
        "previewDir": str(work_dir / "preview") if args.dry_run else "",
        "ddlSql": str(ddl_path) if args.spec else "",
        "checkReport": str(report_md),
        "ruleCheckPass": rule_ok,
        "compileVerified": compile_ok,
        "compileLogTail": compile_log_tail,
    }
    out_json = work_dir / "result.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n========== 后端生成汇总 ==========")
    print(f"模块: {module} | 基础包: {base_package}")
    print(f"生成文件: {len(files)} | 规则检查: {'PASS' if rule_ok else 'FAIL'} | 编译验证: {compile_ok}")
    print(f"model.json: {model_json}")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else (1 if not rule_ok else 2)


if __name__ == "__main__":
    raise SystemExit(main())
