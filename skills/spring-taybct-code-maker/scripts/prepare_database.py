#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据后端配置自动建业务表并插入测试数据。

既可独立运行，也被 gen_backend.py 在 --apply-ddl / --seed 时调用。
- 建表：仅执行 CREATE TABLE IF NOT EXISTS（绝不 DROP/清空已有业务表）。
- 测试数据：优先使用 --seed-file 中的业务化示例行（键名支持驼峰 fieldName 或下划线 columnName），
  不足条数时按字段备注/类型/枚举语义智能补齐；自动填充 Long 主键 id 与 BaseEntity 审计字段（is_deleted=0, unique_key=0）。
- 防重复污染：表内已有数据时默认跳过种子插入（除非 --force-seed）。
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from db_config import DbRunner, discover_datasource, public_datasource_view
from spec_to_model import render_ddl

AUDIT_COLS = {"id", "create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key"}


def _clean_label(remark: str, col: str) -> str:
    r = re.sub(r"[（(].*?[)）]", "", str(remark or "")).strip()
    r = re.sub(r"[:：=].*$", "", r).strip()
    r = re.sub(r"\s*\d+\s*[\u4e00-\u9fa5].*$", "", r).strip()
    if not r or r == col:
        # 英文列名兜底转可读标签
        return col
    return r[:12]


def _enum_numbers(remark: str) -> list[int]:
    # 从 "状态：0草稿 1已上架 2已下架" / "0=启用,1=禁用" 中提取枚举数值
    nums = re.findall(r"(?:^|[\s,，;；:：])(\d+)\s*[:=：]?\s*[\u4e00-\u9fa5]", str(remark or ""))
    return [int(n) for n in nums]


def smart_value(f: dict, idx: int, id_pools: dict[str, list[int]], db_type: str):
    col = f["columnName"]
    remark = str(f.get("remark") or "")
    jdbc = str(f.get("jdbcType") or "VARCHAR").upper()
    ln = int(f.get("columnLength") or 0)
    lc = col.lower()

    # 外键关联（如 book_id 关联 t_book 的已插入 id）
    if lc.endswith("_id") and not f.get("pk"):
        ref = lc[:-3]
        if ref in id_pools and id_pools[ref]:
            return id_pools[ref][idx % len(id_pools[ref])]

    if jdbc in ("DECIMAL", "NUMERIC"):
        v = Decimal(str(round(19.9 + idx * 17.3, 2)))
        return float(v) if db_type == "sqlite" else v
    if jdbc in ("DOUBLE", "REAL", "FLOAT"):
        return round(19.9 + idx * 11.5, 2)
    if jdbc in ("BIGINT", "INTEGER", "SMALLINT", "TINYINT"):
        en = _enum_numbers(remark)
        if en:
            return en[idx % len(en)]
        if re.search(r"status|type|state|level|状态|类型|级别", lc + remark, re.I):
            return [1, 0, 2][idx % 3]
        return idx + 1
    if jdbc == "BOOLEAN":
        return (idx % 2 == 0) if db_type == "pg" else (1 if idx % 2 == 0 else 0)
    if jdbc == "DATE":
        return (date.today() - timedelta(days=(idx * 3) % 60)).isoformat()
    if jdbc in ("TIMESTAMP", "DATETIME"):
        dt = datetime.now() - timedelta(days=(idx * 2) % 20, hours=idx % 12)
        return dt if db_type in ("pg", "mysql") else dt.strftime("%Y-%m-%d %H:%M:%S")
    if jdbc == "TIME":
        return f"{9 + (idx % 9):02d}:30:00"
    if jdbc in ("OTHER", "JSON", "JSONB"):
        return json.dumps({"sample": True, "index": idx + 1}, ensure_ascii=False)

    # 字符串语义
    label = _clean_label(remark, col)
    if re.search(r"isbn|编码|编号|code|_no$|number|sku", lc + remark, re.I):
        prefix = re.sub(r"[^a-zA-Z]", "", col).upper()[:4] or "BIZ"
        val = f"{prefix}{datetime.now():%Y%m%d}{idx + 1:04d}"
    elif re.search(r"phone|mobile|tel|手机|电话", lc + remark, re.I):
        val = f"138{(10000000 + idx * 137):08d}"
    elif re.search(r"email|邮箱|mail", lc + remark, re.I):
        val = f"user{idx + 1:03d}@example.com"
    elif re.search(r"cover|img|image|avatar|封面|图片|图标", lc + remark, re.I):
        val = f"https://picsum.photos/seed/{col}{idx + 1}/400/300"
    elif re.search(r"url|link|链接", lc + remark, re.I):
        val = f"https://example.com/{lc}/{idx + 1}"
    elif re.search(r"address|地址", lc + remark, re.I):
        val = f"北京市朝阳区示例街道{idx + 1}号"
    elif re.search(r"price|amount|fee|价格|金额|单价", lc + remark, re.I):
        val = str(round(19.9 + idx * 10.5, 2))
    elif re.search(r"remark|desc|summary|简介|备注|描述", lc + remark, re.I):
        val = f"{label}测试说明第{idx + 1}条，用于本地功能演示。"
    else:
        val = f"{label}{idx + 1:02d}号" if re.search(r"[\u4e00-\u9fa5]", label) else f"{label}_{idx + 1:03d}"
    if ln > 0 and len(val) > ln:
        val = val[:ln]
    return val


