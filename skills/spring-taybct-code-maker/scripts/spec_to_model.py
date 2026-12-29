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


def resolve_type(type_name: str, length: int, precision: int = 0, scale: int = -1) -> tuple[str, str, str, str, str, int]:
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
        my_t = my_t.format(length=min(length, 16383))
    else:
        length = int(length or 0)
    if jdbc == "DECIMAL" and (precision or length):
        p = int(precision or length or 18)
        if p <= 0 or p > 1000:
            p = 18
        s = int(scale) if int(scale if scale is not None else -1) >= 0 else 2
        s = min(max(s, 0), p)
        pg_t = f"numeric({p},{s})"
        my_t = f"decimal({p},{s})"
        length = 0  # decimal 的 length 不再当 varchar 长度用，精度以 precision/scale 为准
    return jdbc, java_t, imp, pg_t, my_t, length


def column_ddl_type(f: dict, db_type: str) -> str:
    """根据模型字段输出目标数据库列类型（供建表与增量迁移共用，保证口径一致）。"""
    jdbc = str(f.get("jdbcType") or "VARCHAR").upper()
    if db_type == "sqlite":
        sqlite_map = {
            "BIGINT": "integer(64)", "INTEGER": "integer(32)", "SMALLINT": "integer(16)",
            "DOUBLE": "real", "REAL": "real",
            "DATE": "text(10)", "TIMESTAMP": "text(6)", "TIME": "text(8)",
            "BOOLEAN": "integer(1)", "OTHER": "TEXT", "BINARY": "blob",
        }
        if jdbc in sqlite_map:
            return sqlite_map[jdbc]
        if jdbc in ("DECIMAL", "NUMERIC"):
            p = int(f.get("precision") or 18)
            s = int(f.get("scale") if f.get("scale") is not None else 2)
            return f"numeric({p},{s})"
        ln = int(f.get("columnLength") or 255)
        return f"text({ln})" if ln else "text"
    if jdbc == "BIGINT":
        return "int8" if db_type == "pg" else "bigint"
    if jdbc == "INTEGER":
        return "int4" if db_type == "pg" else "int"
    if jdbc == "SMALLINT":
        return "int2" if db_type == "pg" else "smallint"
    if jdbc in ("DECIMAL", "NUMERIC"):
        p = int(f.get("precision") or 18)
        s = int(f.get("scale") if f.get("scale") is not None else 2)
        return f"{'numeric' if db_type == 'pg' else 'decimal'}({p},{s})"
    if jdbc == "DOUBLE":
        return "float8" if db_type == "pg" else "double"
    if jdbc == "REAL":
        return "float4" if db_type == "pg" else "float"
    if jdbc == "DATE":
        return "date"
    if jdbc in ("TIMESTAMP", "DATETIME"):
        return "timestamp(6)" if db_type == "pg" else "datetime"
    if jdbc == "TIME":
        return "time"
    if jdbc == "BOOLEAN":
        return "bool" if db_type == "pg" else "tinyint(1)"
    if jdbc in ("OTHER", "JSON", "JSONB"):
        return "jsonb" if db_type == "pg" else "json"
    if jdbc == "BINARY":
        return "bytea" if db_type == "pg" else "longblob"
    if jdbc == "CHAR":
        return f"char({int(f.get('columnLength') or 1)})"
    ln = int(f.get("columnLength") or 0)
    if not ln:
        return "text"
    return f"varchar({min(ln, 16383)})"


