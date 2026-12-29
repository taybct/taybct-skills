#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取数据库表元数据（PostgreSQL / MySQL），转换为 MyBatisX 模板模型 model.json。

用法（PostgreSQL）：
    python dump_model.py --db-type pg --host 127.0.0.1 --port 5432 --database taybct \
        --user postgres --password password --tables t_vue_template \
        --base-package io.github.taybct.module.business --author xijieyin --output model.json

用法（MySQL）：
    python dump_model.py --db-type mysql --host 127.0.0.1 --port 3306 --database taybct \
        --user root --password root --tables t_vue_template \
        --base-package io.github.taybct.module.business --author xijieyin --output model.json

依赖：PG 使用 pg8000（pip install pg8000）；MySQL 使用 pymysql（pip install pymysql）。
密码也可通过环境变量 DB_PASSWORD 传入，避免出现在命令行历史中。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

# PostgreSQL 类型 -> (jdbcType, Java 短类型, 需要 import 的全限定名, 是否取长度)
PG_TYPES = {
    "int8": ("BIGINT", "Long", "", False),
    "int4": ("INTEGER", "Integer", "", False),
    "int2": ("SMALLINT", "Integer", "", False),
    "serial": ("INTEGER", "Integer", "", False),
    "bigserial": ("BIGINT", "Long", "", False),
    "smallserial": ("SMALLINT", "Integer", "", False),
    "numeric": ("DECIMAL", "BigDecimal", "java.math.BigDecimal", False),
    "float4": ("REAL", "Float", "", False),
    "float8": ("DOUBLE", "Double", "", False),
    "varchar": ("VARCHAR", "String", "", True),
    "bpchar": ("CHAR", "String", "", True),
    "char": ("CHAR", "String", "", True),
    "text": ("VARCHAR", "String", "", False),
    "json": ("OTHER", "Object", "", False),
    "jsonb": ("OTHER", "Object", "", False),
    "bool": ("BOOLEAN", "Boolean", "", False),
    "date": ("DATE", "LocalDate", "java.time.LocalDate", False),
    "timestamp": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", False),
    "timestamptz": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", False),
    "time": ("TIME", "LocalTime", "java.time.LocalTime", False),
    "timetz": ("TIME", "LocalTime", "java.time.LocalTime", False),
    "bytea": ("BINARY", "byte[]", "", False),
    "uuid": ("VARCHAR", "String", "", False),
    "varbit": ("VARCHAR", "String", "", False),
    "bit": ("VARCHAR", "String", "", False),
    "inet": ("VARCHAR", "String", "", False),
}

MYSQL_TYPES = {
    "bigint": ("BIGINT", "Long", "", False),
    "int": ("INTEGER", "Integer", "", False),
    "integer": ("INTEGER", "Integer", "", False),
    "mediumint": ("INTEGER", "Integer", "", False),
    "smallint": ("SMALLINT", "Integer", "", False),
    "tinyint": ("SMALLINT", "Integer", "", False),
    "decimal": ("DECIMAL", "BigDecimal", "java.math.BigDecimal", False),
    "numeric": ("DECIMAL", "BigDecimal", "java.math.BigDecimal", False),
    "float": ("REAL", "Float", "", False),
    "double": ("DOUBLE", "Double", "", False),
    "varchar": ("VARCHAR", "String", "", True),
    "char": ("CHAR", "String", "", True),
    "text": ("VARCHAR", "String", "", False),
    "tinytext": ("VARCHAR", "String", "", False),
    "mediumtext": ("VARCHAR", "String", "", False),
    "longtext": ("VARCHAR", "String", "", False),
    "json": ("OTHER", "Object", "", False),
    "date": ("DATE", "LocalDate", "java.time.LocalDate", False),
    "datetime": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", False),
    "timestamp": ("TIMESTAMP", "LocalDateTime", "java.time.LocalDateTime", False),
    "time": ("TIME", "LocalTime", "java.time.LocalTime", False),
    "blob": ("BINARY", "byte[]", "", False),
    "mediumblob": ("BINARY", "byte[]", "", False),
    "longblob": ("BINARY", "byte[]", "", False),
    "varbinary": ("BINARY", "byte[]", "", False),
    "binary": ("BINARY", "byte[]", "", False),
}