def build_seed_rows(table: dict, count: int, custom_rows: list[dict], id_pools: dict[str, list[int]],
                    base_id_start: int, db_type: str) -> list[dict]:
    fields = table["fields"]
    by_col = {f["columnName"]: f for f in fields}
    by_fn = {f.get("fieldName"): f["columnName"] for f in fields if f.get("fieldName")}
    now_dt = datetime.now().replace(microsecond=0)
    rows: list[dict] = []

    def make_row(custom: dict | None, idx: int) -> dict:
        r: dict = {}
        custom = custom or {}
        mapped_custom = {}
        for k, v in custom.items():
            c = k if k in by_col else by_fn.get(k)
            if c is None:
                # snake/camel 兼容
                from spec_to_model import to_snake
                sn = to_snake(k)
                c = sn if sn in by_col else None
            if c:
                mapped_custom[c] = v
        for f in fields:
            col = f["columnName"]
            if col == "id":
                continue
            if col in AUDIT_COLS:
                if col == "create_user" or col == "update_user":
                    r[col] = 1
                elif col in ("create_time", "update_time"):
                    r[col] = now_dt if db_type in ("pg", "mysql") else now_dt.strftime("%Y-%m-%d %H:%M:%S")
                elif col == "is_deleted":
                    r[col] = 0
                elif col == "unique_key":
                    r[col] = 0
                continue
            if col in mapped_custom and mapped_custom[col] is not None:
                val = mapped_custom[col]
                # DATE/TIMESTAMP 若传字符串且目标是 PG，交由 pg8000 支持；字符串类型原样保留
                r[col] = val
            else:
                if f.get("nullable") and not re.search(r"必填|不可空|不能为空", str(f.get("remark") or "")):
                    # 可空字段在自动补齐时仍尽量给演示值（除非常规备注非空标记），保持列表丰富
                    pass
                r[col] = smart_value(f, idx, id_pools, db_type)
        return r

    for i, cr in enumerate(custom_rows or []):
        rows.append(make_row(cr, i))
    remaining = max(0, count - len(rows))
    for j in range(remaining):
        rows.append(make_row(None, len(rows) + j))
    return rows


def _assign_ids(rows: list[dict], table: dict, base_id: int, seq_offset: int) -> tuple[list[dict], list[int]]:
    out = []
    new_ids: list[int] = []
    # 若表有 id 列则显式生成唯一 Long id（避免依赖数据库自增，因为框架主键常由代码生成）
    has_id = any(f["columnName"] == "id" for f in table["fields"])
    for i, r in enumerate(rows):
        rr = dict(r)
        if has_id and rr.get("id") is None:
            rr["id"] = base_id + seq_offset + i
            new_ids.append(rr["id"])
        elif has_id and isinstance(rr.get("id"), int):
            new_ids.append(rr["id"])
        out.append(rr)
    return out, new_ids


