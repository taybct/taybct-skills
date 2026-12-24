#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pgsql -> sqlite 结构与数据转换工具（用于 taybct 框架本地测试）。

用法:
    python pg_to_sqlite.py --host 127.0.0.1 --port 5432 --user postgres --password password \
        --db taybct --out _ini/sqlite/taybct.db

依赖: pip install pg8000 (标准库自带 sqlite3)
说明:
  - 读取 PostgreSQL 的 public schema 全部表、列、主键/唯一/外键约束与独立索引,
    按既有 SQLite 库的类型口径映射后建表并写入全部数据。
  - 类型映射: int2/integer(16), int4/integer(32), int8/integer(64), bool->INTEGER,
    float4/float8->real, numeric->numeric, count(n)/varchar(n)/bpchar(n)->text(n),
    text/json/jsonb/uuid->TEXT, bytea->BLOB, timestamp/time->text(6), date->TEXT。
  - 输出到新文件(已存在则先删除), 不触碰源 PostgreSQL。
"""
import argparse
import datetime as dt
import decimal
import json
import os
import re
import sqlite3
import sys
import uuid

import pg8000


def map_type(udt, char_len, num_prec):
    if udt in ("int2", "smallint"):
        return "integer(16)"
    if udt in ("int4", "integer"):
        return "integer(32)"
    if udt in ("int8", "bigint"):
        return "integer(64)"
    if udt in ("bool", "boolean"):
        return "INTEGER"
    if udt in ("float4", "float8", "real", "double precision"):
        return "real"
    if udt == "numeric":
        return "numeric"
    if udt in ("varchar", "bpchar", "char"):
        return f"text({char_len})" if char_len else "TEXT"
    if udt == "date":
        return "TEXT"
    if udt == "timestamp":
        return "text(6)"
    if udt == "time":
        return "text(6)"
    if udt == "bytea":
        return "BLOB"
    return "TEXT"


def q(name):
    return '"' + name.replace('"', '""') + '"'


FK_ACTION = {"a": "", "r": " ON DELETE RESTRICT", "c": " ON DELETE CASCADE",
             "n": " ON DELETE SET NULL", "d": " ON DELETE SET DEFAULT"}
FK_ACTION_UPD = {"a": "", "r": " ON UPDATE RESTRICT", "c": " ON UPDATE CASCADE",
                 "n": " ON UPDATE SET NULL", "d": " ON UPDATE SET DEFAULT"}


def adapt(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, decimal.Decimal):
        if v.is_nan():
            return None
        if v == v.to_integral_value():
            return int(v)
        return str(v)
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds" if v.microsecond else "seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5432)
    ap.add_argument("--user", default="postgres")
    ap.add_argument("--password", default="password")
    ap.add_argument("--db", default="taybct")
    ap.add_argument("--schema", default="public")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    pg = pg8000.connect(host=args.host, port=args.port, user=args.user,
                        password=args.password, database=args.db, timeout=10)
    cur = pg.cursor()

    # columns
    cur.execute("""
        select c.table_name, c.column_name, c.udt_name, c.character_maximum_length,
               c.numeric_precision, c.is_nullable, c.column_default
        from information_schema.columns c
        join information_schema.tables t
          on t.table_schema = c.table_schema and t.table_name = c.table_name
        where c.table_schema = %s and t.table_type = 'BASE TABLE'
        order by c.table_name, c.ordinal_position
    """, (args.schema,))
    tables = {}
    for t, col, udt, clen, nprec, nullable, dflt in cur.fetchall():
        tables.setdefault(t, []).append(dict(name=col, udt=udt, clen=clen, nprec=nprec,
                                             nullable=(nullable == "YES"), default=dflt))

    # constraints
    cur.execute("""
        select con.conname, con.contype, con.conrelid::regclass::text, con.confrelid::regclass::text,
               con.conkey, con.confkey, con.confupdtype, con.confdeltype,
               (select array_agg(att.attname order by ord.n)
                  from unnest(con.conkey) with ordinality as ord(attnum, n)
                  join pg_attribute att on att.attrelid = con.conrelid and att.attnum = ord.attnum) as cols,
               (select array_agg(att.attname order by ord.n)
                  from unnest(con.confkey) with ordinality as ord(attnum, n)
                  join pg_attribute att on att.attrelid = con.confrelid and att.attnum = ord.attnum) as refcols
        from pg_constraint con
        where con.connamespace = %s::regnamespace and con.contype in ('p','u','f')
        order by con.contype, con.conname
    """, (args.schema,))
    cons = {"p": {}, "u": {}, "f": {}}
    for name, typ, tbl, reftbl, _, _, upd, dele, cols, refcols in cur.fetchall():
        cons[typ].setdefault(tbl, []).append(dict(name=name, table=tbl, reftable=reftbl,
                                                  cols=list(cols or []), refcols=list(refcols or []),
                                                  upd=upd, dele=dele))

    # standalone indexes
    cur.execute("""
        select ci.relname as indexname, ct.relname as tablename, i.indisunique, pg_get_indexdef(i.indexrelid) as ddl
        from pg_index i
        join pg_class ci on ci.oid = i.indexrelid
        join pg_class ct on ct.oid = i.indrelid
        join pg_namespace n on n.oid = ci.relnamespace
        where n.nspname = %s and not i.indisprimary
          and not exists (select 1 from pg_constraint con where con.conindid = i.indexrelid)
        order by ct.relname, ci.relname
    """, (args.schema,))
    idxs = []
    for iname, tname, uniq, d in cur.fetchall():
        m = re.match(r"CREATE (UNIQUE )?INDEX \S+ ON \S+ USING btree \((.*)\)\s*$", d)
        if not m:
            print(f"  [skip unsupported index] {iname}: {d[:120]}")
            continue
        cols = [c.strip().strip('"') for c in m.group(2).split(",")]
        if any("(" in c or " " in c for c in cols):
            print(f"  [skip expression index] {iname}: {d[:120]}")
            continue
        idxs.append(dict(name=iname, table=tname, unique=bool(uniq), cols=cols))

    if os.path.exists(args.out):
        os.remove(args.out)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    sq = sqlite3.connect(args.out)
    sq.execute("PRAGMA foreign_keys=OFF")

    for t in sorted(tables):
        lines = []
        for c in tables[t]:
            decl = map_type(c["udt"], c["clen"], c["nprec"])
            line = f"  {q(c['name'])} {decl}"
            if not c["nullable"]:
                line += " NOT NULL"
            dflt = c["default"]
            if dflt is not None and "::" not in dflt and "nextval" not in dflt:
                line += f" DEFAULT {dflt}"
            lines.append(line)
        if t in cons["p"]:
            for cn in cons["p"][t]:
                lines.append(f"  CONSTRAINT {q(cn['name'])} PRIMARY KEY ({', '.join(q(x) for x in cn['cols'])})")
        if t in cons["u"]:
            for cn in cons["u"][t]:
                lines.append(f"  CONSTRAINT {q(cn['name'])} UNIQUE ({', '.join(q(x) for x in cn['cols'])})")
        if t in cons["f"]:
            for cn in cons["f"][t]:
                s = (f"  CONSTRAINT {q(cn['name'])} FOREIGN KEY ({', '.join(q(x) for x in cn['cols'])}) "
                     f"REFERENCES {q(cn['reftable'])} ({', '.join(q(x) for x in cn['refcols'])})")
                if cn["dele"] != "a":
                    s += FK_ACTION[cn["dele"]]
                if cn["upd"] != "a":
                    s += FK_ACTION_UPD[cn["upd"]]
                lines.append(s)
        ddl = f"CREATE TABLE {q(t)} (\n" + ",\n".join(lines) + "\n)"
        sq.execute(ddl)

    for ix in idxs:
        u = "UNIQUE " if ix["unique"] else ""
        sq.execute(f'CREATE {u}INDEX {q(ix["name"])} ON {q(ix["table"])} ({", ".join(q(c) for c in ix["cols"])})')

    total_rows = 0
    for t in sorted(tables):
        cols = [c["name"] for c in tables[t]]
        cur.execute(f"select {', '.join(q(c) for c in cols)} from {q(t)}")
        rows = [tuple(adapt(v) for v in r) for r in cur.fetchall()]
        total_rows += len(rows)
        if rows:
            ph = ",".join(["?"] * len(cols))
            sq.executemany(f"INSERT INTO {q(t)} ({', '.join(q(c) for c in cols)}) VALUES ({ph})", rows)
        print(f"  {t}: {len(rows)} rows")

    sq.commit()
    # checks
    fk_bad = sq.execute("PRAGMA foreign_key_check").fetchall()
    integ = sq.execute("PRAGMA integrity_check").fetchone()[0]
    cnt_tables = sq.execute("select count(*) from sqlite_master where type='table' and name not like 'sqlite_%'").fetchone()[0]
    cnt_idx = sq.execute("select count(*) from sqlite_master where type='index' and sql is not null").fetchone()[0]
    sq.close()

    # verify counts against pg
    cur.execute("select count(*) from information_schema.tables where table_schema=%s and table_type='BASE TABLE'", (args.schema,))
    print(f"\nDONE tables={len(tables)} (pg={cur.fetchone()[0]}) indexes={cnt_idx} rows={total_rows} "
          f"integrity={integ} fk_violations={len(fk_bad)}")
    if fk_bad:
        for r in fk_bad[:10]:
            print("  FK VIOLATION:", r)
    cur.close()
    pg.close()
    return 0 if (integ == "ok" and not fk_bad) else 1


if __name__ == "__main__":
    sys.exit(main())
