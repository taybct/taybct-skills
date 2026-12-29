#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后续需求变更：对比最新 spec.json 与数据库真实表结构，同步修改表结构和数据。

核心能力：
1. 表结构增量演进（绝不 DROP 重建已有表丢数据）：
   - 新表 → CREATE TABLE IF NOT EXISTS（可带索引与初始种子数据）；
   - 新列 → ADD COLUMN（NOT NULL 列先回填默认值再加约束）；
   - 字段改名 → 在 spec 字段里写 "renamedFrom": "旧列名"，执行 RENAME COLUMN（保留原数据）；
   - 类型/长度/精度/可空/注释变更 → ALTER COLUMN（扩长/改可空默认安全执行；缩长/跨类型变更需 --allow-type-change）；
   - 删列 → 默认绝不执行，仅记录到 extraColumnsKept；只有显式 --drop-columns 指定（或 all）且用户确认后才删，
     且删列前自动备份整张表为 <tbl>_bak_<ts>；
   - SQLite 不支持 ALTER COLUMN TYPE / DROP NOT NULL 时，自动走安全表重建（旧表改名保留为 <tbl>_old_<ts> 备份表）。
2. 数据同步（data-rules.json）：
   - 支持参数化语义的 set/where 规则（批量改枚举状态、迁移字段值、清洗旧数据）与受控原始 UPDATE/INSERT 语句；
   - dry-run 预览时用 SELECT COUNT(*) 估算影响行数，--apply 时执行并记录实际影响行数。
3. 测试/演示数据同步（--sync-seed + --seed-file）：
   - 按业务键（--seed-keys t_book:isbn 或自动识别 id/code/isbn/sku）upsert：已存在记录更新变更字段、不存在的插入，
     不删除表中其它记录、不乱改主键 id。
4. 正式 SQL 产物：
   - --apply 执行时把实际执行过的 DDL/DML 写入 <sql-dir>/migrations/V<时间戳>__<名称>.sql 与同名的 _rollback.sql；
   - 默认（不加 --apply）为 dry-run 只读预览，SQL 只写到缓存目录，不污染项目 SQL 目录也不改数据库。
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from db_config import DbRunner, discover_datasource, public_datasource_view, qident, IDENT_RE
from spec_to_model import build_model, column_ddl_type, render_ddl, render_index_ddl, sql_comment
from prepare_database import build_seed_rows, _assign_ids, load_seed_map, _enum_numbers

AUDIT_COLS = {"create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key"}


def sql_literal(v, db_type: str = "pg") -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return ("TRUE" if v else "FALSE") if db_type == "pg" else ("1" if v else "0")
    if isinstance(v, (int, float, Decimal)):
        return str(v)
    if isinstance(v, datetime):
        return f"'{v.strftime('%Y-%m-%d %H:%M:%S')}'"
    if isinstance(v, date):
        return f"'{v.isoformat()}'"
    return f"'{sql_comment(str(v))}'"


def unique_backup_name(runner: DbRunner, base_name: str) -> str:
    name = base_name[:50]
    seq = 2
    while runner.table_exists(name):
        suffix = f"_{seq}"
        name = base_name[:50 - len(suffix)] + suffix
        seq += 1
    return name


def tref(tbl: str, db_type: str, schema: str) -> str:
    if db_type == "pg":
        return f'"{schema}"."{tbl}"'
    return f"{qident(tbl, db_type)}"


def slugify(text: str, default: str = "change") -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(text or "").strip()).strip("_")
    return s[:50] or default


def default_backfill_value(f: dict, db_type: str):
    """新 NOT NULL 列或改为 NOT NULL 时的兜底回填值（优先 spec.defaultValue）。"""
    if f.get("defaultValue") is not None:
        return f["defaultValue"]
    jdbc = str(f.get("jdbcType") or "VARCHAR").upper()
    remark = str(f.get("remark") or "")
    if jdbc in ("DECIMAL", "NUMERIC"):
        return Decimal("0")
    if jdbc in ("BIGINT", "INTEGER", "SMALLINT", "TINYINT"):
        en = _enum_numbers(remark)
        return en[0] if en else 0
    if jdbc == "BOOLEAN":
        return False if db_type == "pg" else 0
    if jdbc == "DATE":
        return "1970-01-01"
    if jdbc in ("TIMESTAMP", "DATETIME"):
        return "1970-01-01 00:00:00"
    if jdbc == "TIME":
        return "00:00:00"
    if jdbc in ("OTHER", "JSON", "JSONB"):
        return "{}" if db_type != "pg" else "{}"
    return ""


def target_canon_type(f: dict, db_type: str) -> str:
    return re.sub(r"\s+", "", column_ddl_type(f, db_type).lower())


def _varchar_len(canon: str):
    m = re.fullmatch(r"varchar\((\d+)\)", canon) or re.fullmatch(r"text\((\d+)\)", canon)
    return int(m.group(1)) if m else (10**9 if canon == "text" else None)


def is_safe_widening(db_type: str, old_canon: str, new_canon: str) -> bool:
    """判断类型变化是否为安全扩宽（不缩长、不跨大类型家族）。"""
    if old_canon == new_canon:
        return True
    # varchar 扩长（含 text -> varchar(n) 视长度而定）
    ol, nl = _varchar_len(old_canon), _varchar_len(new_canon)
    if ol is not None and nl is not None:
        return nl >= ol
    # 整数扩宽 int2 -> int4 -> int8
    int_rank = {"int2": 1, "int4": 2, "int8": 3} if db_type == "pg" else {"smallint": 1, "int": 2, "bigint": 3}
    if old_canon in int_rank and new_canon in int_rank:
        return int_rank[new_canon] >= int_rank[old_canon]
    # numeric(p,s) 精度扩宽且小数位不减少
    m1 = re.fullmatch(r"(?:numeric|decimal)\((\d+),(\d+)\)", old_canon)
    m2 = re.fullmatch(r"(?:numeric|decimal)\((\d+),(\d+)\)", new_canon)
    if m1 and m2:
        p1, s1, p2, s2 = map(int, (*m1.groups(), *m2.groups()))
        return s2 == s1 and (p2 - s2) >= (p1 - s1)
    if old_canon in ("float4", "float") and new_canon in ("float8", "double"):
        return True
    return False


