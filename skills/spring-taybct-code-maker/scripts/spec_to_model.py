#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把用户需求描述转换后的 JSON 表结构规格转成 MyBatisX model.json，并可生成建表 DDL。

适用场景：需求提出的业务表在数据库里还不存在（或 AI 直接设计字段），无需先读库元数据。
生成的 model.json 与 spring-taybct-MybatisX-maker/dump_model.py 的结构一致。

字段 type 支持常见别名：string/varchar/text/int/long/decimal/double/float/date/datetime/time/boolean/json/bytes。
withAudit 默认 True：补齐 id, create_user, create_time, update_user, update_time, is_deleted, unique_key，
使 domain 按框架 12 条规则继承 BaseEntity / UniqueDeleteLogic。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

# key: (jdbcType, shortTypeName, importName, pg_type, mysql_type)
TYPE_MAP = {
    "string": ("VARCHAR", "String", "", "varchar({length})", "varchar({length})"),
    "varchar": ("VARCHAR", "String", "", "varchar({length})", "varchar({length})"),
    "char": ("CHAR", "String", "", "char({length})", "char({length})"),
    "text": ("VARCHAR", "String", "", "text", "text"),
    "int": ("INTEGER", "Integer", "", "int4", "int"),
    "integer": ("INTEGER", "Integer", "", "int4", "int"),
    "long": ("BIGINT", "Long", "", "int8", "bigint"),
    "bigint": ("BIGINT", "Long", "", "int8", "bigint"),
    "decimal": ("DECIMAL", "BigDecimal", "java.math.BigDecimal", "numeric(18,2)", "decimal(18,2)"),
    "bigdecimal": ("DECIMAL", "BigDecimal", "java.math.BigDecimal", "numeric(18,2)", "decimal(18,2)"),
    "double": ("DOUBLE", "Double", "", "float8", "double"),
    "float": ("REAL", "Float", "", "float4", "float"),
    "date": ("DATE", "LocalDate", "java.time.LocalDate", "date", "date"),
    "datetime": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", "timestamp(6)", "datetime"),
    "timestamp": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", "timestamp(6)", "datetime"),
    "localdatetime": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", "timestamp(6)", "datetime"),
    "time": ("TIME", "LocalTime", "java.time.LocalTime", "time", "time"),
    "boolean": ("BOOLEAN", "Boolean", "", "bool", "tinyint(1)"),
    "bool": ("BOOLEAN", "Boolean", "", "bool", "tinyint(1)"),
    "json": ("OTHER", "Object", "", "jsonb", "json"),
    "object": ("OTHER", "Object", "", "jsonb", "json"),
    "bytes": ("BINARY", "byte[]", "", "bytea", "blob"),
}

# 审计基础字段（与 spring-taybct BaseEntity / DeleteLogicEntity / UniqueDeleteLogic 一致）
AUDIT_BASE_FIELDS = [
    ("id", "id", "id", "BIGINT", "Long", "主键", False, True, 0),
    ("create_user", "createUser", "创建人", "BIGINT", "Long", "创建人", True, False, 0),
    ("create_time", "createTime", "创建时间", "TIMESTAMP", "LocalDateTime", "创建时间", True, False, 0),
    ("update_user", "updateUser", "更新人", "BIGINT", "Long", "更新人", True, False, 0),
    ("update_time", "updateTime", "更新时间", "TIMESTAMP", "LocalDateTime", "更新时间", True, False, 0),
    ("is_deleted", "isDeleted", "是否删除", "SMALLINT", "Integer", "是否删除（0 否 1 是）", True, False, 0),
    ("unique_key", "uniqueKey", "唯一标识", "BIGINT", "Long", "逻辑删除唯一键", True, False, 0),
]


def to_camel(name: str) -> str:
    s = str(name).strip()
    if "_" in s or "-" in s or " " in s:
        parts = [p for p in re.split(r"[_\-\s]+", s.lower()) if p]
        return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])
    if not s:
        return s
    return s[0].lower() + s[1:]


def to_snake(name: str) -> str:
    s = str(name).strip().replace("-", "_").replace(" ", "_")
    if s.isupper() or s.islower():
        return re.sub(r"_+", "_", s.lower())
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return re.sub(r"_+", "_", s).lower()


