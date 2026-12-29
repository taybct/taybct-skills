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
import re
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
from spec_to_model import build_model, render_ddl  # noqa: E402
from db_config import discover_datasource  # noqa: E402
from prepare_database import prepare_database, load_seed_map  # noqa: E402
from module_manager import (  # noqa: E402
    GENERIC_SPEC_STEMS,
    ant_pkg_matches,
    ensure_cloud_gateway_config,
    ensure_single_module_prefix,
    find_run_application,
    infer_single_submodule_base_package,
    java_package,
    mapper_scan_patterns,
    module_application,
    module_key_from_dir,
    normalize_external_prefix,
    yaml_get,
    write_auto_configuration_imports,
)


def inject_controller_class_prefix(java_text: str, prefix: str) -> str:
    """在 Controller 类级 @RequestMapping 字面前缀前拼接模块外部请求前缀（幂等）。"""
    prefix = normalize_external_prefix(prefix)
    if not prefix:
        return java_text
    m_cls = re.search(r"\bclass\s+\w+", java_text)
    if not m_cls:
        return java_text
    head, tail = java_text[: m_cls.start()], java_text[m_cls.start():]

    def _repl(m: re.Match) -> str:
        cur = m.group("pathval")
        if cur == prefix or cur.startswith(prefix + "/"):
            return m.group(0)
        new_path = (prefix + (cur if cur.startswith("/") else "/" + cur)) if cur else prefix
        return m.group(0)[: m.start("pathval") - m.start(0)] + new_path + m.group(0)[m.end("pathval") - m.start(0):]

    head_new = re.sub(
        r'@RequestMapping\s*\(\s*(?:value\s*=\s*)?(?P<q>")(?P<pathval>[^"]*)"',
        _repl, head, count=1,
    )
    return head_new + tail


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