def format_type_change_sql(db_type: str, tbl: str, col: str, ctype: str, nullable: bool,
                           is_pk: bool, f: dict, schema: str) -> str:
    q = lambda s: qident(s, db_type)
    tq = tref(tbl, db_type, schema)
    null_clause = ("NULL" if nullable else "NOT NULL") if not is_pk else "NOT NULL"
    if db_type == "pg":
        stmt = f'ALTER TABLE {tq} ALTER COLUMN {q(col)} TYPE {ctype} USING {q(col)}::{ctype}'
        return stmt
    if db_type == "mysql":
        default_part = ""
        if f.get("defaultValue") is not None:
            default_part = f" DEFAULT {sql_literal(f['defaultValue'], db_type)}"
        return f"ALTER TABLE {tq} MODIFY COLUMN {q(col)} {ctype} {null_clause}{default_part} COMMENT '{sql_comment(f['remark'])}'"
    # sqlite 不会调用单条 MODIFY，走表重建
    return f"-- sqlite rebuild: {tbl}.{col} -> {ctype} {null_clause}"


def format_nullable_sql(db_type: str, tbl: str, col: str, nullable: bool, is_pk: bool, schema: str, f: dict | None = None) -> str:
    if is_pk or db_type == "sqlite":
        return ""
    tq = tref(tbl, db_type, schema)
    qcol = qident(col, db_type)
    if db_type == "pg":
        return f"ALTER TABLE {tq} ALTER COLUMN {qcol} {'DROP NOT NULL' if nullable else 'SET NOT NULL'}"
    if not f:
        raise ValueError("MySQL MODIFY COLUMN 需要字段定义 f")
    ctype = column_ddl_type(f, db_type)
    null_part = "NULL" if nullable else "NOT NULL"
    return f"ALTER TABLE {tq} MODIFY COLUMN {qcol} {ctype} {null_part} COMMENT '{sql_comment(f.get('remark') or '')}'"


def format_comment_sql(db_type: str, tbl: str, col: str, remark: str, schema: str) -> str:
    if db_type == "pg":
        return f"COMMENT ON COLUMN {tref(tbl, db_type, schema)}.{qident(col, db_type)} IS '{sql_comment(remark)}'"
    if db_type == "mysql":
        return ""  # MySQL 列注释随 MODIFY COLUMN 一并维护，避免多余改写
    return ""


def build_add_column_sql(f: dict, db_type: str, schema: str, tbl: str) -> str:
    ctype = column_ddl_type(f, db_type)
    qcol = qident(f["columnName"], db_type)
    # NOT NULL 新列统一带 DEFAULT 添加，避免存量行违反约束；SQLite 原生要求带非空默认
    dv = f.get("defaultValue")
    default_part = f" DEFAULT {sql_literal(dv, db_type)}" if dv is not None else (
        f" DEFAULT {sql_literal(default_backfill_value(f, db_type), db_type)}" if not f["nullable"] and not f["pk"] else ""
    )
    if db_type == "mysql":
        return f"ALTER TABLE {tref(tbl, db_type, schema)} ADD COLUMN {qcol} {ctype}{default_part} COMMENT '{sql_comment(f['remark'])}'"
    null_part = " NOT NULL" if (not f["nullable"] and default_part) else ""
    return f"ALTER TABLE {tref(tbl, db_type, schema)} ADD COLUMN {qcol} {ctype}{null_part}{default_part}"


def build_col_def_for_model_field(f: dict, db_type: str) -> str:
    ctype = column_ddl_type(f, db_type)
    null_sql = "" if (f["nullable"] or f["pk"]) else " NOT NULL"
    default_sql = ""
    if f.get("defaultValue") is not None:
        default_sql = f" DEFAULT {sql_literal(f['defaultValue'], db_type)}"
    elif f["columnName"] == "is_deleted":
        default_sql = " DEFAULT 0"
    elif not f["nullable"] and not f["pk"]:
        default_sql = f" DEFAULT {sql_literal(default_backfill_value(f, db_type), db_type)}"
    return f'{qident(f["columnName"], db_type)} {ctype}{null_sql}{default_sql}'


def build_col_def_for_extra_db_col(col: str, detail: dict) -> str:
    raw_t = detail.get("rawTypeFull") or detail.get("rawType") or "TEXT"
    null_sql = "" if detail.get("nullable", True) else " NOT NULL"
    default_sql = f" DEFAULT {sql_literal(detail['default'], 'sqlite')}" if detail.get("default") is not None else ""
    return f"{qident(col, 'sqlite')} {raw_t}{null_sql}{default_sql}"


def pick_seed_key(rows: list[dict], explicit_key: str = "") -> str:
    if explicit_key:
        return explicit_key
    if not rows:
        return "id"
    keys = list(rows[0].keys())
    if "id" in keys:
        return "id"
    for cand in ("code", "isbn", "sku", "no", "item_code", "goods_code", "username"):
        if cand in keys:
            return cand
    for k in keys:
        if k not in AUDIT_COLS:
            return k
    return keys[0]


