#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 SQL、Nacos 配置与 changelog 迁移差异清单（纯只读分析 + 写报告目录，不触碰数据库/Nacos）。

报告输出到 <项目>/.taybct/upgrade-report/（被 .gitignore 忽略，不污染仓库）：
- sql/all-sql-changes.patch 与各文件 diff
- nacos/<group>__<dataId>.diff 与 nacos-summary
- changelog-range.json（breaking / migrations / manualConfirm / handover）
- SUMMARY.md（给用户确认用的中文清单）

用法:
  python migration_diff.py --dir D:/proj --old-dir A --new-dir B --from 3.5.6 --to 3.5.7 --json
"""
import argparse
import difflib
import json
import zipfile
from pathlib import Path

from upg_common import (
    emit, find_nacos_zip, load_project_cfg, parse_semver, read_taybct_const,
    setup_stdio, version_key, walk_rel_files,
)


def text_lines(b):
    return b.decode("utf-8", errors="replace").splitlines()


def udiff(a_bytes, b_bytes, a_label, b_label):
    diff = difflib.unified_diff(text_lines(a_bytes), text_lines(b_bytes), fromfile=a_label, tofile=b_label, lineterm="", n=3)
    lines = list(diff)
    return ("\n".join(lines) + "\n") if lines else ""


def safe_name(s):
    return "".join(c if (c.isalnum() or c in "._-") else "_" for c in s)


def read_ports(root):
    p = root / ".taybct" / "ports.json"
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d.get("ports") if isinstance(d.get("ports"), dict) else d
    except Exception:
        return {}


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="生成 SQL / Nacos / changelog 迁移差异报告（不写业务文件、不碰数据库）")
    ap.add_argument("--dir", required=True, help="用户项目目录")
    ap.add_argument("--old-dir", help="旧版参照目录 A（提供后做 SQL / Nacos zip 文件级 diff）")
    ap.add_argument("--new-dir", help="新版参照目录 B（changelog 与 diff 的新侧来源）")
    ap.add_argument("--from", dest="from_ver", help="起始版本（默认读项目 pom/spec）")
    ap.add_argument("--to", help="目标版本（默认取新版参照 B 的 spec 版本或项目目标）")
    ap.add_argument("--report-dir", help="报告目录（默认 <项目>/.taybct/upgrade-report）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        root = Path(args.dir).expanduser().resolve()
        if not root.is_dir():
            raise RuntimeError("项目目录不存在: %s" % root)
        old_root = Path(args.old_dir).resolve() if args.old_dir else None
        new_root = Path(args.new_dir).resolve() if args.new_dir else None
        report_dir = Path(args.report_dir).resolve() if args.report_dir else root / ".taybct" / "upgrade-report"
        sql_dir = report_dir / "sql"
        nacos_dir = report_dir / "nacos"
        sql_dir.mkdir(parents=True, exist_ok=True)
        nacos_dir.mkdir(parents=True, exist_ok=True)

        from upg_common import parse_pom_info, read_spec
        pom = parse_pom_info(root / "pom.xml") if (root / "pom.xml").is_file() else {}
        spec = read_spec(root)
        from_ver = args.from_ver or pom.get("springTaybctToolsVersion") or (spec.get("framework") or {}).get("version") or ""

        to_ver = args.to or ""
        if not to_ver and new_root:
            to_ver = (read_spec(new_root).get("framework") or {}).get("version") or ""
            if not to_ver and (new_root / "pom.xml").is_file():
                to_ver = parse_pom_info(new_root / "pom.xml").get("springTaybctToolsVersion") or ""

        # 1. SQL diff
        sql_changes = []
        if old_root and new_root:
            fa = {k: v for k, v in walk_rel_files(old_root).items() if k.lower().endswith(".sql")}
            fb = {k: v for k, v in walk_rel_files(new_root).items() if k.lower().endswith(".sql")}
            combined_patch = []
            for rel in sorted(set(fa.keys()) | set(fb.keys())):
                ba = fa[rel].read_bytes() if rel in fa else b""
                bb = fb[rel].read_bytes() if rel in fb else b""
                if ba == bb:
                    continue
                kind = "added" if rel not in fa else ("removed" if rel not in fb else "modified")
                patch = udiff(ba, bb, "a/" + rel if rel in fa else "/dev/null", "b/" + rel if rel in fb else "/dev/null")
                fname = safe_name(rel) + ".diff"
                (sql_dir / fname).write_text(patch, encoding="utf-8")
                combined_patch.append(patch)
                sql_changes.append({"file": rel, "change": kind, "diffFile": str((sql_dir / fname).resolve()), "lines": len(patch.splitlines())})
            (sql_dir / "all-sql-changes.patch").write_text("\n".join(combined_patch), encoding="utf-8")

        # 2. Nacos zip diff
        nacos_changes = []
        za_path = find_nacos_zip(old_root) if old_root else None
        zb_path = find_nacos_zip(new_root) if new_root else None
        if za_path and zb_path:
            def load_zip(zp):
                items = {}
                with zipfile.ZipFile(zp) as z:
                    for name in z.namelist():
                        if name.endswith("/") or name.endswith(".metadata.yml") or "__MACOSX" in name:
                            continue
                        items[name] = z.read(name)
                return items
            na, nb = load_zip(za_path), load_zip(zb_path)
            for name in sorted(set(na.keys()) | set(nb.keys())):
                ba = na.get(name, b"")
                bb = nb.get(name, b"")
                if ba == bb:
                    continue
                kind = "added" if name not in na else ("removed" if name not in nb else "modified")
                parts = name.split("/")
                group = parts[0] if len(parts) >= 2 else "DEFAULT_GROUP"
                data_id = parts[-1]
                patch = udiff(ba, bb, "old/" + name if name in na else "/dev/null", "new/" + name if name in nb else "/dev/null")
                fname = safe_name(name.replace("/", "__")) + ".diff"
                (nacos_dir / fname).write_text(patch, encoding="utf-8")
                # 如果新旧均为非二进制文本，额外存一份新版完整内容供合并参考
                new_ref_file = ""
                if name in nb and b"\x00" not in bb:
                    new_ref_file = str((nacos_dir / (safe_name(name.replace("/", "__")) + ".new")).resolve())
                    Path(new_ref_file).write_bytes(bb)
                nacos_changes.append({
                    "entry": name, "group": group, "dataId": data_id, "change": kind,
                    "diffFile": str((nacos_dir / fname).resolve()), "newRefFile": new_ref_file,
                    "note": "模板配置差异不等于线上配置差异：必须先用 nacos-get 拉取运行中配置合并后再给用户确认",
                })

        # 3. Changelog 区间迁移项（优先读新版参照 B 的 changelog，其次本地）
        cl_path = (new_root / "spec" / "changelog.json") if new_root and (new_root / "spec" / "changelog.json").is_file() else (root / "spec" / "changelog.json")
        cl = json.loads(cl_path.read_text(encoding="utf-8")) if cl_path.is_file() else {"entries": []}
        fc, tc = parse_semver(from_ver), parse_semver(to_ver)
        in_range = []
        if fc and tc:
            in_range = sorted(
                [e for e in (cl.get("entries") or []) if isinstance(e, dict) and parse_semver(e.get("version")) and fc < parse_semver(e["version"]) <= tc],
                key=lambda e: version_key(e.get("version")),
            )
        breaking = [e.get("version") for e in in_range if e.get("breaking")]
        migrations = []
        manual = []
        handover = []
        for e in in_range:
            v = e.get("version", "")
            for m in e.get("migrations") or []:
                migrations.append({"version": v, **m} if isinstance(m, dict) else {"version": v, "summary": str(m)})
            for t in e.get("manualConfirm") or []:
                manual.append({"version": v, "text": str(t)})
            for t in e.get("handover") or []:
                handover.append({"version": v, "text": str(t)})

        target_entry = next((e for e in (cl.get("entries") or []) if e.get("version") == to_ver), None)
        base_from = (spec.get("framework") or {}).get("baseline") or {}
        base_to = (target_entry or {}).get("baseline") or {}
        baseline_diff = {k: {"from": base_from.get(k), "to": base_to.get(k)} for k in set(base_from) | set(base_to) if base_from.get(k) != base_to.get(k)}

        cl_report = {
            "from": from_ver, "to": to_ver, "versionsInRange": [e.get("version") for e in in_range],
            "breakingVersions": breaking, "baselineChanges": baseline_diff,
            "migrations": migrations, "manualConfirm": manual, "handoverNotes": handover,
        }
        (report_dir / "changelog-range.json").write_text(json.dumps(cl_report, ensure_ascii=False, indent=2), encoding="utf-8")

        # Nacos 连接参数（供后续 apply_confirmed.py 使用）
        ports = read_ports(root)
        nacos_port = ports.get("nacos") or 8848
        try:
            nacos_port = int(str(nacos_port).split(":")[0])
        except Exception:
            nacos_port = 8848
        nacos_info = {
            "server": "http://127.0.0.1:%d/nacos" % nacos_port,
            "group": read_taybct_const(root, "NACOS_GROUP", "dev"),
            "namespace": read_taybct_const(root, "NACOS_NAMESPACE", "taybct-3-5-x"),
            "note": "账号密码默认 nacos/nacos，可用环境变量 NACOS_USERNAME / NACOS_PASSWORD 覆盖",
        }

        # SUMMARY.md
        lines = ["# 框架升级迁移确认清单（%s → %s）" % (from_ver, to_ver), ""]
        if breaking:
            lines += ["## ⚠️ Breaking 变更版本", "- 版本: " + ", ".join(breaking), "- 未经用户逐项确认不得继续执行迁移或加 --force。", ""]
        if baseline_diff:
            lines += ["## 基线版本变化"]
            for k, v in baseline_diff.items():
                lines.append("- %s: %s → %s" % (k, v["from"], v["to"]))
            lines.append("")
        lines += ["## SQL 模板变更（共 %d 个文件）" % len(sql_changes)]
        if sql_changes:
            for s in sql_changes:
                lines.append("- [%s] `%s`（详见 `%s`）" % (s["change"], s["file"], s["diffFile"]))
            lines.append("- 注意：模板 SQL 与线上已初始化库结构可能不一致，禁止直接全量重导 taybct.sql！必须摘出增量 DDL 并在确认后执行。")
        else:
            lines.append("- 未提供双参照目录或无 SQL 文件变更。")
        lines.append("")
        lines += ["## Nacos 配置包差异（共 %d 个配置项）" % len(nacos_changes)]
        if nacos_changes:
            for n in nacos_changes:
                lines.append("- [%s] group=`%s` dataId=`%s`" % (n["change"], n["group"], n["dataId"]))
            lines += ["- 目标 Nacos: `%s`（namespace=`%s`）" % (nacos_info["server"], nacos_info["namespace"]),
                      "- 红线：禁止整包重新导入覆盖线上配置！逐项拉取线上当前内容 + 套用模板 diff + 给用户确认后再发布。"]
        else:
            lines.append("- 未提供双参照目录或无 Nacos 配置包差异。")
        lines.append("")
        lines.append("## changelog migrations（%d 项）" % len(migrations))
        for m in migrations:
            lines.append("- [%s/%s] %s（参考: %s）" % (m.get("version", ""), m.get("type", ""), m.get("summary", ""), m.get("reference", "")))
        lines.append("")
        lines.append("## manualConfirm（%d 项）" % len(manual))
        for m in manual:
            lines.append("- [%s] %s" % (m["version"], m["text"]))
        (report_dir / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

        emit({
            "ok": True, "reportDir": str(report_dir.resolve()), "summaryFile": str((report_dir / "SUMMARY.md").resolve()),
            "from": from_ver, "to": to_ver, "breakingVersions": breaking,
            "sqlChangeCount": len(sql_changes), "sqlChanges": sql_changes,
            "nacosChangeCount": len(nacos_changes), "nacosChanges": nacos_changes, "nacosTarget": nacos_info,
            "migrationsCount": len(migrations), "manualConfirmCount": len(manual),
        }, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