def to_camel(name: str) -> str:
    parts = [p for p in re.split(r"[_\s-]+", name.strip().lower()) if p]
    if not parts:
        return name
    out = parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])
    return re.sub(r"^\d+", lambda m: m.group(0), out)


def to_pascal(name: str, strip_prefix: str = "t_") -> str:
    n = name.strip().lower()
    for prefix in [p.strip() for p in strip_prefix.split(",") if p.strip()]:
        if n.startswith(prefix.lower()):
            n = n[len(prefix):]
            break
    parts = [p for p in re.split(r"[_\s-]+", n) if p]
    out = "".join(p[:1].upper() + p[1:] for p in parts) or name
    if out[0].isdigit():
        out = "T" + out
    return out


def norm_remark(value, fallback: str) -> str:
    if value is None:
        return fallback
    text = str(value).strip()
    return text if text else fallback


def fetch_pg(args, table: str) -> dict:
    import pg8000.native as pg  # type: ignore

    con = pg.Connection(
        user=args.user,
        password=args.password,
        host=args.host,
        port=args.port,
        database=args.database,
        timeout=30,
    )
    try:
        sql = """
            select a.attname,
                   t.typname,
                   a.atttypmod,
                   (not a.attnotnull) as nullable,
                   pgd.description,
                   (case when i.indisprimary is not null and a.attnum = any(i.indkey) then true else false end) as is_pk
            from pg_class c
            join pg_namespace ns on ns.oid = c.relnamespace
            join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
            join pg_type t on t.oid = a.atttypid
            left join pg_description pgd on pgd.objoid = c.oid and pgd.objsubid = a.attnum
            left join pg_index i on i.indrelid = c.oid and i.indisprimary
            where ns.nspname = :schema and c.relname = :table and c.relkind in ('r', 'p')
            order by a.attnum
        """
        rows = con.run(sql, schema=args.schema, table=table)
        tbl = con.run(
            "select obj_description(c.oid, 'pg_class') from pg_class c "
            "join pg_namespace ns on ns.oid = c.relnamespace "
            "where ns.nspname = :schema and c.relname = :table",
            schema=args.schema,
            table=table,
        )
    finally:
        con.close()
    if not rows:
        raise RuntimeError(f"表不存在或无列: {args.schema}.{table}")

    table_remark = norm_remark(tbl[0][0] if tbl else None, "")
    fields = []
    for attname, typname, typmod, nullable, desc, is_pk in rows:
        typname = str(typname or "").lower()
        if typname not in PG_TYPES:
            print(f"[warn] {table}.{attname}: 未支持的 PG 类型 {typname}，已跳过", file=sys.stderr)
            continue
        jdbc_type, short_type, import_name, take_len = PG_TYPES[typname]
        length = 0
        if take_len and typmod is not None and int(typmod) > 4:
            length = int(typmod) - 4
        fields.append(
            {
                "columnName": str(attname),
                "fieldName": to_camel(str(attname)),
                "jdbcType": jdbc_type,
                "shortTypeName": short_type,
                "importName": import_name,
                "nullable": bool(nullable),
                "columnLength": length,
                "remark": norm_remark(desc, str(attname)),
                "pk": bool(is_pk),
            }
        )
    return {"tableName": table, "remark": table_remark, "fields": fields}