def upsert_seed_rows(runner: DbRunner, t: dict, rows: list[dict], seed_key: str, base_id: int,
                     apply: bool, sql_lines: list[str]) -> tuple[int, int]:
    """按业务键对 seed.json 中的显式示例行做 upsert（只处理 seed.json 给出的行，不动其它业务数据）。"""
    db_type = runner.db_type
    schema = runner.schema
    tbl = t["tableName"]
    real_cols = runner.table_columns(tbl)
    from spec_to_model import to_snake
    seed_key = to_snake(seed_key) if seed_key else ""
    jdbc_types = {f["columnName"]: str(f.get("jdbcType") or "") for f in t["fields"]}
    field_by_col = {f["columnName"]: f for f in t["fields"]}

    def map_keys(r: dict) -> dict:
        out = {}
        from spec_to_model import to_snake
        for k, v in r.items():
            sn = to_snake(k)
            if sn in real_cols:
                out[sn] = v
            elif k in real_cols:
                out[k] = v
        return out

    updated, inserted = 0, 0
    id_offset = 0
    for idx, raw_r in enumerate(rows):
        r = map_keys(raw_r)
        match_col = seed_key if seed_key in real_cols else ("id" if "id" in real_cols else "")
        existing_pk = None
        if match_col and r.get(match_col) is not None:
            sel = f"SELECT id FROM {tref(tbl, db_type, schema)} WHERE {qident(match_col, db_type)} = {sql_literal(r[match_col], db_type)} LIMIT 1"
            res = runner._run_pg(sel) if db_type == "pg" else runner.execute(sel).fetchall()
            if res:
                existing_pk = res[0][0]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if existing_pk is not None:
            # 不覆盖主键 id；只更新 seed.json 显式给出的业务字段 + update_time
            set_items = []
            for k, v in r.items():
                if k == "id" or k in ("create_user", "create_time"):
                    continue
                set_items.append(f"{qident(k, db_type)} = {sql_literal(v, db_type)}")
            if "update_time" in real_cols:
                set_items.append(f"{qident('update_time', db_type)} = {sql_literal(now_str, db_type)}")
            if set_items:
                up_sql = f"UPDATE {tref(tbl, db_type, schema)} SET {', '.join(set_items)} WHERE {qident('id', db_type)} = {sql_literal(existing_pk, db_type)}"
                sql_lines.append(up_sql + ";")
                if apply:
                    runner.execute(up_sql)
            updated += 1
        else:
            # 补齐 NOT NULL 业务字段，避免插入违反非空约束；生成新唯一 Long id 与审计字段
            full_r = {}
            for f in t["fields"]:
                c = f["columnName"]
                if c == "id":
                    continue
                if c in r:
                    full_r[c] = r[c]
                elif c in AUDIT_COLS:
                    if c in ("create_user", "update_user"):
                        full_r[c] = 1
                    elif c in ("create_time", "update_time"):
                        full_r[c] = now_str if db_type != "pg" else datetime.now().replace(microsecond=0)
                    elif c == "is_deleted":
                        full_r[c] = 0
                    elif c == "unique_key":
                        full_r[c] = 0
                elif not f["nullable"]:
                    full_r[c] = default_backfill_value(f, db_type) if f.get("defaultValue") is not None else build_seed_rows(
                        t, 1, [r], {}, 0, db_type
                    )[0].get(c, default_backfill_value(f, db_type))
            if "id" in real_cols:
                full_r["id"] = int(base_id) + id_offset
            id_offset += 1
            # 输出可部署 SQL 文本
            cols_sql = ", ".join(qident(c, db_type) for c in full_r.keys())
            vals_sql = ", ".join(sql_literal(v, db_type) for v in full_r.values())
            sql_lines.append(f"INSERT INTO {tref(tbl, db_type, schema)} ({cols_sql}) VALUES ({vals_sql});")
            if apply:
                clean_r = {k: v for k, v in full_r.items() if k in real_cols}
                runner.insert_row(tbl, clean_r, jdbc_types)
            inserted += 1
    return updated, inserted


def run_data_rules(runner: DbRunner, data_rules: list[dict], apply: bool) -> tuple[list[dict], list[str], list[str]]:
    """执行或预估 data-rules 影响，返回 (规则报告, 正向SQL行, 回滚SQL行)。"""
    reports, fwd_sql, rb_sql = [], [], []
    db_type, schema = runner.db_type, runner.schema
    for i, rule in enumerate(data_rules or []):
        idx_label = f"rule-{i + 1}"
        rep = {"index": i + 1, "comment": str(rule.get("comment") or rule.get("desc") or "")}
        try:
            rollback_sql_text = str(rule.get("rollback") or rule.get("rollbackSql") or "").strip()
            if rule.get("sql"):
                raw_sql = str(rule["sql"]).strip().rstrip(";")
                if ";" in raw_sql:
                    raise ValueError("data-rules 单条 sql 不允许包含多条语句（分号）")
                upper = raw_sql.upper()
                if any(k in upper for k in ("DROP ", "TRUNCATE ", "ALTER ", "RENAME ")):
                    raise ValueError("data-rules 禁止包含 DROP/TRUNCATE/ALTER/RENAME 等结构语句（请用表结构迁移功能）")
                if upper.startswith("DELETE") and not rule.get("allowDelete"):
                    raise ValueError("data-rules 的 DELETE 语句需显式设置 allowDelete=true 并经用户确认")
                if not (upper.startswith("UPDATE") or upper.startswith("INSERT") or upper.startswith("DELETE")):
                    raise ValueError("data-rules 的 sql 只支持 UPDATE / INSERT / DELETE")
                fwd_sql.append(f"-- data-rule {idx_label}: {rep['comment']}\n{raw_sql};")
                rb_sql.append(f"-- data-rule {idx_label} 回滚: {rollback_sql_text or '（未提供反向 SQL，可从迁移前备份表恢复）'}" + (";" if rollback_sql_text and not rollback_sql_text.endswith(";") else ""))
                affected = None
                if apply:
                    if db_type == "pg":
                        # pg8000 native 无 rowcount，先用 CTE 统计受影响行数再提交
                        wrapped = f"WITH _aff AS ({raw_sql}" + " RETURNING 1) SELECT COUNT(*) FROM _aff" if " returning " not in f" {raw_sql.lower()}" else ""
                        if wrapped:
                            affected = runner.fetch_scalar(wrapped)
                        else:
                            runner.execute(raw_sql)
                            affected = None
                    else:
                        cur = runner.execute(raw_sql)
                        affected = getattr(cur, "rowcount", None) if cur is not None else affected
                elif upper.startswith("UPDATE") and rule.get("table") and " WHERE " in f" {upper}":
                    m_where = re.search(r"\bWHERE\b(.*)$", raw_sql, re.I | re.S)
                    if m_where and runner.table_exists(str(rule["table"])):
                        affected = runner.fetch_scalar(
                            f"SELECT COUNT(*) FROM {tref(str(rule['table']), db_type, schema)} WHERE {m_where.group(1)}"
                        )
                        rep["estimated"] = True
                rep["sql"] = raw_sql
                rep["affectedRows"] = affected
            else:
                tbl = str(rule.get("table") or "")
                if not IDENT_RE.match(tbl) or not runner.table_exists(tbl):
                    raise ValueError(f"目标表不存在或表名非法: {tbl}")
                set_map = rule.get("set") or {}
                if not set_map and not rule.get("setSql"):
                    raise ValueError("规则缺少 set 或 setSql")
                where = str(rule.get("where") or "1=1").strip()
                if ";" in where:
                    raise ValueError("where 条件不允许包含分号")
                parts = [f"{qident(k, db_type)} = {sql_literal(v, db_type)}" for k, v in set_map.items() if IDENT_RE.match(k)]
                for k, v in (rule.get("setSql") or {}).items():
                    if IDENT_RE.match(k):
                        parts.append(f"{qident(k, db_type)} = {v}")
                tq = tref(tbl, db_type, schema)
                up_sql = f"UPDATE {tq} SET {', '.join(parts)} WHERE {where}"
                fwd_sql.append(f"-- data-rule {idx_label}: {rep['comment']}\n{up_sql};")
                if rollback_sql_text:
                    rb_sql.append(rollback_sql_text.rstrip(";") + ";")
                else:
                    rb_sql.append(f"-- data-rule {idx_label}（表 {tbl}）反向恢复未提供 rollback，可用备份表/快照还原：{up_sql}")
                affected = runner.fetch_scalar(f"SELECT COUNT(*) FROM {tq} WHERE {where}")
                rep["estimated"] = not apply
                if apply:
                    runner.execute(up_sql)
                rep["table"] = tbl
                rep["sql"] = up_sql
                rep["affectedRows"] = affected
        except Exception as e:  # noqa: BLE001
            rep["error"] = f"{type(e).__name__}: {e}"
        reports.append(rep)
    return reports, fwd_sql, rb_sql