def check_app_scan_root(module: Path, base_package: str, project_root: Path | None = None, scaffold: str = "") -> tuple[bool, str]:
    """确保基础包可被 Spring 装配。

    - 模块内自带 @SpringBootApplication：检查 basePackage 是否在启动类默认扫描包内；
    - 非启动子模块（single 新建业务 jar 子模块）：Controller/Service 由 mica-auto / AutoConfiguration.imports 装配，
      但 Mapper 接口必须命中 run/RunApplication 的 @MapperScan 通配规则。
    """
    import re
    java_root = module / "src/main/java"
    for app in java_root.rglob("*Application.java"):
        text = app.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"@SpringBootApplication\b", text):
            if "scanBasePackages" in text:
                break
            m = re.search(r"^package\s+([\w.]+)\s*;", text, re.M)
            if m:
                pkg = m.group(1)
                return base_package == pkg or base_package.startswith(pkg + "."), (
                    f"启动类 {app.name} 包为 {pkg}，basePackage={base_package}"
                    + ("在扫描范围内" if (base_package == pkg or base_package.startswith(pkg + ".")) else "不在默认扫描范围内，Controller/Service 不会被装配！")
                )
            break

    # 非启动子模块（常见于 single 业务子模块）
    run_app = find_run_application(project_root) if project_root else None
    if run_app is not None:
        run_text = run_app.read_text(encoding="utf-8", errors="ignore")
        patterns = mapper_scan_patterns(run_text)
        mapper_pkg = f"{base_package}.mapper"
        if any(ant_pkg_matches(p, mapper_pkg) for p in patterns):
            return True, f"非启动业务模块：组件经 mica-auto/AutoConfiguration.imports 装配；RunApplication @MapperScan {patterns} 覆盖 {mapper_pkg}"
        return False, (
            f"非启动业务模块 basePackage={base_package} 的 Mapper 包 {mapper_pkg} 未被 RunApplication 的 @MapperScan {patterns} 覆盖；"
            "请先运行 module_manager.py ensure/split 自动补入 MapperScan，或调整 --base-package 到受扫描包下"
        )
    return True, "未识别到模块内启动类或 run/RunApplication，跳过包扫描检查（已配置 scanBasePackages 或自定义启动方式）"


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
    ap.add_argument("--db-type", choices=["", "pg", "mysql", "sqlite"], default="", help="指定数据库类型；默认自动读取后端配置文件识别")
    ap.add_argument("--ds", default="", help="指定 dynamic-datasource 数据源节点名（如 pgsql-db/sqlite3/mysql-db），默认按后端配置 primary")
    ap.add_argument("--no-backend-config", action="store_true", help="不读取后端配置文件，强制仅使用命令行/默认连接参数")
    ap.add_argument("--host", default="", help="覆盖数据库 host（默认取后端配置文件中的 url）")
    ap.add_argument("--port", type=int, default=0, help="数据库端口（默认取后端配置，未识别时读 .taybct/ports.json 或 5432/3306）")
    ap.add_argument("--database", default="", help="覆盖数据库名（默认取后端配置）")
    ap.add_argument("--schema", default="", help="PG schema（默认取 jdbc currentSchema 或 public）")
    ap.add_argument("--user", default="", help="覆盖数据库用户名（默认取后端配置）")
    ap.add_argument("--password", default=None, help="覆盖数据库密码（默认自动解密配置中的 ENC(...) 或取 DB_PASSWORD）")
    ap.add_argument("--sm4-key", default="", help="自定义 sm4.key 路径（用于解密配置中的 ENC(...)）")
    ap.add_argument("--sqlite-path", default="", help="覆盖 SQLite 数据库文件路径")
    ap.add_argument("--apply-ddl", action="store_true", help="执行 CREATE TABLE IF NOT EXISTS 建表（绝不 DROP 已有表），默认读取后端数据库配置")
    ap.add_argument("--sql-dir", default="", help="建表 SQL 落盘目录（默认 <项目根>/sql/business），生成业务代码同时把表结构 SQL 作为正式文件写入项目")
    ap.add_argument("--sql-name", default="", help="建表 SQL 文件名前缀（默认取 --spec 文件名主干，生成 <sql-dir>/<名称>_schema.sql）")
    ap.add_argument("--controller-prefix", default=None, help="可选：显式指定 Controller 类级 @RequestMapping 的外部请求前缀（single 非 run 模块默认自动读取/检查 application-taybct.yml 的 taybct.serve.*.context-path）")
    ap.add_argument("--seed", action="store_true", help="向表中插入业务测试数据（优先取 --seed-file，不足自动智能生成）")
    ap.add_argument("--seed-count", type=int, default=10, help="--seed 时每张表的目标测试数据条数（默认 10）")
    ap.add_argument("--seed-file", default="", help="AI 按业务需求编写的示例数据 JSON 路径（{\"表名\": [{字段: 值}]}）")
    ap.add_argument("--force-seed", action="store_true", help="表内已有数据时仍追加测试数据（默认非空表跳过）")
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
    if not base_package and project_root:
        try:
            base_package = infer_single_submodule_base_package(project_root, module)
            print(f"[backend] 非启动子模块推导基础包: {base_package}")
        except Exception as e:  # noqa: BLE001
            print(f"[backend] 基础包自动推导失败: {e}")
    if not base_package:
        print(json.dumps({"ok": False, "stage": "base_package", "error": "无法自动探测基础包名，请用 --base-package 指定"}, ensure_ascii=False))
        return 2

    scan_ok, scan_msg = check_app_scan_root(module, base_package, project_root, scaffold)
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

    # 自动从后端配置文件解析数据库连接（显式 CLI 参数优先）
    overrides = {"host": args.host, "port": args.port, "database": args.database, "schema": args.schema, "user": args.user}
    if args.password is not None:
        overrides["password"] = args.password
    db_info = None
    db_warnings: list[str] = []
    if not args.no_backend_config and project_root:
        try:
            db_info = discover_datasource(project_root, module, scaffold, ds_name=args.ds, db_type=args.db_type,
                                          overrides=overrides, sm4_key_path=args.sm4_key)
            if db_info.get("warnings"):
                db_warnings.extend(db_info["warnings"])
        except Exception as e:  # noqa: BLE001
            db_warnings.append(f"自动读取后端数据库配置异常，回退命令行/默认参数: {e}")
            db_info = None
    if db_info is None:
        bt = args.db_type or "pg"
        port = args.port or default_db_port(project_root, bt if bt in ("pg", "mysql") else "pg")
        db_info = {"dbType": bt, "host": args.host or "127.0.0.1", "port": port,
                   "database": args.database or "taybct", "schema": args.schema or ("public" if bt == "pg" else ""),
                   "user": args.user or ("postgres" if bt == "pg" else "root"),
                   "password": args.password if args.password is not None else (os.environ.get("DB_PASSWORD") or ("password" if bt == "pg" else "")),
                   "sqlitePath": args.sqlite_path or "", "sourceFiles": [], "warnings": db_warnings}
    else:
        if args.sqlite_path:
            db_info["sqlitePath"] = str(Path(args.sqlite_path).resolve())
        if not db_info.get("password") and args.password is None and os.environ.get("DB_PASSWORD"):
            db_info["password"] = os.environ["DB_PASSWORD"]

    eff_db_type = db_info["dbType"]
    if eff_db_type not in ("pg", "mysql") and (args.tables):
        eff_db_type = args.db_type if args.db_type in ("pg", "mysql") else "pg"

    # 1. 构建 model.json
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        model = build_model(spec, base_package, args.author, args.strip_prefix, not args.no_audit, args.base_service)
        model_json.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        schema_name = db_info.get("schema") or "public"
        ddl_sql = render_ddl(model, db_info["dbType"] if not args.dry_run else (eff_db_type or "pg"), schema_name)
        ddl_path.write_text(ddl_sql, encoding="utf-8")
        # 同步把建表 SQL 作为正式产物写入后端项目 SQL 目录（业务代码与表结构代码同分支交付）
        proj_root = project_root or module
        sql_dir = Path(args.sql_dir).resolve() if args.sql_dir else (proj_root / "sql" / "business")
        sql_dir.mkdir(parents=True, exist_ok=True)
        spec_stem = Path(args.spec).stem
        sql_stem = args.sql_name or (module_key_from_dir(module.name) if spec_stem.lower() in GENERIC_SPEC_STEMS else spec_stem)
        sql_stem = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in sql_stem) or "business"
        project_sql_file = sql_dir / f"{sql_stem}_schema.sql"
        header = (
            f"-- {sql_stem} 业务表结构脚本（由 spring-taybct-code-maker 随业务代码生成，供版本管理与部署执行）\n"
            f"-- 数据源类型: {db_info['dbType']} | 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            "-- 注意：后续字段/表结构变更请通过 migrate_schema.py 生成增量迁移脚本，不要手工改已上线迁移文件\n\n"
        )
        if project_sql_file.exists() and project_sql_file.read_text(encoding="utf-8") != header + ddl_sql:
            sql_bak_dir = work_dir / "sql-backup"
            sql_bak_dir.mkdir(parents=True, exist_ok=True)
            ts_bak = datetime.now().strftime("%Y%m%d%H%M%S")
            shutil.copyfile(project_sql_file, sql_bak_dir / f"{project_sql_file.stem}.{ts_bak}{project_sql_file.suffix}")
        project_sql_file.write_text(header + ddl_sql, encoding="utf-8")
        print(f"[backend] 建表 SQL 已写入项目: {project_sql_file}")
    else:
        tables = [t.strip() for t in args.tables.split(",") if t.strip()]
        dump_db_type = eff_db_type if eff_db_type in ("pg", "mysql") else "pg"
        cmd([
            sys.executable, str(maker_scripts / "dump_model.py"),
            "--db-type", dump_db_type, "--host", db_info["host"] or "127.0.0.1", "--port", str(db_info["port"] or default_db_port(project_root, dump_db_type)),
            "--database", db_info["database"], "--schema", db_info.get("schema") or "public",
            "--user", db_info["user"], "--password", db_info["password"],
            "--tables", ",".join(tables), "--base-package", base_package,
            "--author", args.author, "--strip-prefix", args.strip_prefix,
            "--base-service", args.base_service, "--output", str(model_json),
        ], check=True)

    model = json.loads(model_json.read_text(encoding="utf-8"))

    # 1.5 按后端配置自动建业务表与插入测试数据
    db_prep = None
    if args.apply_ddl or args.seed:
        db_prep = prepare_database(
            model, db_info, apply_ddl=args.apply_ddl, seed=args.seed, seed_count=args.seed_count,
            seed_map=load_seed_map(args.seed_file), force_seed=args.force_seed, dry_run=args.dry_run, work_dir=work_dir,
        )
        ds_desc = db_prep["datasource"]
        if args.apply_ddl and not args.dry_run:
            print(f"[backend] 建表完成 -> 数据源 {ds_desc['dsName']} ({ds_desc['dbType']} {ds_desc['database']})，新建 {len(db_prep['tablesCreated'])} 张，已存在 {len(db_prep['tablesExisting'])} 张")
        if args.seed:
            print(f"[backend] 测试数据插入: {db_prep['seedInserted']} | 跳过: {db_prep['seedSkipped']}")
        for err_t, err_m in (db_prep.get("errors") or {}).items():
            print(f"[backend][DB-ERROR] {err_t}: {err_m}")
        for w in (db_prep.get("warnings") or []):
            print(f"[backend][DB-WARN] {w}")

    # 2. 覆盖保护检查（写项目前）
    target_java = (work_dir / "preview" / "java") if args.dry_run else (module / "src/main/java")
    target_xml = (work_dir / "preview" / "resources") if args.dry_run else (module / "src/main/resources")
    cands = []
    backup_dir = None
    if not args.dry_run:
        cands = [p for p in expected_files(module, model, base_package) if p.exists()]
    if cands and not args.overwrite:
        msg = f"目标模块已存在 {len(cands)} 个同名文件，未加 --overwrite 已中止（需先经用户确认覆盖）"
        for c in cands:
            print(f"  [conflict] {c}")
        print(json.dumps({"ok": False, "exitCode": 3, "stage": "conflict", "error": msg,
                          "conflicts": [str(p) for p in cands]}, ensure_ascii=False))
        return 3
    if cands and args.overwrite:
        # --overwrite 前自动备份原文件，便于后续需求变更时 diff 合并手工编写的业务逻辑
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        backup_dir = work_dir / "backup" / ts
        for c in cands:
            rel_c = c.relative_to(module) if c.is_relative_to(module) else Path(c.name)
            dest = backup_dir / rel_c
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(c, dest)
        print(f"[backend] 覆盖前已自动备份 {len(cands)} 个原有文件到: {backup_dir}")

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

    # 4.5 请求前缀联动：single 非 run 子模块检查 application-taybct.yml 的 taybct.serve.*.context-path，
    # 并把对应外部前缀写入生成的 Controller 类级 @RequestMapping（在排版与规则检查之前完成）
    single_serve_info = None
    is_single_sub = (scaffold == "single" and module.name != "run" and module_application(module) is None)
    if is_single_sub and project_root:
        default_ctx = ""
        if args.controller_prefix is not None:
            ext_arg = normalize_external_prefix(args.controller_prefix)
            default_ctx = f"{ext_arg}/" if ext_arg else "/"
        single_serve_info = ensure_single_module_prefix(
            project_root, module_key_from_dir(module.name), module.name, "",
            default_context_path=default_ctx, work_dir=work_dir, create=not args.dry_run, dry_run=args.dry_run,
        )
        eff_controller_prefix = (normalize_external_prefix(args.controller_prefix) if args.controller_prefix is not None else single_serve_info["externalPrefix"])
        if single_serve_info.get("externalPrefix", "") != eff_controller_prefix and single_serve_info.get("ymlFile"):
            print(f"[backend][WARN] 指定 --controller-prefix={eff_controller_prefix} 与 application-taybct.yml 现有 {single_serve_info.get('serveKey')} context-path={single_serve_info.get('contextPath')} 不一致，请确认配置是否需同步")
    else:
        eff_controller_prefix = normalize_external_prefix(args.controller_prefix) if args.controller_prefix else ""

    if eff_controller_prefix:
        changed_ctrl = 0
        for f in files:
            fp = Path(f)
            if fp.name.endswith("Controller.java") and fp.is_file():
                orig_c = fp.read_text(encoding="utf-8")
                new_c = inject_controller_class_prefix(orig_c, eff_controller_prefix)
                if new_c != orig_c:
                    fp.write_text(new_c, encoding="utf-8")
                    changed_ctrl += 1
        if changed_ctrl:
            print(f"[backend] 已为 {changed_ctrl} 个 Controller 同步模块请求前缀 {eff_controller_prefix}")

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

    # 6.5 非启动业务子模块（single）：兜底合并 AutoConfiguration.imports，确保 Controller/Service 被 Spring 装配
    auto_imports_file = ""
    if not args.dry_run and module_application(module) is None:
        auto_imports_file = write_auto_configuration_imports(module, [Path(f) for f in files])

    # 同步保存一份 last-model.json，供前端生成直接复用
    last_model = work_dir / "last-model.json"
    shutil.copyfile(model_json, last_model)

    mod_service_name = ""
    mod_app_yml = module / "src/main/resources/application.yml"
    if mod_app_yml.is_file():
        mod_service_name = str(yaml_get(mod_app_yml.read_text(encoding="utf-8"), ("spring", "application", "name"), "") or "")
    effective_module_path = (f"/{mod_service_name}" if mod_service_name else "") if scaffold == "cloud" else ""
    gateway_check = None
    if scaffold == "cloud" and project_root and mod_service_name:
        # 每生成模块检查网关路由与 OpenAPI 配置（幂等，已存在不动），并按网关真实路由 Path 回填外部前缀
        doc_title = yaml_get(mod_app_yml.read_text(encoding="utf-8"), ("springdoc", "info", "title"), mod_service_name) if mod_app_yml.is_file() else mod_service_name
        gw_res = ensure_cloud_gateway_config(project_root, mod_service_name, str(doc_title or mod_service_name), work_dir=work_dir, dry_run=args.dry_run)
        effective_module_path = gw_res.get("routePrefixUsed") or effective_module_path
        gateway_check = {
            "gatewayChanged": gw_res.get("gatewayChanged"),
            "route": gw_res.get("route"),
            "openApi": {k: v for k, v in (gw_res.get("openApi") or {}).items() if k != "suggestedSnippet"},
            "warnings": gw_res.get("warnings") or [],
        }
        for w in (gw_res.get("warnings") or []):
            print(f"[backend][GW-WARN] {w}")
    elif scaffold == "single":
        effective_module_path = eff_controller_prefix

    db_ok = True if db_prep is None else bool(db_prep.get("ok"))
    summary = {
        "ok": bool(rule_ok and (compile_ok is not False) and db_ok),
        "dbConfig": db_prep.get("datasource") if db_prep else None,
        "dbPrepare": db_prep,
        "scaffold": scaffold,
        "module": str(module),
        "serviceName": mod_service_name if scaffold == "cloud" else "",
        "modulePath": effective_module_path,
        "controllerPrefix": eff_controller_prefix,
        "contextPath": (single_serve_info or {}).get("contextPath", "/" if scaffold == "single" else ""),
        "gatewayCheck": gateway_check,
        "basePackage": base_package,
        "autoConfigurationImports": auto_imports_file,
        "templates": str(templates),
        "templatesSource": tpl_source,
        "modelJson": str(model_json),
        "tables": [{"tableName": t["tableName"], "className": t["className"], "remark": t["remark"]} for t in model["tables"]],
        "generatedFileCount": len(files),
        "files": files,
        "dryRun": args.dry_run,
        "previewDir": str(work_dir / "preview") if args.dry_run else "",
        "ddlSql": str(ddl_path) if args.spec else "",
        "projectSqlFile": str(project_sql_file) if args.spec else "",
        "backupDir": str(backup_dir) if backup_dir else "",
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