def fetch_mysql(args, table: str) -> dict:
    try:
        import pymysql  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("MySQL 驱动缺失，请先执行: pip install pymysql") from e

    con = pymysql.connect(
        host=args.host,
        port=args.port,
        user=args.user,
        password=args.password,
        database=args.database,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with con.cursor() as cur:
            cur.execute(
                "select column_name, data_type, character_maximum_length, is_nullable, column_comment, column_key "
                "from information_schema.columns where table_schema = %s and table_name = %s "
                "order by ordinal_position",
                (args.database, table),
            )
            rows = cur.fetchall()
            cur.execute(
                "select table_comment from information_schema.tables where table_schema = %s and table_name = %s",
                (args.database, table),
            )
            tbl = cur.fetchone()
    finally:
        con.close()
    if not rows:
        raise RuntimeError(f"表不存在或无列: {args.database}.{table}")

    table_remark = norm_remark((tbl or {}).get("table_comment"), "")
    fields = []
    for row in rows:
        col = row["column_name"]
        dtype = str(row["data_type"] or "").lower()
        if dtype not in MYSQL_TYPES:
            print(f"[warn] {table}.{col}: 未支持的 MySQL 类型 {dtype}，已跳过", file=sys.stderr)
            continue
        jdbc_type, short_type, import_name, take_len = MYSQL_TYPES[dtype]
        length = int(row["character_maximum_length"] or 0) if take_len else 0
        fields.append(
            {
                "columnName": col,
                "fieldName": to_camel(col),
                "jdbcType": jdbc_type,
                "shortTypeName": short_type,
                "importName": import_name,
                "nullable": str(row["is_nullable"]).upper() == "YES",
                "columnLength": length,
                "remark": norm_remark(row["column_comment"], col),
                "pk": str(row["column_key"]).upper() == "PRI",
            }
        )
    return {"tableName": table, "remark": table_remark, "fields": fields}


def build_table(raw: dict, strip_prefix: str) -> dict:
    table = raw["tableName"]
    class_name = to_pascal(table, strip_prefix)
    fields = raw["fields"]
    pk_indexes = [i for i, f in enumerate(fields) if f["pk"]]
    if not pk_indexes:
        print(f"[warn] {table} 未检测到主键，将返回字段序中第 1 个字段作为主键索引", file=sys.stderr)
    remark = raw["remark"] or class_name
    imports = sorted({f["importName"] for f in fields if f.get("importName")})
    return {
        "tableName": table,
        "className": class_name,
        "shortClassName": class_name,
        "remark": remark,
        "pkFieldIndexes": pk_indexes,
        "importList": imports,
        "fields": [
            {
                "columnName": f["columnName"],
                "fieldName": f["fieldName"],
                "jdbcType": f["jdbcType"],
                "shortTypeName": f["shortTypeName"],
                "nullable": f["nullable"],
                "columnLength": f["columnLength"],
                "remark": f["remark"],
                "pk": f["pk"],
            }
            for f in fields
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="读取表元数据生成 model.json")
    ap.add_argument("--db-type", choices=["pg", "mysql"], default="pg")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--database", required=True)
    ap.add_argument("--schema", default="public", help="PG schema，默认 public")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default=os.environ.get("DB_PASSWORD", ""))
    ap.add_argument("--tables", required=True, help="表名，逗号分隔，如 t_vue_template,t_foo")
    ap.add_argument("--base-package", required=True, help="业务模块基础包名，如 io.github.taybct.module.business")
    ap.add_argument("--author", default="xijieyin")
    ap.add_argument("--strip-prefix", default="t_", help="生成类名时去掉的表名前缀，默认 t_")
    ap.add_argument("--base-service", default="", help="可选：Service 额外继承的基类全限定名")
    ap.add_argument("--output", required=True, help="model.json 输出路径")
    args = ap.parse_args()
    if not args.port:
        args.port = 5432 if args.db_type == "pg" else 3306

    tables = [t.strip() for t in args.tables.split(",") if t.strip()]
    result = {
        "author": args.author,
        "basePackage": args.base_package,
        "baseService": args.base_service,
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tables": [],
    }
    for t in tables:
        raw = fetch_pg(args, t) if args.db_type == "pg" else fetch_mysql(args, t)
        table_model = build_table(raw, args.strip_prefix)
        result["tables"].append(table_model)
        pks = [table_model["fields"][i]["columnName"] for i in table_model["pkFieldIndexes"]]
        print(f"[model] {t} -> {table_model['className']}，字段 {len(table_model['fields'])} 个，主键 {pks}")

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[model] 已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
