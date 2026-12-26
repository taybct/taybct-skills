#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在用户确认后执行单项 Nacos 配置发布或增量 SQL 迁移；nacos-get 为只读拉取线上配置。

安全约束：
- nacos-get：只读，读取运行中 Nacos 某条配置内容并保存到本地文件，供 AI 套用模板 diff 后给用户看。
- nacos-publish：默认 dry-run；加 --yes 才发布。发布前自动拉取当前线上内容备份到报告目录，发布后 GET 复核。
- sql：默认 dry-run；加 --yes 才执行。sqlite 执行前自动备份 .db 文件；postgres 通过运行中的 compose 容器 psql ON_ERROR_STOP=1 执行。
- 严禁在命令或输出中回显密码明文。

用法:
  python apply_confirmed.py nacos-get --dir D:/proj --data-id taybct.yml --out /tmp/live-taybct.yml --json
  python apply_confirmed.py nacos-publish --dir D:/proj --data-id taybct.yml --content-file /tmp/merged.yml --yes --json
  python apply_confirmed.py sql --dir D:/proj --target postgres --sql-file /tmp/incr.sql --yes --json
"""
import argparse
import json
import os
import shutil
import sqlite3
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from upg_common import (
    emit, read_taybct_const, run_capture, setup_stdio,
)


def http_call(url, form=None, timeout=25):
    data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
    headers = {"Content-Type": "application/x-www-form-urlencoded"} if form is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if form is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        return exc.code, body
    except Exception as exc:
        return -1, str(exc)


def nacos_base_and_auth(root, args):
    server = args.server
    if not server:
        ports = {}
        pj = root / ".taybct" / "ports.json"
        if pj.is_file():
            try:
                d = json.loads(pj.read_text(encoding="utf-8"))
                ports = d.get("ports") if isinstance(d.get("ports"), dict) else d
            except Exception:
                pass
        np = ports.get("nacos") or 8848
        server = "http://127.0.0.1:%s/nacos" % str(np).split(":")[0]
    group = args.group or read_taybct_const(root, "NACOS_GROUP", "dev")
    namespace = args.namespace or read_taybct_const(root, "NACOS_NAMESPACE", "taybct-3-5-x")
    username = args.username or os.environ.get("NACOS_USERNAME") or "nacos"
    password = args.password or os.environ.get("NACOS_PASSWORD") or "nacos"
    return server.rstrip("/"), group, namespace, username, password


def nacos_login(server, username, password):
    code, body = http_call(server + "/v3/auth/user/login", form={"username": username, "password": password})
    if code == 200 and body:
        try:
            tok = json.loads(body).get("accessToken")
            if tok:
                return tok
        except Exception:
            pass
    raise RuntimeError("Nacos 登录失败（HTTP %s）：%s。请确认 Nacos 已启动、账号密码正确（可用 --username/--password 或 NACOS_USERNAME/NACOS_PASSWORD）。" % (code, body[:120]))


def nacos_get_content(server, token, group, namespace, data_id):
    q = {"dataId": data_id, "groupName": group, "namespaceId": namespace}
    if token:
        q["accessToken"] = token
    code, body = http_call(server + "/v3/admin/cs/config?" + urllib.parse.urlencode(q))
    return code, body


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="经用户确认后执行 Nacos 发布或 SQL 迁移")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common_nacos(p):
        p.add_argument("--dir", required=True)
        p.add_argument("--data-id", required=True)
        p.add_argument("--group", default="")
        p.add_argument("--namespace", default="")
        p.add_argument("--server", default="")
        p.add_argument("--username", default="")
        p.add_argument("--password", default="")
        p.add_argument("--json", action="store_true")

    p1 = sub.add_parser("nacos-get", help="只读拉取运行中 Nacos 某条配置")
    common_nacos(p1)
    p1.add_argument("--out", help="把线上内容原文保存到该文件（UTF-8）")

    p2 = sub.add_parser("nacos-publish", help="发布已给用户确认的配置完整内容（自动备份线上旧值并复核）")
    common_nacos(p2)
    p2.add_argument("--content-file", required=True, help="UTF-8 编码的新配置完整内容文件")
    p2.add_argument("--yes", action="store_true")

    p3 = sub.add_parser("sql", help="执行用户确认过的增量 SQL 文件")
    p3.add_argument("--dir", required=True)
    p3.add_argument("--sql-file", required=True)
    p3.add_argument("--target", choices=("postgres", "sqlite"), required=True)
    p3.add_argument("--database", default="taybct")
    p3.add_argument("--container", default="", help="PostgreSQL 容器名（默认 taybct-<scaffold>-postgres）")
    p3.add_argument("--sqlite-path", default="", help="SQLite db 路径（默认 _ini/sqlite/taybct.db）")
    p3.add_argument("--yes", action="store_true")
    p3.add_argument("--json", action="store_true")

    args = ap.parse_args()
    root = Path(args.dir).expanduser().resolve()
    try:
        if args.cmd == "nacos-get":
            server, group, namespace, username, password = nacos_base_and_auth(root, args)
            token = nacos_login(server, username, password)
            code, content = nacos_get_content(server, token, group, namespace, args.data_id)
            if code != 200:
                raise RuntimeError("读取 Nacos 配置失败 HTTP %s: %s" % (code, content[:150]))
            out_file = ""
            if args.out:
                op = Path(args.out).expanduser().resolve()
                op.parent.mkdir(parents=True, exist_ok=True)
                op.write_text(content, encoding="utf-8")
                out_file = str(op)
            emit({"ok": True, "dataId": args.data_id, "group": group, "namespace": namespace, "length": len(content), "outFile": out_file, "contentPreview": content[:400]}, as_json=True)
            return 0

        if args.cmd == "nacos-publish":
            cf = Path(args.content_file).resolve()
            if not cf.is_file():
                raise RuntimeError("content-file 不存在: %s" % cf)
            new_content = cf.read_text(encoding="utf-8")
            server, group, namespace, username, password = nacos_base_and_auth(root, args)
            if not args.yes:
                emit({"ok": True, "dryRun": True, "plan": "将备份线上 group=%s namespace=%s dataId=%s 的当前内容并发布新内容（%d 字符）到 %s" % (group, namespace, args.data_id, len(new_content), server)}, as_json=True)
                return 0

            token = nacos_login(server, username, password)
            code0, old_content = nacos_get_content(server, token, group, namespace, args.data_id)
            backup_dir = root / ".taybct" / "backup" / ("nacos-live-" + time.strftime("%Y%m%d-%H%M%S"))
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_file = backup_dir / ("%s__%s.yml" % (group, args.data_id))
            if code0 == 200:
                backup_file.write_text(old_content, encoding="utf-8")
            elif code0 == 404:
                # 线上原本不存在该配置：备份标记，回滚时提示为新增项
                backup_file.write_text("", encoding="utf-8")
            else:
                raise RuntimeError("发布前读取线上配置备份失败（HTTP %s），已中止发布" % code0)

            form = {"dataId": args.data_id, "groupName": group, "namespaceId": namespace, "content": new_content,
                    "type": "json" if args.data_id.endswith(".json") else "yaml"}
            if token:
                form["accessToken"] = token
            code, body = http_call(server + "/v3/admin/cs/config", form=form, timeout=25)
            ok_post = code == 200 and (body.strip().lower() == "true" or '"data":true' in body.replace(" ", "").lower() or '"code":0' in body.replace(" ", ""))
            # 复核
            code2, verify_content = nacos_get_content(server, token, group, namespace, args.data_id)
            matched = code2 == 200 and verify_content.strip() == new_content.strip()
            emit({
                "ok": bool(ok_post and matched), "applied": True, "dataId": args.data_id, "group": group, "namespace": namespace,
                "publishHttp": code, "publishResponse": body[:200], "verifyMatched": matched,
                "liveBackupFile": str(backup_file),
                "message": "发布并复核成功" if (ok_post and matched) else "发布或复核未完全一致，请检查 Nacos 控制台与备份文件",
            }, as_json=True)
            return 0 if (ok_post and matched) else 1

        if args.cmd == "sql":
            sf = Path(args.sql_file).resolve()
            if not sf.is_file():
                raise RuntimeError("SQL 文件不存在: %s" % sf)
            sql_bytes = sf.read_bytes()
            sql_text = sql_bytes.decode("utf-8", errors="replace")
            if not args.yes:
                emit({"ok": True, "dryRun": True, "target": args.target, "sqlFile": str(sf), "bytes": len(sql_bytes), "preview": sql_text[:500]}, as_json=True)
                return 0

            if args.target == "sqlite":
                db_path = Path(args.sqlite_path).resolve() if args.sqlite_path else root / "_ini" / "sqlite" / "taybct.db"
                if not db_path.is_file():
                    raise RuntimeError("SQLite 数据库文件不存在: %s" % db_path)
                backup_dir = root / ".taybct" / "backup" / ("db-sqlite-" + time.strftime("%Y%m%d-%H%M%S"))
                backup_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(db_path, backup_dir / db_path.name)
                conn = sqlite3.connect(str(db_path), timeout=30)
                try:
                    conn.executescript("BEGIN IMMEDIATE;\n" + sql_text + "\nCOMMIT;")
                except Exception as exc:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    raise RuntimeError("SQLite SQL 执行失败并已回滚: %s（备份在 %s）" % (exc, backup_dir))
                finally:
                    conn.close()
                emit({"ok": True, "applied": True, "target": "sqlite", "dbPath": str(db_path), "backupDir": str(backup_dir), "message": "SQLite 增量 SQL 执行成功，原库已备份"}, as_json=True)
                return 0

            # postgres：通过运行中的 compose 容器执行 psql
            scaffold = (args.container or "").split("-postgres")[0]
            if not args.container:
                # 从 pom artifactId / 模块判断 scaffold
                from inspect_project import detect_scaffold
                from upg_common import read_spec
                sc, _ = detect_scaffold(root, root / "pom.xml", read_spec(root))
                args.container = "taybct-%s-postgres" % (sc or "cloud")
            rc_ps, ps_out = run_capture(["docker", "ps", "--format", "{{.Names}}"], timeout=15)
            running = ps_out.splitlines() if rc_ps == 0 else []
            if args.container not in running:
                raise RuntimeError("PostgreSQL 容器 %s 未运行（当前运行容器: %s）。请先启动 PostgreSQL 或用 --container 指定运行中的容器名。" % (args.container, ", ".join(running[:10]) or "无"))

            import subprocess
            p = subprocess.run(
                ["docker", "exec", "-i", args.container, "psql", "-U", "postgres", "-d", args.database, "-v", "ON_ERROR_STOP=1"],
                input=sql_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
            )
            out_txt = (p.stdout or b"").decode("utf-8", errors="replace")
            err_txt = (p.stderr or b"").decode("utf-8", errors="replace")
            emit({
                "ok": p.returncode == 0, "applied": True, "target": "postgres", "container": args.container, "database": args.database,
                "returnCode": p.returncode, "stdout": out_txt[-2000:], "stderr": err_txt[-1000:],
            }, as_json=True)
            return 0 if p.returncode == 0 else 1

        raise RuntimeError("未知子命令")
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