def to_pascal(name: str, strip_prefix: str = "t_") -> str:
    n = name.strip().lower()
    for prefix in [p.strip() for p in strip_prefix.split(",") if p.strip()]:
        if n.startswith(prefix.lower()):
            n = n[len(prefix):]
            break
    parts = [p for p in re.split(r"[_\s-]+", n) if p]
    out = "".join(p[:1].upper() + p[1:] for p in parts) or name
    return ("T" + out) if out[0].isdigit() else out


def resolve_type(type_name: str, length: int) -> tuple[str, str, str, str, str, int]:
    key = (type_name or "string").strip().lower()
    alias = {
        "localdate": "date",
        "bigdecimal": "decimal",
        "localtime": "time",
    }.get(key, key)
    if alias not in TYPE_MAP:
        raise ValueError(f"不支持的字段类型: {type_name}（支持: {', '.join(sorted(TYPE_MAP))}）")
    jdbc, java_t, imp, pg_t, my_t = TYPE_MAP[alias]
    if "{length}" in pg_t:
        length = int(length or 255)
        if length <= 0:
            length = 255
        pg_t = pg_t.format(length=length)
        my_t = my_t.format(length=min(length, 16383) if alias != "varchar" else min(length, 16383))
    else:
        length = int(length or 0)
    return jdbc, java_t, imp, pg_t, my_t, length


def build_table_model(t: dict, strip_prefix: str, default_audit: bool) -> tuple[dict, list[str]]:
    table_name = to_snake(t.get("tableName") or t.get("table_name") or t["name"])
    class_name = t.get("className") or to_pascal(table_name, strip_prefix)
    remark = t.get("remark") or t.get("comment") or class_name
    with_audit = t.get("withAudit", default_audit)
    raw_fields = list(t.get("fields") or [])
    if not raw_fields:
        raise ValueError(f"表 {table_name} 未提供 fields")

    # 先收集用户字段，避免与审计列重名（若用户显式给出 id 等则保留用户定义）
    existing_cols = {to_snake(f.get("columnName") or f.get("name") or f["fieldName"]) for f in raw_fields}
    ordered: list[tuple[str, str, str, str, str, bool, bool, int, str, str]] = []
    # 元组: columnName, fieldName, jdbc, javaType, importName, nullable, pk, length, remark, pgType/mysql 占位
    specs_by_col: dict[str, tuple] = {}
    for f in raw_fields:
        col = to_snake(f.get("columnName") or f.get("name") or f["fieldName"])
        fn = to_camel(f.get("fieldName") or f.get("name") or col)
        jdbc, jtype, imp, pg_t, my_t, length = resolve_type(f.get("type") or f.get("javaType") or "string", int(f.get("length") or 0))
        pk = bool(f.get("pk", False))
        nullable = bool(f.get("nullable", True)) and not pk
        f_remark = str(f.get("remark") or f.get("comment") or col)
        entry = (col, fn, jdbc, jtype, imp, nullable, pk, length, f_remark, pg_t, my_t)
        specs_by_col[col] = entry

    if with_audit and "id" not in specs_by_col:
        for col, fn, _c, jdbc, jtype, f_remark, nullable, pk, length in AUDIT_BASE_FIELDS:
            if col not in specs_by_col:
                specs_by_col[col] = (col, fn, jdbc, jtype, "", nullable, pk, length, f_remark, "int8" if jdbc == "BIGINT" else ("int2" if jdbc == "SMALLINT" else ("timestamp(6)" if jdbc == "TIMESTAMP" else "varchar(255)")), "")
        # 按 MyBatisX 习惯把主键 id 放最前，其余审计字段按框架固定顺序排后
        user_cols = [to_snake(f.get("columnName") or f.get("name") or f["fieldName"]) for f in raw_fields]
        tail_audit = [c for c in ("create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key") if c not in user_cols]
        ordered_cols = list(dict.fromkeys(["id"] + user_cols + tail_audit))
    else:
        ordered_cols = [to_snake(f.get("columnName") or f.get("name") or f["fieldName"]) for f in raw_fields]

    fields_out = []
    for col in ordered_cols:
        e = specs_by_col[col]
        _col, fn, jdbc, jtype, imp, nullable, pk, length, f_remark = e[:9]
        fields_out.append({
            "columnName": col,
            "fieldName": fn,
            "jdbcType": jdbc,
            "shortTypeName": jtype,
            "nullable": nullable,
            "columnLength": length,
            "remark": f_remark,
            "pk": pk,
            "_importName": imp,
        })

    pk_indexes = [i for i, f in enumerate(fields_out) if f["pk"]]
    if not pk_indexes:
        # 兜底：把第一字段设为主键
        fields_out[0]["pk"] = True
        pk_indexes = [0]
    imports = sorted({f["_importName"] for f in fields_out if f["_importName"]})
    table_model = {
        "tableName": table_name,
        "className": class_name,
        "shortClassName": class_name,
        "remark": remark,
        "pkFieldIndexes": pk_indexes,
        "importList": imports,
        "fields": [{k: v for k, v in f.items() if not k.startswith("_")} for f in fields_out],
    }
    return table_model, [f["_importName"] for f in fields_out]