def sqlite_rebuild_table(runner: DbRunner, t: dict, db_cols: dict[str, dict],
                         keep_extra_cols: set[str], new_cols: set[str], schema: str,
                         ts: str, apply: bool, fwd_sql: list[str], rb_sql: list[str],
                         preserved_details: dict[str, dict] | None = None) -> str:
    """SQLite 表结构重建（用于改类型/改必填/确认删列），旧表改名保留备份，绝不直接丢数据。

    preserved_details: 因缩容/跨类型被跳过变更的列，保持数据库原有列定义与可空性，绝不混入新表目标定义。
    """
    tbl = t["tableName"]
    tmp_tbl = unique_backup_name(runner, f"{tbl}__mig_tmp") if runner.table_exists(f"{tbl}__mig_tmp") else f"{tbl}__mig_tmp"
    old_tbl = unique_backup_name(runner, f"{tbl}_old_{ts}")
    preserved_details = preserved_details or {}
    model_fields = {f["columnName"]: f for f in t["fields"]}
    col_defs = []
    for f in t["fields"]:
        if f["columnName"] in preserved_details:
            col_defs.append(build_col_def_for_extra_db_col(f["columnName"], preserved_details[f["columnName"]]))
        else:
            col_defs.append(build_col_def_for_model_field(f, "sqlite"))
    for ec in sorted(keep_extra_cols):
        col_defs.append(build_col_def_for_extra_db_col(ec, db_cols[ec]))
    pks = [model_fields[c]["columnName"] for c in model_fields if model_fields[c]["pk"]] or ["id"]
    col_defs.append(f"PRIMARY KEY ({', '.join(qident(p, 'sqlite') for p in pks)})")
    create_tmp = f'CREATE TABLE {qident(tmp_tbl, "sqlite")} (\n  ' + ",\n  ".join(col_defs) + "\n)"
    insert_cols = []
    select_exprs = []
    for f in t["fields"]:
        c = f["columnName"]
        insert_cols.append(qident(c, "sqlite"))
        if c in db_cols:
            expr = qident(c, "sqlite")
            target_nullable = preserved_details[c].get("nullable", True) if c in preserved_details else f["nullable"]
            if not target_nullable and not f["pk"]:
                expr = f"COALESCE({expr}, {sql_literal(default_backfill_value(f, 'sqlite'), 'sqlite')})"
            select_exprs.append(expr)
        else:
            bf = default_backfill_value(f, "sqlite") if not f["nullable"] else f.get("defaultValue")
            select_exprs.append(sql_literal(bf, "sqlite"))
    for ec in sorted(keep_extra_cols):
        insert_cols.append(qident(ec, "sqlite"))
        select_exprs.append(qident(ec, "sqlite"))
    copy_sql = f"INSERT INTO {qident(tmp_tbl, 'sqlite')} ({', '.join(insert_cols)}) SELECT {', '.join(select_exprs)} FROM {qident(tbl, 'sqlite')}"
    drop_tmp_old = f'ALTER TABLE {qident(tbl, "sqlite")} RENAME TO {qident(old_tbl, "sqlite")}'
    rename_new = f'ALTER TABLE {qident(tmp_tbl, "sqlite")} RENAME TO {qident(tbl, "sqlite")}'
    idx_sqls = render_index_ddl(t.get("indexes"), tbl, "sqlite", schema)

    fwd_sql.extend([f"-- [SQLite 安全表重建] {tbl} -> 旧表备份为 {old_tbl}", create_tmp + ";", copy_sql + ";",
                    drop_tmp_old + ";", rename_new + ";"] + idx_sqls)
    rb_sql.extend([
        f"-- 回滚 SQLite 重建 {tbl}（恢复原表 {old_tbl}）",
        f'DROP TABLE IF EXISTS {qident(tbl, "sqlite")};',
        f'ALTER TABLE {qident(old_tbl, "sqlite")} RENAME TO {qident(tbl, "sqlite")};',
    ])
    if apply:
        runner.execute(f'DROP TABLE IF EXISTS {qident(tmp_tbl, "sqlite")}')
        runner.execute(create_tmp)
        runner.execute(copy_sql)
        runner.execute(drop_tmp_old)
        runner.execute(rename_new)
        for s in idx_sqls:
            runner.run_statements(s)
    return old_tbl