def load_seed_map(seed_file: str) -> dict[str, list[dict]]:
    if not seed_file:
        return {}
    data = json.loads(Path(seed_file).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {str(x.get("tableName") or x.get("table")): list(x.get("rows") or []) for x in data if isinstance(x, dict)}
    if isinstance(data, dict):
        return {k: list(v or []) for k, v in data.items() if isinstance(v, list)}
    return {}


def prepare_database(model: dict, info: dict, apply_ddl: bool = True, seed: bool = False, seed_count: int = 10,
                     seed_map: dict[str, list[dict]] | None = None, force_seed: bool = False,
                     dry_run: bool = False, work_dir: Path | None = None) -> dict:
    seed_map = seed_map or {}
    db_type = info["dbType"]
    schema = info.get("schema") or "public"
    ddl_sql = render_ddl(model, db_type, schema) if apply_ddl else ""
    work_dir = work_dir or Path.cwd()
    work_dir.mkdir(parents=True, exist_ok=True)
    ddl_file = work_dir / "schema.sql"
    ddl_file.write_text(ddl_sql, encoding="utf-8") if apply_ddl else None

    result = {
        "ok": True,
        "dryRun": dry_run,
        "datasource": public_datasource_view(info),
        "sourceFiles": info.get("sourceFiles") or [],
        "tablesCreated": [],
        "tablesExisting": [],
        "seedInserted": {},
        "seedSkipped": {},
        "errors": {},
        "warnings": list(info.get("warnings") or []),
        "ddlFile": str(ddl_file) if apply_ddl else "",
    }

    # dry-run 或仅生成 SQL：不连库，直接生成 INSERT SQL 预览
    if dry_run:
        seed_sql_lines: list[str] = []
        base_id = (int(time.time() * 1000) - 1700000000000) * 1000
        id_pools: dict[str, list[int]] = {}
        for ti, t in enumerate(model["tables"]):
            tbl = t["tableName"]
            rows = build_seed_rows(t, seed_count, seed_map.get(tbl) or [], id_pools, base_id + ti * 100000, db_type)
            rows, new_ids = _assign_ids(rows, t, base_id, ti * 100000)
            key = tbl[2:] if tbl.startswith("t_") else tbl
            id_pools[key] = new_ids
            for r in rows:
                vals = ", ".join("NULL" if v is None else (f"'{str(v)}'" if isinstance(v, str) else str(v)) for v in r.values())
                cols = ", ".join(r.keys())
                q = "`" if db_type == "mysql" else '"'
                seed_sql_lines.append(f"INSERT INTO {q}{tbl}{q} ({cols}) VALUES ({vals});")
        seed_file = work_dir / "seed-preview.sql"
        seed_file.write_text("\n".join(seed_sql_lines), encoding="utf-8")
        result["seedSqlPreview"] = str(seed_file)
        result["tablesCreated"] = [t["tableName"] for t in model["tables"]]
        return result

    with DbRunner(info) as runner:
        base_id = (int(time.time() * 1000) - 1700000000000) * 1000
        id_pools: dict[str, list[int]] = {}
        all_insert_sql: list[str] = []
        for ti, t in enumerate(model["tables"]):
            tbl = t["tableName"]
            try:
                existed = runner.table_exists(tbl)
                if apply_ddl:
                    single_model = {"tables": [t]}
                    runner.run_statements(render_ddl(single_model, db_type, schema))
                    if existed:
                        result["tablesExisting"].append(tbl)
                    else:
                        result["tablesCreated"].append(tbl)
                elif not existed:
                    result["errors"][tbl] = "表不存在（未开启 --apply-ddl 建表），跳过测试数据插入"
                    continue

                if not seed:
                    continue
                if db_type == "pg":
                    cnt = runner.fetch_scalar(f'SELECT COUNT(*) FROM "{schema}"."{tbl}"')
                elif db_type == "mysql":
                    cnt = runner.fetch_scalar(f"SELECT COUNT(*) FROM `{tbl}`")
                else:
                    cnt = runner.fetch_scalar(f'SELECT COUNT(*) FROM "{tbl}"')

                real_cols = runner.table_columns(tbl)
                seed_rows = build_seed_rows(t, seed_count, seed_map.get(tbl) or [], id_pools, base_id + ti * 100000, db_type)
                seed_rows, _ = _assign_ids(seed_rows, t, base_id, ti * 100000)
                # 收集本表可用于关联的真实 id（包含已有行与新行）
                short = tbl[2:] if tbl.startswith("t_") else tbl
                key_pool: list[int] = []
                if not existed or seed_rows:
                    key_pool.extend(r["id"] for r in seed_rows if isinstance(r.get("id"), int))
                id_pools[short] = key_pool
                id_pools[tbl] = key_pool

                if cnt > 0 and not force_seed:
                    result["seedSkipped"][tbl] = f"表内已有 {cnt} 条数据，默认跳过测试数据插入（可加 --force-seed 强制追加）"
                    continue

                jdbc_types = {f["columnName"]: str(f.get("jdbcType") or "") for f in t["fields"]}
                ins = 0
                for r in seed_rows:
                    r_filtered = {k: v for k, v in r.items() if k in real_cols}
                    runner.insert_row(tbl, r_filtered, jdbc_types)
                    ins += 1
                result["seedInserted"][tbl] = ins
            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                result["errors"][tbl] = msg
        result["ok"] = not result["errors"]
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="按后端配置自动建业务表并插入测试数据")
    ap.add_argument("--model", required=True, help="model.json 路径（gen_backend 生成）")
    ap.add_argument("--project-root", required=True, help="后端项目根目录")
    ap.add_argument("--module", default="", help="目标业务模块目录（用于读取 resources/sm4.key 与本地 yml）")
    ap.add_argument("--scaffold", default="", help="cloud 或 single")
    ap.add_argument("--ds", default="", help="dynamic-datasource 数据源节点名（如 pgsql-db/sqlite3/mysql-db），默认取 primary")
    ap.add_argument("--sm4-key", default="", help="自定义 sm4.key 文件路径")
    ap.add_argument("--db-type", default="", help="强制数据库类型 pg/mysql/sqlite（默认从配置识别）")
    ap.add_argument("--host", default="", help="覆盖数据库 host")
    ap.add_argument("--port", type=int, default=0, help="覆盖数据库端口")
    ap.add_argument("--database", default="", help="覆盖数据库名")
    ap.add_argument("--schema", default="", help="覆盖 PG schema（默认取 jdbc currentSchema 或 public）")
    ap.add_argument("--user", default="", help="覆盖数据库用户名")
    ap.add_argument("--password", default=None, help="覆盖数据库密码")
    ap.add_argument("--apply-ddl", action="store_true", help="执行 CREATE TABLE IF NOT EXISTS 建表")
    ap.add_argument("--seed", action="store_true", help="插入业务测试数据")
    ap.add_argument("--seed-count", type=int, default=10, help="每表测试数据目标条数（默认 10）")
    ap.add_argument("--seed-file", default="", help="AI 编写的业务示例数据 JSON（键为表名，值为对象数组）")
    ap.add_argument("--force-seed", action="store_true", help="表内已有数据时仍追加测试数据")
    ap.add_argument("--dry-run", action="store_true", help="不连接数据库，仅生成 DDL 和种子 INSERT SQL 预览文件")
    ap.add_argument("--work-dir", default="", help="SQL 与结果输出目录")
    args = ap.parse_args()

    model = json.loads(Path(args.model).read_text(encoding="utf-8"))
    project_root = Path(args.project_root).resolve()
    module = Path(args.module).resolve() if args.module else None
    scaffold = args.scaffold or ("single" if (project_root / "run").is_dir() else "cloud")

    overrides = {"host": args.host, "port": args.port, "database": args.database, "schema": args.schema,
                 "user": args.user, "dbType": args.db_type}
    if args.password is not None:
        overrides["password"] = args.password
    info = discover_datasource(project_root, module, scaffold, ds_name=args.ds,
                               db_type=args.db_type, overrides=overrides, sm4_key_path=args.sm4_key)
    if info["dbType"] == "pg" and not info.get("schema"):
        info["schema"] = "public"

    work_dir = Path(args.work_dir) if args.work_dir else (Path.home() / ".workbuddy/.cache/spring-taybct-code-maker/work" / (module.name if module else "db"))
    res = prepare_database(model, info, apply_ddl=args.apply_ddl, seed=args.seed, seed_count=args.seed_count,
                           seed_map=load_seed_map(args.seed_file), force_seed=args.force_seed,
                           dry_run=args.dry_run, work_dir=work_dir)
    (work_dir / "db-prepare-result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