def build_model(spec: dict, base_package: str, author: str = "xijieyin",
                strip_prefix: str = "t_", default_audit: bool = True, base_service: str = "") -> dict:
    raw_tables = spec.get("tables") if isinstance(spec, dict) else None
    if not raw_tables:
        raise ValueError("spec JSON 必须包含非空 tables 数组")
    tables = []
    for t in raw_tables:
        tm, _ = build_table_model(t, strip_prefix, default_audit)
        tables.append(tm)
    return {
        "author": spec.get("author") or author,
        "basePackage": base_package,
        "baseService": base_service or spec.get("baseService", "") or "",
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tables": tables,
    }


def sql_comment(text: str) -> str:
    return str(text or "").replace("'", "''")


def render_ddl(model: dict, db_type: str = "pg", schema: str = "public") -> str:
    lines: list[str] = []
    for t in model["tables"]:
        tbl = t["tableName"]
        pks = [t["fields"][i]["columnName"] for i in t["pkFieldIndexes"]]
        col_defs = []
        col_comments = []
        for f in t["fields"]:
            # 用 shortTypeName + jdbcType 反推列 DDL 类型（保证与 model.json 精确一致）
            jdbc = f["jdbcType"]
            jtype = f["shortTypeName"]
            col = f["columnName"]
            if jdbc == "BIGINT":
                ctype = "int8" if db_type == "pg" else "bigint"
            elif jdbc == "INTEGER":
                ctype = "int4" if db_type == "pg" else "int"
            elif jdbc == "SMALLINT":
                ctype = "int2" if db_type == "pg" else "smallint"
            elif jdbc == "DECIMAL":
                ctype = "numeric(18,2)" if db_type == "pg" else "decimal(18,2)"
            elif jdbc == "DOUBLE":
                ctype = "float8" if db_type == "pg" else "double"
            elif jdbc == "REAL":
                ctype = "float4" if db_type == "pg" else "float"
            elif jdbc == "DATE":
                ctype = "date"
            elif jdbc == "TIMESTAMP":
                ctype = "timestamp(6)" if db_type == "pg" else "datetime"
            elif jdbc == "TIME":
                ctype = "time"
            elif jdbc == "BOOLEAN":
                ctype = "bool" if db_type == "pg" else "tinyint(1)"
            elif jdbc == "OTHER":
                ctype = "jsonb" if db_type == "pg" else "json"
            elif jdbc == "BINARY":
                ctype = "bytea" if db_type == "pg" else "longblob"
            elif jdbc == "CHAR":
                ctype = f"char({int(f.get('columnLength') or 1)})"
            else:
                ln = int(f.get("columnLength") or 0)
                if not ln:
                    ctype = "text"
                else:
                    ctype = f"varchar({min(ln, 16383)})"
            if db_type == "sqlite":
                # 与框架内置 _ini/sqlite/taybct.db 类型风格保持一致（时间列用 text(6)，字符串用 text(n)）
                sqlite_map = {
                    "BIGINT": "integer(64)", "INTEGER": "integer(32)", "SMALLINT": "integer(16)",
                    "DECIMAL": "numeric(18,2)", "DOUBLE": "real", "REAL": "real",
                    "DATE": "text(10)", "TIMESTAMP": "text(6)", "TIME": "text(8)",
                    "BOOLEAN": "integer(1)", "OTHER": "TEXT", "BINARY": "blob",
                }
                if jdbc in sqlite_map:
                    ctype = sqlite_map[jdbc]
                else:
                    ln = int(f.get("columnLength") or 255)
                    ctype = f"text({ln})" if ln else "text"
            null_sql = "" if (f["nullable"] and not f["pk"]) else " NOT NULL"
            default_sql = " DEFAULT 0" if col == "is_deleted" else ""
            if db_type == "pg":
                col_defs.append(f'    "{col}" {ctype}{null_sql}{default_sql}')
            elif db_type == "sqlite":
                col_defs.append(f'  "{col}" {ctype}{null_sql}{default_sql}')
            else:
                col_defs.append(f"  `{col}` {ctype}{null_sql}{default_sql} COMMENT '{sql_comment(f['remark'])}'")
            col_comments.append((col, f["remark"]))

        if db_type == "pg":
            pk_sql = ", ".join(f'"{p}"' for p in pks)
            body = ",\n".join(col_defs) + f",\n    PRIMARY KEY ({pk_sql})\n"
            lines.append(f'CREATE TABLE IF NOT EXISTS "{schema}"."{tbl}" (\n{body});')
            lines.append(f'COMMENT ON TABLE "{schema}"."{tbl}" IS \'{sql_comment(t["remark"])}\';')
            for col, rem in col_comments:
                lines.append(f'COMMENT ON COLUMN "{schema}"."{tbl}"."{col}" IS \'{sql_comment(rem)}\';')
            lines.append("")
        elif db_type == "sqlite":
            pk_sql = ", ".join(f'"{p}"' for p in pks)
            body = ",\n".join(col_defs) + f",\n  PRIMARY KEY ({pk_sql})\n"
            lines.append(f"-- 表: {tbl} - {t['remark']}")
            lines.append(f'CREATE TABLE IF NOT EXISTS "{tbl}" (\n{body});')
            lines.append("")
        else:
            pk_sql = ", ".join(f"`{p}`" for p in pks)
            body = ",\n".join(col_defs) + f",\n  PRIMARY KEY ({pk_sql})\n"
            comment = sql_comment(t["remark"])
            lines.append(f"CREATE TABLE IF NOT EXISTS `{tbl}` (\n{body}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='{comment}';")
            lines.append("")
    return "\n".join(lines)