def run_migration(args) -> dict:
    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    project_root = Path(args.project_root).resolve()
    module = Path(args.module).resolve() if args.module else None
    scaffold = args.scaffold or ("single" if (project_root / "run").is_dir() else "cloud")

    overrides = {"host": args.host, "port": args.port, "database": args.database, "schema": args.schema, "user": args.user}
    if args.password is not None:
        overrides["password"] = args.password
    if args.no_backend_config:
        bt = args.db_type or "sqlite" if args.sqlite_path else (args.db_type or "pg")
        info = {
            "dbType": bt, "host": args.host or "127.0.0.1", "port": args.port or (3306 if bt == "mysql" else 5432),
            "database": args.database or "taybct", "schema": args.schema or ("public" if bt == "pg" else ""),
            "user": args.user or ("postgres" if bt == "pg" else "root"), "password": args.password or "",
            "sqlitePath": str(Path(args.sqlite_path).resolve()) if args.sqlite_path else "",
            "dsName": "(cli-overrides)", "jdbcUrl": "", "sourceFiles": [], "warnings": [],
        }
    else:
        info = discover_datasource(project_root, module, scaffold, ds_name=args.ds, db_type=args.db_type,
                                   overrides=overrides, sm4_key_path=args.sm4_key)
    if args.sqlite_path:
        info["sqlitePath"] = str(Path(args.sqlite_path).resolve())
        info["dbType"] = "sqlite"
    db_type = info["dbType"]
    schema = info.get("schema") or "public"
    apply = bool(args.apply)
    ts = datetime.now().strftime("%Y%m%d%H%M%S")

    base_pkg = args.base_package or "io.github.taybct.module.business"
    model = build_model(spec, base_pkg, args.author, args.strip_prefix, not args.no_audit)

    drop_set_all = args.drop_columns.strip().lower() == "all"
    drop_set = {x.strip() for x in args.drop_columns.split(",") if x.strip() and x.strip().lower() != "all"}

    work_dir = Path(args.work_dir).resolve() if args.work_dir else (
        Path.home() / ".workbuddy/.cache/spring-taybct-code-maker/work" / (module.name if module else "db")
    )
    work_dir.mkdir(parents=True, exist_ok=True)
    model_out = Path(args.model_out).resolve() if args.model_out else work_dir / "model-after-migrate.json"
    model_out.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")

    sql_dir = Path(args.sql_dir).resolve() if args.sql_dir else (project_root / "sql" / "business")
    if apply:
        out_sql_dir = sql_dir / "migrations"
    else:
        out_sql_dir = work_dir / "migration-preview"
    out_sql_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.name, "change")
    fwd_path = out_sql_dir / f"V{ts}__{slug}.sql"
    seq = 2
    while fwd_path.exists():
        fwd_path = out_sql_dir / f"V{ts}__{slug}_{seq}.sql"
        seq += 1
    rb_path = fwd_path.with_name(fwd_path.stem + "_rollback.sql")

    res = {
        "ok": True,
        "applied": apply,
        "dryRun": not apply,
        "datasource": public_datasource_view(info),
        "tablesCreated": [],
        "tablesAltered": [],
        "addedColumns": {},
        "renamedColumns": {},
        "alteredColumns": {},
        "droppedColumns": {},
        "extraColumnsKept": {},
        "riskyChangesSkipped": [],
        "backfilledRows": {},
        "dataRules": [],
        "seedUpdated": {},
        "seedInserted": {},
        "backupTables": {},
        "warnings": list(info.get("warnings") or []),
        "errors": {},
        "sqlFile": str(fwd_path),
        "rollbackSqlFile": str(rb_path),
        "modelJson": str(model_out),
    }

    fwd_sql: list[str] = []
    rb_sql: list[str] = [
        f"-- 回滚脚本: 对应 {fwd_path.name}",
        "-- 说明：DDL/DML 回滚为尽力生成；删列/改类型前已自动备份表，重大数据恢复优先从备份表还原。",
        "",
    ]
    seed_map = load_seed_map(args.seed_file)
    seed_keys_map = {}
    for part in (args.seed_keys or "").split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            seed_keys_map[k.strip()] = v.strip()

    with DbRunner(info) as runner:
        base_id = (int(time.time() * 1000) - 1700000000000) * 1000
        id_pools: dict[str, list[int]] = {}
        model_tables = model["tables"]

        for ti, t in enumerate(model_tables):
            tbl = t["tableName"]
            try:
                existed = runner.table_exists(tbl)
                if not existed:
                    ddl = render_ddl({"tables": [t]}, db_type, schema)
                    fwd_sql.append(f"-- 新增业务表 {tbl}\n{ddl}")
                    if apply:
                        runner.run_statements(ddl)
                    res["tablesCreated"].append(tbl)
                    # 新表回滚脚本：提示 DROP（由用户确认后使用）
                    rb_sql.append(f"-- 回滚新建表（确认该表无其它业务数据后执行）:\n-- DROP TABLE {tref(tbl, db_type, schema)};")
                    # 新表默认按 seed 逻辑初始化演示数据（若提供了 seed.json 或开启 --seed）
                    if args.seed or tbl in seed_map:
                        rows = build_seed_rows(t, args.seed_count, seed_map.get(tbl) or [], id_pools, base_id + ti * 100000, db_type)
                        rows, new_ids = _assign_ids(rows, t, base_id, ti * 100000)
                        key_pool = [r["id"] for r in rows if isinstance(r.get("id"), int)] if "id" in runner.table_columns(tbl) else []
                        short = tbl[2:] if tbl.startswith("t_") else tbl
                        id_pools[short] = key_pool
                        id_pools[tbl] = key_pool
                        ins = 0
                        for r in rows:
                            real_c = runner.table_columns(tbl)
                            rr = {k: v for k, v in r.items() if k in real_c}
                            cols_sql = ", ".join(qident(k, db_type) for k in rr.keys())
                            vals_sql = ", ".join(sql_literal(v, db_type) for v in rr.values())
                            fwd_sql.append(f"INSERT INTO {tref(tbl, db_type, schema)} ({cols_sql}) VALUES ({vals_sql});")
                            if apply:
                                runner.insert_row(tbl, rr, {f["columnName"]: f.get("jdbcType", "") for f in t["fields"]})
                            ins += 1
                        res["seedInserted"][tbl] = ins
                    continue

                # ---- 已存在表：计算列级 diff ----
                db_cols = runner.table_columns_detail(tbl)
                spec_fields = {f["columnName"]: f for f in t["fields"]}
                altered_details: list[str] = []

                # 1) 显式字段改名（renamedFrom）
                for new_col, f in spec_fields.items():
                    old_col = f.get("renamedFrom") or ""
                    if not old_col or old_col == new_col:
                        continue
                    if old_col in db_cols and new_col not in db_cols:
                        ctype = column_ddl_type(f, db_type)
                        q_old, q_new = qident(old_col, db_type), qident(new_col, db_type)
                        if db_type == "mysql":
                            null_c = "NULL" if f["nullable"] else "NOT NULL"
                            rn_sql = f"ALTER TABLE {tref(tbl, db_type, schema)} CHANGE COLUMN {q_old} {q_new} {ctype} {null_c} COMMENT '{sql_comment(f['remark'])}'"
                            rb_rn = f"ALTER TABLE {tref(tbl, db_type, schema)} CHANGE COLUMN {q_new} {q_old} {ctype} {null_c} COMMENT '{sql_comment(f['remark'])}'"
                        else:
                            rn_sql = f"ALTER TABLE {tref(tbl, db_type, schema)} RENAME COLUMN {q_old} TO {q_new}"
                            rb_rn = f"ALTER TABLE {tref(tbl, db_type, schema)} RENAME COLUMN {q_new} TO {q_old}"
                        fwd_sql.append(f"-- 字段改名保留数据: {tbl}.{old_col} -> {new_col}\n{rn_sql};")
                        rb_sql.insert(2, rb_rn + ";")
                        res["renamedColumns"].setdefault(tbl, []).append({"from": old_col, "to": new_col})
                        altered_details.append(f"rename {old_col}->{new_col}")
                        if apply:
                            runner.execute(rn_sql)
                        # 同步内存视图
                        detail = dict(db_cols.pop(old_col))
                        db_cols[new_col] = detail
                    elif old_col in db_cols and new_col in db_cols:
                        res["warnings"].append(f"{tbl}: renamedFrom={old_col} 与新列 {new_col} 同时存在于数据库，跳过改名")

                # 2) 新增列
                new_col_names: set[str] = set()
                for col, f in spec_fields.items():
                    if col in db_cols:
                        continue
                    add_sql = build_add_column_sql(f, db_type, schema, tbl)
                    fwd_sql.append(f"-- 新增字段: {tbl}.{col} ({f['remark']})\n{add_sql};")
                    # 估算需要回填的存量行数
                    total_cnt = runner.fetch_scalar(f"SELECT COUNT(*) FROM {tref(tbl, db_type, schema)}")
                    if not f["nullable"] and f.get("defaultValue") is None and total_cnt > 0:
                        bf_sql = f"UPDATE {tref(tbl, db_type, schema)} SET {qident(col, db_type)} = {sql_literal(default_backfill_value(f, db_type), db_type)} WHERE {qident(col, db_type)} IS NULL"
                        fwd_sql.append(bf_sql + ";")
                        if apply:
                            runner.execute(bf_sql)
                        res["backfilledRows"][tbl] = res["backfilledRows"].get(tbl, 0) + total_cnt
                    if db_type == "pg" and f["remark"]:
                        c_sql = format_comment_sql(db_type, tbl, col, f["remark"], schema)
                        fwd_sql.append(c_sql + ";")
                    rb_sql.insert(2, f'ALTER TABLE {tref(tbl, db_type, schema)} DROP COLUMN {qident(col, db_type)};')
                    res["addedColumns"].setdefault(tbl, []).append(col)
                    new_col_names.add(col)
                    altered_details.append(f"add {col}")
                    if apply:
                        runner.run_statements(add_sql)
                    # 内存视图补上新列（canonType 取目标类型，nullable 取目标）
                    ctype = target_canon_type(f, db_type)
                    db_cols[col] = {"canonType": ctype, "nullable": f["nullable"], "remark": f["remark"], "length": f.get("columnLength", 0)}

                # 3) 已有列类型/长度/可空/注释变更
                sqlite_rebuild_needed = False
                preserved_details: dict[str, dict] = {}
                for col, f in spec_fields.items():
                    if col not in db_cols or col in new_col_names:
                        continue
                    f_model_check = dict(f)
                    # decimal 默认精度对齐
                    old_canon = re.sub(r"\s+", "", str(db_cols[col].get("canonType") or "").lower())
                    new_canon = target_canon_type(f_model_check, db_type)
                    changes: list[str] = []
                    type_changed = old_canon != new_canon
                    nullable_changed = (not f["pk"]) and (bool(db_cols[col]["nullable"]) != bool(f["nullable"]))

                    if type_changed:
                        safe = is_safe_widening(db_type, old_canon, new_canon)
                        if not safe and not args.allow_type_change:
                            msg = f"{tbl}.{col}: {old_canon} -> {new_canon} 属缩容或跨类型变更，未开启 --allow-type-change 已跳过"
                            res["riskyChangesSkipped"].append({"table": tbl, "column": col, "from": old_canon, "to": new_canon, "reason": msg})
                            res["warnings"].append(msg)
                            fwd_sql.append(f"-- [需确认后加 --allow-type-change 执行] {tbl}.{col}: {old_canon} -> {new_canon}")
                            preserved_details[col] = db_cols[col]
                        else:
                            if db_type == "sqlite":
                                sqlite_rebuild_needed = True
                            else:
                                alter_sql = format_type_change_sql(db_type, tbl, col, column_ddl_type(f, db_type), f["nullable"], f["pk"], f, schema)
                                fwd_sql.append(f"-- 修改列类型: {tbl}.{col} {old_canon} -> {new_canon}\n{alter_sql};")
                                if apply:
                                    # 改类型前先备份受影响数据
                                    bak = unique_backup_name(runner, f"{tbl}_bak_{ts}")
                                    if bak not in (res["backupTables"].get(tbl) or []):
                                        bsql = f"CREATE TABLE {tref(bak, db_type, schema)} AS SELECT * FROM {tref(tbl, db_type, schema)}"
                                        fwd_sql.append(bsql + ";")
                                        runner.execute(bsql)
                                        res["backupTables"].setdefault(tbl, []).append(bak)
                                        rb_sql.insert(2, f"-- 原表备份: {tref(bak, db_type, schema)}")
                                    runner.execute(alter_sql)
                            changes.append(f"type {old_canon}->{new_canon}")
                            altered_details.append(f"{col}: type")

                    if nullable_changed:
                        if db_type == "sqlite":
                            sqlite_rebuild_needed = True
                        else:
                            if not f["nullable"]:
                                bf_val = default_backfill_value(f, db_type)
                                bf_sql = f"UPDATE {tref(tbl, db_type, schema)} SET {qident(col, db_type)} = {sql_literal(bf_val, db_type)} WHERE {qident(col, db_type)} IS NULL"
                                affected = runner.fetch_scalar(f"SELECT COUNT(*) FROM {tref(tbl, db_type, schema)} WHERE {qident(col, db_type)} IS NULL")
                                fwd_sql.append(f"-- 必填约束前先回填 NULL 值: {tbl}.{col}\n{bf_sql};")
                                if apply and affected:
                                    runner.execute(bf_sql)
                                if affected:
                                    res["backfilledRows"][tbl] = res["backfilledRows"].get(tbl, 0) + affected
                            nsql = format_nullable_sql(db_type, tbl, col, f["nullable"], f["pk"], schema, f)
                            if nsql:
                                fwd_sql.append(nsql + ";")
                                rb_sql.insert(2, format_nullable_sql(db_type, tbl, col, not f["nullable"], f["pk"], schema, f) + ";")
                                if apply:
                                    runner.execute(nsql)
                        changes.append(f"nullable {db_cols[col]['nullable']}->{f['nullable']}")
                        altered_details.append(f"{col}: nullable")

                    # 注释同步（PG 对比真实注释；MySQL 随列变更或单独补 MODIFY）
                    if f["remark"] and not db_cols[col].get("remark") and db_type == "pg":
                        cs = format_comment_sql(db_type, tbl, col, f["remark"], schema)
                        fwd_sql.append(cs + ";")
                        if apply:
                            runner.execute(cs)
                    elif f["remark"] and db_cols[col].get("remark") and db_cols[col]["remark"] != f["remark"] and db_type == "pg":
                        cs = format_comment_sql(db_type, tbl, col, f["remark"], schema)
                        fwd_sql.append(cs + ";")
                        if apply:
                            runner.execute(cs)
                        changes.append("comment")
                    if changes:
                        res["alteredColumns"].setdefault(tbl, []).append({"column": col, "changes": changes})

                # 4) 处理数据库多余列（默认保留绝不删，除非 --drop-columns 显式授权）
                extra_cols = sorted(set(db_cols.keys()) - set(spec_fields.keys()))
                drop_cols_for_tbl = set()
                # --drop-columns 精确匹配：支持 "col"、"table.col" 或 "all"（默认全部保留不删）
                for ec in extra_cols:
                    matched = drop_set_all or ec in drop_set or f"{tbl}.{ec}" in drop_set
                    if not matched:
                        continue
                    drop_cols_for_tbl.add(ec)
                    fwd_sql.append(f"-- [用户已确认删列] {tbl}.{ec}")
                    if db_type != "sqlite":
                        bak = unique_backup_name(runner, f"{tbl}_bak_{ts}")
                        if not any(b == bak for b in (res["backupTables"].get(tbl) or [])):
                            bsql = f"CREATE TABLE {tref(bak, db_type, schema)} AS SELECT * FROM {tref(tbl, db_type, schema)}"
                            fwd_sql.append(bsql + ";")
                            rb_sql.insert(2, f"-- 删列前整表备份在: {tref(bak, db_type, schema)}")
                            if apply:
                                runner.execute(bsql)
                            res["backupTables"].setdefault(tbl, []).append(bak)
                        dsql = f"ALTER TABLE {tref(tbl, db_type, schema)} DROP COLUMN {qident(ec, db_type)}"
                        fwd_sql.append(dsql + ";")
                        rb_sql.insert(2, f"-- 从备份表恢复列 {ec} 数据（结构需手工 ADD COLUMN 后从 {bak} UPDATE 回填）")
                        if apply:
                            runner.execute(dsql)
                    else:
                        sqlite_rebuild_needed = True
                    res["droppedColumns"].setdefault(tbl, []).append(ec)
                    altered_details.append(f"drop {ec}")
                # 重新计算非删除保留的 extra 列列表
                res["extraColumnsKept"][tbl] = [c for c in extra_cols if c not in drop_cols_for_tbl]
                if not res["extraColumnsKept"][tbl]:
                    res["extraColumnsKept"].pop(tbl, None)

                # 5) SQLite 表重建（处理改类型/改必填/确认删列）
                if db_type == "sqlite" and sqlite_rebuild_needed:
                    keep_extra = set(res.get("extraColumnsKept", {}).get(tbl, []))
                    old_tbl_name = sqlite_rebuild_table(runner, t, db_cols, keep_extra, new_col_names, schema, ts, apply, fwd_sql, rb_sql, preserved_details=preserved_details)
                    res["backupTables"].setdefault(tbl, []).append(old_tbl_name)
                    altered_details.append("sqlite-rebuild")

                # 6) 索引补齐（幂等）
                idx_sqls = render_index_ddl(t.get("indexes"), tbl, db_type, schema)
                if idx_sqls:
                    fwd_sql.append("\n".join(idx_sqls))
                    if apply:
                        runner.run_statements("\n".join(s.rstrip(";") for s in idx_sqls))

                if altered_details:
                    if tbl not in res["tablesAltered"]:
                        res["tablesAltered"].append(tbl)

                # 7) 已有表种子数据同步（--sync-seed：仅同步 seed.json 给出的行，按业务键 upsert）
                if args.sync_seed and (tbl in seed_map or args.seed_file):
                    rows = seed_map.get(tbl) or []
                    if rows:
                        from spec_to_model import to_snake
                        skey = to_snake(pick_seed_key(rows, seed_keys_map.get(tbl, "")))
                        real_cols_now = runner.table_columns(tbl)
                        if skey not in real_cols_now:
                            skey = "id" if "id" in real_cols_now else ""
                        fwd_sql.append(f"-- 同步种子数据: {tbl}（按 {skey or '追加'} 匹配 upsert）")
                        upd, ins = upsert_seed_rows(runner, t, rows, skey, base_id + ti * 1000000, apply, fwd_sql)
                        if upd:
                            res["seedUpdated"][tbl] = upd
                        if ins:
                            res["seedInserted"][tbl] = res["seedInserted"].get(tbl, 0) + ins
            except Exception as e:  # noqa: BLE001
                res["errors"][tbl] = f"{type(e).__name__}: {e}"

        # 8) 执行数据迁移规则（放在列变更之后，确保新列/改名已就绪）
        if args.data_rules:
            data_rules = json.loads(Path(args.data_rules).read_text(encoding="utf-8"))
            rules_list = data_rules.get("rules") if isinstance(data_rules, dict) else data_rules
            if not isinstance(rules_list, list):
                res["errors"]["__data_rules__"] = "data-rules.json 必须是数组或含 rules 数组的对象"
            else:
                reps, rfwd, rrb = run_data_rules(runner, rules_list, apply)
                res["dataRules"] = reps
                fwd_sql.extend(rfwd)
                rb_sql.extend(reversed(rrb))
                for r in reps:
                    if r.get("error"):
                        res["errors"][f"dataRule#{r['index']}"] = r["error"]

    header_lines = [
        f"-- 增量变更 SQL ({'已执行' if apply else 'DRY-RUN 预览，尚未执行到数据库'})",
        f"-- 数据源: {db_type} | 库: {info.get('database')} | schema: {schema} | 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    fwd_path.write_text("\n".join(header_lines) + "\n\n".join(fwd_sql) + "\n", encoding="utf-8")
    rb_path.write_text("\n".join(rb_sql) + "\n", encoding="utf-8")

    res["ok"] = not res["errors"]
    res_file = work_dir / ("migrate-result.json" if apply else "migrate-preview-result.json")
    res["resultFile"] = str(res_file)
    res_file.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="后续需求变更：同步修改业务表结构、业务数据与测试数据（默认 dry-run 预览，--apply 才执行）")
    ap.add_argument("--spec", required=True, help="最新需求对应的完整表结构 JSON（格式同 gen_backend --spec，支持字段 renamedFrom/defaultValue/precision/scale 与表 indexes）")
    ap.add_argument("--project-root", required=True, help="后端项目根目录")
    ap.add_argument("--module", default="", help="目标业务模块目录（用于读取 sm4.key 与本地配置）")
    ap.add_argument("--scaffold", default="", help="cloud 或 single")
    ap.add_argument("--ds", default="", help="dynamic-datasource 数据源节点名（默认取后端配置 primary）")
    ap.add_argument("--db-type", default="", help="数据库类型 pg/mysql/sqlite（默认从后端配置识别）")
    ap.add_argument("--sm4-key", default="", help="sm4.key 路径（配置密码 ENC(...) 解密失败时指定）")
    ap.add_argument("--sqlite-path", default="", help="覆盖 SQLite 数据库文件路径")
    ap.add_argument("--host", default="")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--database", default="")
    ap.add_argument("--schema", default="")
    ap.add_argument("--user", default="")
    ap.add_argument("--password", default=None)
    ap.add_argument("--no-backend-config", action="store_true")
    ap.add_argument("--apply", action="store_true", help="实际执行迁移；不加该参数默认 dry-run 只读预览并生成预览 SQL")
    ap.add_argument("--drop-columns", default="", help="允许删除的列：all 或逗号分隔的 table.col / col（默认绝不删列；删除前自动备份整表）")
    ap.add_argument("--allow-type-change", action="store_true", help="允许执行缩长/跨类型变更（默认跳过此类高风险变更，仍先做整表备份）")
    ap.add_argument("--data-rules", default="", help="数据刷写规则 JSON 文件路径（update 枚举值/迁移字段/清洗历史数据）")
    ap.add_argument("--seed-file", default="", help="最新业务示例数据 JSON（新表初始化用）")
    ap.add_argument("--sync-seed", action="store_true", help="将 --seed-file 中的示例行按业务键 upsert 同步到已存在的表（不删除其它数据）")
    ap.add_argument("--seed", action="store_true", help="对本次新建表自动补齐种子数据")
    ap.add_argument("--seed-count", type=int, default=10, help="新建表自动种子条数（默认 10；--sync-seed 不受此参数影响，只处理 seed.json 行）")
    ap.add_argument("--seed-keys", default="", help="指定每表业务匹配键，如 't_book:isbn,t_goods:sku'（默认自动识别 id/code/isbn/sku）")
    ap.add_argument("--sql-dir", default="", help="项目 SQL 目录（默认 <project-root>/sql/business），迁移脚本写到其 migrations 子目录")
    ap.add_argument("--name", default="change", help="迁移名称标识（用于文件名 V<时间戳>__<name>.sql）")
    ap.add_argument("--work-dir", default="", help="缓存输出目录（预览 SQL、model-after-migrate.json、结果 JSON）")
    ap.add_argument("--model-out", default="", help="迁移后的 model.json 输出路径（供前端重生成使用）")
    ap.add_argument("--base-package", default="")
    ap.add_argument("--author", default="xijieyin")
    ap.add_argument("--strip-prefix", default="t_")
    ap.add_argument("--no-audit", action="store_true")
    args = ap.parse_args()

    try:
        res = run_migration(args)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