def normalize_indexes(table_name: str, raw_indexes) -> list[dict]:
    """把 spec 中的索引定义统一为 {name, columns, unique} 结构。"""
    out: list[dict] = []
    for idx in raw_indexes or []:
        if isinstance(idx, str):
            idx_s = idx.strip()
            m_named = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]+)\)", idx_s)
            if m_named:
                nm = to_snake(m_named.group(1))[:60]
                cols = [to_snake(c) for c in re.split(r"[,\s]+", m_named.group(2)) if c.strip()]
                out.append({"name": nm, "columns": cols, "unique": nm.startswith("uk_") or nm.startswith("uniq_")})
                continue
            cols = [to_snake(c) for c in re.split(r"[,\s]+", idx_s) if c.strip()]
            if not cols:
                continue
            prefix = "uk" if idx.strip().lower().startswith("uk") else "idx"
            name = f"{prefix}_{table_name}_{'_'.join(cols)}"[:60]
            out.append({"name": name, "columns": cols, "unique": prefix == "uk"})
        elif isinstance(idx, dict):
            cols = [to_snake(c) for c in (idx.get("columns") or idx.get("cols") or [])]
            if isinstance(idx.get("columns"), str):
                cols = [to_snake(c) for c in re.split(r"[,\s]+", idx["columns"]) if c.strip()]
            if not cols:
                continue
            uniq = bool(idx.get("unique", False))
            name = to_snake(idx.get("name") or (f"uk_{table_name}_{'_'.join(cols)}" if uniq else f"idx_{table_name}_{'_'.join(cols)}"))[:60]
            out.append({"name": name, "columns": cols, "unique": uniq})
    return out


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
    specs_by_col: dict[str, dict] = {}
    for f in raw_fields:
        col = to_snake(f.get("columnName") or f.get("name") or f["fieldName"])
        fn = to_camel(f.get("fieldName") or f.get("name") or col)
        jdbc, jtype, imp, _pg_t, _my_t, length = resolve_type(
            f.get("type") or f.get("javaType") or "string",
            int(f.get("length") or 0),
            int(f.get("precision") or 0),
            int(f.get("scale") if f.get("scale") is not None else -1),
        )
        pk = bool(f.get("pk", False))
        nullable = bool(f.get("nullable", True)) and not pk
        f_remark = str(f.get("remark") or f.get("comment") or col)
        renamed_from = f.get("renamedFrom") or f.get("oldName") or ""
        specs_by_col[col] = {
            "columnName": col, "fieldName": fn, "jdbcType": jdbc, "shortTypeName": jtype,
            "nullable": nullable, "columnLength": length, "remark": f_remark, "pk": pk,
            "_importName": imp,
            "precision": int(f.get("precision") or (18 if jdbc == "DECIMAL" else 0)),
            "scale": int(f.get("scale") if f.get("scale") is not None else (2 if jdbc == "DECIMAL" else 0)),
            "renamedFrom": to_snake(renamed_from) if renamed_from else "",
            "defaultValue": f.get("defaultValue"),
        }

    if with_audit and "id" not in specs_by_col:
        for col, fn, _c, jdbc, jtype, f_remark, nullable, pk, length in AUDIT_BASE_FIELDS:
            if col not in specs_by_col:
                specs_by_col[col] = {
                    "columnName": col, "fieldName": fn, "jdbcType": jdbc, "shortTypeName": jtype,
                    "nullable": nullable, "columnLength": length, "remark": f_remark, "pk": pk,
                    "_importName": "", "precision": 0, "scale": 0, "renamedFrom": "", "defaultValue": None,
                }
        # 按 MyBatisX 习惯把主键 id 放最前，其余审计字段按框架固定顺序排后
        user_cols = [to_snake(f.get("columnName") or f.get("name") or f["fieldName"]) for f in raw_fields]
        tail_audit = [c for c in ("create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key") if c not in user_cols]
        ordered_cols = list(dict.fromkeys(["id"] + user_cols + tail_audit))
    else:
        ordered_cols = [to_snake(f.get("columnName") or f.get("name") or f["fieldName"]) for f in raw_fields]

    fields_out = []
    for col in ordered_cols:
        s = specs_by_col[col]
        f_out = {k: s[k] for k in ("columnName", "fieldName", "jdbcType", "shortTypeName", "nullable", "columnLength", "remark", "pk", "_importName")}
        if s["jdbcType"] == "DECIMAL":
            f_out["precision"] = s["precision"] or 18
            f_out["scale"] = s["scale"]
        if s["renamedFrom"]:
            f_out["renamedFrom"] = s["renamedFrom"]
        if s["defaultValue"] is not None:
            f_out["defaultValue"] = s["defaultValue"]
        fields_out.append(f_out)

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
        "indexes": normalize_indexes(table_name, t.get("indexes")),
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


def default_sql_literal(val, f: dict) -> str:
    if val is None:
        return ""
    jdbc = str(f.get("jdbcType") or "").upper()
    if isinstance(val, (int, float)):
        return str(val)
    sval = str(val).strip()
    if jdbc in ("BIGINT", "INTEGER", "SMALLINT", "TINYINT", "DECIMAL", "NUMERIC", "DOUBLE", "REAL") and re.fullmatch(r"-?\d+(\.\d+)?", sval):
        return sval
    if sval.upper() in ("TRUE", "FALSE", "NULL"):
        return sval.upper()
    return f"'{sql_comment(sval)}'"


def field_default(f: dict, db_type: str) -> str:
    if f.get("defaultValue") is not None:
        return f" DEFAULT {default_sql_literal(f['defaultValue'], f)}"
    if f["columnName"] == "is_deleted":
        return " DEFAULT 0"
    return ""


def render_index_ddl(indexes: list[dict], tbl: str, db_type: str, schema: str = "public") -> list[str]:
    out: list[str] = []
    q = "`" if db_type == "mysql" else '"'
    tref = f"{q}{tbl}{q}" if db_type != "pg" else f'"{schema}"."{tbl}"'
    for idx in indexes or []:
        cols = ", ".join(f"{q}{c}{q}" for c in idx["columns"])
        uniq = "UNIQUE " if idx.get("unique") else ""
        ine = "IF NOT EXISTS " if db_type != "mysql" else ""
        out.append(f"CREATE {uniq}INDEX {ine}{q}{idx['name']}{q} ON {tref} ({cols});")
    return out


def render_ddl(model: dict, db_type: str = "pg", schema: str = "public") -> str:
    lines: list[str] = []
    for t in model["tables"]:
        tbl = t["tableName"]
        pks = [t["fields"][i]["columnName"] for i in t["pkFieldIndexes"]]
        col_defs = []
        col_comments = []
        for f in t["fields"]:
            col = f["columnName"]
            ctype = column_ddl_type(f, db_type)
            null_sql = "" if (f["nullable"] and not f["pk"]) else " NOT NULL"
            default_sql = field_default(f, db_type)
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
            lines.extend(render_index_ddl(t.get("indexes"), tbl, db_type, schema))
            lines.append("")
        elif db_type == "sqlite":
            pk_sql = ", ".join(f'"{p}"' for p in pks)
            body = ",\n".join(col_defs) + f",\n  PRIMARY KEY ({pk_sql})\n"
            lines.append(f"-- 表: {tbl} - {t['remark']}")
            lines.append(f'CREATE TABLE IF NOT EXISTS "{tbl}" (\n{body});')
            lines.extend(render_index_ddl(t.get("indexes"), tbl, db_type, schema))
            lines.append("")
        else:
            pk_sql = ", ".join(f"`{p}`" for p in pks)
            body = ",\n".join(col_defs) + f",\n  PRIMARY KEY ({pk_sql})\n"
            comment = sql_comment(t["remark"])
            lines.append(f"CREATE TABLE IF NOT EXISTS `{tbl}` (\n{body}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='{comment}';")
            lines.extend(render_index_ddl(t.get("indexes"), tbl, db_type, schema))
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
    ap.add_argument("--db-type", choices=["pg", "mysql", "sqlite"], default="pg")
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