def execute_ddl(model: dict, ddl_sql: str, db_type: str, host: str, port: int,
                database: str, schema: str, user: str, password: str, sqlite_path: str = "") -> None:
    if db_type == "sqlite":
        import sqlite3
        sp = sqlite_path or database
        Path(sp).parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(sp)
        try:
            for stmt in ddl_sql.split(";"):
                if stmt.strip():
                    con.execute(stmt)
            con.commit()
        finally:
            con.close()
        return
    if db_type == "pg":
        import pg8000.native as pg  # type: ignore
        con = pg.Connection(user=user, host=host, port=port, database=database, password=password)
        try:
            con.run(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            con.run(f'SET search_path TO "{schema}"')
            for stmt in ddl_sql.split(";"):
                if stmt.strip():
                    con.run(stmt)
            con.commit()
        finally:
            con.close()
    else:
        import pymysql  # type: ignore
        con = pymysql.connect(host=host, port=port, database=database, user=user, password=password, autocommit=True)
        try:
            with con.cursor() as cur:
                # PyMySQL 不支持多语句一次执行时按分号拆分（DDL 无内嵌分号）
                for stmt in ddl_sql.split(";"):
                    if stmt.strip():
                        cur.execute(stmt)
        finally:
            con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="需求 JSON 表规格 -> model.json + DDL")
    ap.add_argument("--spec", required=True, help="表结构 JSON 文件路径")
    ap.add_argument("--out", required=True, help="输出 model.json 路径")
    ap.add_argument("--base-package", required=True)
    ap.add_argument("--author", default="xijieyin")
    ap.add_argument("--strip-prefix", default="t_")
    ap.add_argument("--no-audit", action="store_true", help="不自动补审计基础字段")
    ap.add_argument("--db-type", choices=["pg", "mysql"], default="pg")
    ap.add_argument("--schema", default="public")
    ap.add_argument("--ddl-out", default="", help="输出建表 DDL SQL 路径")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    model = build_model(spec, args.base_package, args.author, args.strip_prefix, not args.no_audit)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.ddl_out:
        Path(args.ddl_out).write_text(render_ddl(model, args.db_type, args.schema), encoding="utf-8")
    print(json.dumps({"ok": True, "model": str(out), "tables": [t["tableName"] for t in model["tables"]]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
