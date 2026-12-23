#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Audit open-source license compliance for Maven / Gradle projects (stdlib only).

Usage:
  python audit_license.py --repo /path/to/repo [--repo /path/to/other] \
      [--holder "taybct (https://github.com/taybct)"] \
      [--out license-audit-report.md] [--json-out license-audit-report.json] \
      [--check-jars]

Checks per repository:
  - LICENSE present, Apache-2.0 full text (incl. APPENDIX), placeholder left?
  - NOTICE present, version matches pom, referenced docs exist, misleading wording
  - README mentions license
  - pom.xml: <licenses>, <developers>, <scm>, phone-like developer emails
  - Source files: missing headers, non-Apache headers, copyright holder mismatch
  - Source files outside project groupId package path (possible copied code)
  - docs/modifications.md present
  - THIRD-PARTY.txt present, entry count, unknown licenses
  - license-maven-plugin bound to default build (workspace pollution risk)
  - LICENSE / NOTICE packaged into META-INF (Maven resources, Gradle Jar)
  - legacy license.txt at repo root
  - optional: existing jar files contain META-INF/LICENSE and META-INF/NOTICE

Exit code: 0 when no FAIL, 1 when at least one FAIL item exists.
"""
import argparse
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IGNORED_DIRS = {
    "target", "build", "out", "bin", "dist",
    ".git", ".idea", ".gradle", ".vscode", "node_modules",
}
SOURCE_EXTS = (".java", ".kt", ".groovy", ".scala")
HEADER_PAT = re.compile(r"Copyright|Licensed under|SPDX-License-Identifier", re.IGNORECASE)
NON_APACHE_PAT = re.compile(
    r"GNU (?:Lesser |Affero )?General Public License|Eclipse Public License|Mozilla Public License|"
    r"\bLGPL\b|\bAGPL\b|\bGPL\b|\bEPL\b|\bMPL\b|\bCDDL\b",
    re.IGNORECASE,
)
COPYRIGHT_LINE_PAT = re.compile(r"Copyright\s*(?:\(c\)|©)?.*", re.IGNORECASE)
PHONE_EMAIL_PAT = re.compile(r"\b1[3-9]\d{9}@")
BINARY_SUFFIXES = {
    ".jar", ".war", ".class", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf",
    ".zip", ".gz", ".tar", ".db", ".sqlite", ".sqlite3", ".woff", ".woff2", ".ttf",
}


def rel(root, path):
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def walk(root, exts=None, include_build=False):
    skip = set(IGNORED_DIRS)
    if include_build:
        skip -= {"target", "build", "out", "bin", "dist"}
    for dp, dn, fs in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in skip)
        for name in sorted(fs):
            if exts and not name.lower().endswith(exts):
                continue
            yield Path(dp) / name


def read_text(path, limit=None):
    """Read a text file; return None for binary/unreadable files."""
    try:
        if path.suffix.lower() in BINARY_SUFFIXES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:4096]:
        return None
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    text = data.decode("utf-8", errors="replace")
    return text[:limit] if limit else text


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def child(elem, name):
    if elem is None:
        return None
    for c in list(elem):
        if local(c.tag) == name:
            return c
    return None


def parse_pom(pom):
    info = {
        "artifact_id": "", "version": "", "group_id": "", "raw": "",
        "has_licenses": False, "license_names": [],
        "has_developers": False, "developer_emails": [],
        "has_scm": False, "scm_url": "", "url": "",
    }
    text = read_text(pom)
    if text is None:
        return info
    info["raw"] = text
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        return info
    info["artifact_id"] = (child(root, "artifactId").text or "").strip() if child(root, "artifactId") is not None else ""
    url_el = child(root, "url")
    info["url"] = (url_el.text or "").strip() if url_el is not None else ""
    version_el = child(root, "version")
    if version_el is None or not (version_el.text or "").strip():
        version_el = child(child(root, "parent"), "version")
    info["version"] = (version_el.text or "").strip() if version_el is not None else ""
    group_el = child(root, "groupId")
    if group_el is None or not (group_el.text or "").strip():
        group_el = child(child(root, "parent"), "groupId")
    info["group_id"] = (group_el.text or "").strip() if group_el is not None else ""

    licenses_el = child(root, "licenses")
    if licenses_el is not None:
        entries = list(licenses_el)
        info["has_licenses"] = len(entries) > 0
        for entry in entries:
            name_el = child(entry, "name")
            if name_el is not None and (name_el.text or "").strip():
                info["license_names"].append((name_el.text or "").strip())

    developers_el = child(root, "developers")
    if developers_el is not None:
        info["has_developers"] = len(list(developers_el)) > 0
        for el in developers_el.iter():
            if local(el.tag) == "email" and (el.text or "").strip():
                info["developer_emails"].append((el.text or "").strip())

    scm_el = child(root, "scm")
    if scm_el is not None:
        info["has_scm"] = True
        scm_url_el = child(scm_el, "url")
        info["scm_url"] = (scm_url_el.text or "").strip() if scm_url_el is not None else ""
    return info


def scan_sources(root, holder):
    result = {
        "total": 0, "missing": [], "non_apache": [], "mismatched": [], "holders": Counter(),
    }
    for path in walk(root, SOURCE_EXTS):
        result["total"] += 1
        text = read_text(path, limit=2500)
        if text is None:
            continue
        if not HEADER_PAT.search(text[:2000]):
            result["missing"].append(rel(root, path))
            continue
        head = text[:2000]
        if NON_APACHE_PAT.search(head):
            result["non_apache"].append(rel(root, path))
        lines = [m.group(0).strip() for m in COPYRIGHT_LINE_PAT.finditer(head)]
        if lines:
            line = lines[0][:180]
            result["holders"][line] += 1
            if holder and holder.lower() not in line.lower():
                result["mismatched"].append({"file": rel(root, path), "line": line})
    return result


def third_party_candidates(root, group_id):
    if not group_id:
        return []
    prefix = group_id.replace(".", "/") + "/"
    out = []
    for path in walk(root, SOURCE_EXTS):
        r = rel(root, path)
        parts = re.split(r"(?:^|/)src/(?:main|test)/java/", r, maxsplit=1)
        if len(parts) != 2:
            continue
        if not parts[1].startswith(prefix):
            out.append(r)
    return out


def scan_jars(root, limit=20):
    stamp = 0.0
    for name in ("LICENSE", "NOTICE", "pom.xml", "build.gradle", "build.gradle.kts"):
        p = root / name
        if p.exists():
            stamp = max(stamp, p.stat().st_mtime)
    jars = []
    for path in walk(root, (".jar",), include_build=True):
        low = path.name.lower()
        if any(token in low for token in ("-sources", "-javadoc", "-plain")):
            continue
        try:
            jars.append((path.stat().st_mtime, path))
        except OSError:
            continue
    jars.sort(key=lambda x: x[0], reverse=True)
    checked = []
    for mtime, path in jars[:limit]:
        try:
            with zipfile.ZipFile(path) as zf:
                names = {n.lower() for n in zf.namelist()}
            checked.append({
                "jar": rel(root, path),
                "license": "meta-inf/license" in names,
                "notice": "meta-inf/notice" in names,
                "stale": stamp > 0 and mtime < stamp - 1,
            })
        except (OSError, zipfile.BadZipFile):
            checked.append({"jar": rel(root, path), "license": False, "notice": False, "stale": True, "error": "unreadable"})
    return checked, len(jars)


def audit_repo(repo, holder, check_jars):
    root = Path(repo).resolve()
    checks = []

    def add(item, status, detail="", items=None):
        entry = {"item": item, "status": status, "detail": detail}
        if items:
            entry["items"] = items[:50]
        checks.append(entry)

    if not root.exists():
        add("仓库路径", "FAIL", f"路径不存在: {root}")
        return {"name": root.name, "path": str(root), "checks": checks, "summary": summarize(checks)}

    # --- pom / 项目元数据 ---
    pom_path = root / "pom.xml"
    pom = parse_pom(pom_path) if pom_path.exists() else {}
    pom_raw = pom.get("raw", "")

    # 1. LICENSE
    license_path = root / "LICENSE"
    license_text = read_text(license_path)
    if license_text is None:
        add("LICENSE 文件", "FAIL", "根目录缺少 LICENSE（文件名需全大写、无扩展名）")
    else:
        line_count = len(license_text.splitlines())
        is_apache = "Apache License" in license_text and "Version 2.0" in license_text
        if is_apache:
            if "APPENDIX" in license_text and line_count >= 170:
                add("LICENSE 文件", "PASS", f"Apache 2.0 全文完整（{line_count} 行，含 APPENDIX）")
            else:
                add("LICENSE 文件", "FAIL", f"Apache 2.0 文本不完整（{line_count} 行，APPENDIX={'APPENDIX' in license_text}）")
            if "[yyyy]" in license_text or "[name of copyright owner]" in license_text:
                add("LICENSE 版权占位符", "WARN", "APPENDIX 仍含未填写的 [yyyy] / [name of copyright owner]")
        else:
            add("LICENSE 文件", "INFO", f"非 Apache 2.0 文本（{line_count} 行），按项目实际许可证人工核对")

    # 2. NOTICE
    notice_path = root / "NOTICE"
    notice_text = read_text(notice_path)
    if notice_text is None:
        add("NOTICE 文件", "FAIL", "根目录缺少 NOTICE")
    else:
        if "Copyright" not in notice_text[:2000]:
            add("NOTICE 版权行", "WARN", "NOTICE 前 2000 字符未见 Copyright 行")
        m = re.search(r"\(v?([0-9][0-9A-Za-z.\-]*)\)", notice_text[:300])
        notice_version = m.group(1) if m else ""
        if pom.get("version"):
            if notice_version and notice_version != pom["version"]:
                add("NOTICE 版本一致", "WARN", f"NOTICE 版本 {notice_version} ≠ pom 版本 {pom['version']}")
            elif not notice_version:
                add("NOTICE 版本一致", "WARN", f"NOTICE 未标版本号，pom 版本为 {pom['version']}")
            else:
                add("NOTICE 版本一致", "PASS", f"版本 {pom['version']} 与 pom 一致")
        refs = sorted(set(re.findall(r"(?:\./)?docs/[\w./\-]+\.md", notice_text)))
        missing_refs = [r for r in refs if not (root / r.lstrip("./")).exists()]
        if missing_refs:
            add("NOTICE 引用文件", "FAIL", "引用了不存在的文件: " + ", ".join(missing_refs))
        elif refs:
            add("NOTICE 引用文件", "PASS", "引用的文档均存在")
        if "included in the distribution" in notice_text.lower():
            add("NOTICE 措辞", "WARN", "含 'included in the distribution'，确认依赖是否真的随发行物分发")

    # 3. README
    readme = None
    for name in ("README.md", "README.MD", "readme.md", "README"):
        if (root / name).exists():
            readme = root / name
            break
    if readme is None:
        add("README 许可证说明", "WARN", "根目录未找到 README")
    else:
        text = read_text(readme) or ""
        if re.search(r"license|licence|许可证", text, re.IGNORECASE):
            add("README 许可证说明", "PASS", f"{readme.name} 含许可证相关内容")
        else:
            add("README 许可证说明", "WARN", f"{readme.name} 未提及许可证")

    # 4. pom.xml 元数据
    if pom_path.exists():
        problems = []
        if not pom.get("has_licenses"):
            problems.append("缺少 <licenses>")
        if not pom.get("has_developers"):
            problems.append("缺少 <developers>")
        if not pom.get("has_scm"):
            problems.append("缺少 <scm>")
        if pom.get("has_licenses") and not any("Apache" in n for n in pom.get("license_names", [])):
            problems.append("license 名称不是 Apache 2.0: " + ", ".join(pom.get("license_names", [])))
        if problems:
            add("pom.xml 元数据", "WARN", "；".join(problems))
        else:
            add("pom.xml 元数据", "PASS", "licenses / developers / scm 均已声明")
        phone_emails = sorted({e for e in pom.get("developer_emails", []) if PHONE_EMAIL_PAT.search(e)})
        if phone_emails:
            add("开发者邮箱隐私", "WARN",
                "疑似手机号邮箱（会随 POM 公开）: " + ", ".join(phone_emails) + "；由仓库所有者决定是否替换")
    else:
        add("pom.xml 元数据", "INFO", "根目录无 pom.xml（非 Maven 项目）")

    # 5. 源码文件头
    src = scan_sources(root, holder)
    if src["total"] == 0:
        add("源码文件头", "INFO", "未发现 Java/Kotlin/Groovy/Scala 源文件")
    else:
        covered = src["total"] - len(src["missing"])
        if src["missing"]:
            add("源码文件头", "FAIL",
                f"{len(src['missing'])}/{src['total']} 个源文件缺少版权声明",
                src["missing"])
        else:
            add("源码文件头", "PASS", f"{src['total']}/{src['total']} 个源文件含版权声明")
        if src["non_apache"]:
            add("非 Apache 许可头", "WARN",
                f"{len(src['non_apache'])} 个文件头部含其他许可证字样（LGPL/GPL/EPL 等），须人工确认兼容性",
                src["non_apache"])
        if src["holders"]:
            top = src["holders"].most_common(5)
            summary = "；".join(f"{ln} x{n}" for ln, n in top)
            add("版权行分布", "INFO", summary)
        if holder and src["mismatched"]:
            add("版权归属不一致", "INFO",
                f"{len(src['mismatched'])} 个文件的版权行不含指定归属 '{holder}'（多为第三方原始头，须保留）",
                [f"{m['file']} :: {m['line']}" for m in src["mismatched"]])

    # 6. 可能的复制源码（包路径不在本项目 groupId 下）
    candidates = third_party_candidates(root, pom.get("group_id", ""))
    if candidates:
        add("可能的复制源码", "INFO",
            f"{len(candidates)} 个源文件不在本项目包路径下，需确认原始版权头与修改登记",
            candidates)

    # 7. docs/modifications.md
    mod_path = root / "docs" / "modifications.md"
    if mod_path.exists():
        add("docs/modifications.md", "PASS", "修改登记文件存在")
    elif candidates or (src["non_apache"]):
        add("docs/modifications.md", "WARN", "存在疑似复制/第三方源码但缺少 docs/modifications.md")
    else:
        add("docs/modifications.md", "INFO", "未发现复制源码迹象；如后续复制请登记")

    # 8. THIRD-PARTY.txt
    tp_path = root / "THIRD-PARTY.txt"
    tp_text = read_text(tp_path)
    if tp_text is None:
        add("THIRD-PARTY.txt", "WARN", "未找到 THIRD-PARTY.txt")
    else:
        entries = len(re.findall(r"^[ \t]+\(.+\)[ \t]+.*\([A-Za-z0-9_.\-]+:[A-Za-z0-9_.\-]+:", tp_text, re.M))
        unknown = len(re.findall(r"\(Unknown license\)", tp_text, re.IGNORECASE))
        self_group = re.findall(r"^[ \t]+\(.+\)[ \t]+.*\(" + re.escape(pom.get("group_id", "\0")) + r":", tp_text, re.M) if pom.get("group_id") else []
        detail = f"{entries} 条依赖记录，Unknown license {unknown} 条"
        if self_group:
            detail += f"，含 {len(self_group)} 条自有模块（建议 excludedGroups 排除）"
        if unknown > 0 or self_group:
            add("THIRD-PARTY.txt", "WARN", detail)
        else:
            add("THIRD-PARTY.txt", "PASS", detail)

    # 9. license-maven-plugin 配置
    m = re.search(r"<artifactId>\s*license-maven-plugin\s*</artifactId>(.*?)</plugin>", pom_raw, re.S)
    if m:
        block = m.group(0)
        bound = "<executions>" in block
        excluded = re.search(r"<excludedGroups>\s*([^<]+)\s*</excludedGroups>", block)
        detail = "已配置"
        if excluded:
            detail += f"，excludedGroups={excluded.group(1).strip()}"
        if bound:
            add("license 插件", "WARN", detail + "；<executions> 绑定默认构建，会改写 THIRD-PARTY.txt 污染工作区")
        else:
            add("license 插件", "PASS", detail + "；未绑定默认构建（显式执行 mvn license:aggregate-add-third-party）")
    elif pom_path.exists():
        add("license 插件", "INFO", "未配置 license-maven-plugin，THIRD-PARTY.txt 需其他方式维护")

    # 10. 打包配置：LICENSE/NOTICE -> META-INF
    pom_pack = bool(
        (re.search(r"<targetPath>\s*META-INF\s*</targetPath>", pom_raw)
         and re.search(r"<include>\s*LICENSE\s*</include>", pom_raw)
         and re.search(r"<include>\s*NOTICE\s*</include>", pom_raw))
        or "META-INF/LICENSE" in pom_raw
    )
    gradle_text = ""
    for gname in ("build.gradle", "build.gradle.kts"):
        gp = root / gname
        if gp.exists():
            gradle_text += (read_text(gp) or "")
    gradle_pack = bool(
        "META-INF" in gradle_text and "LICENSE" in gradle_text and "NOTICE" in gradle_text
        and re.search(r"into\s*\(?\s*['\"]META-INF['\"]", gradle_text)
    )
    if pom_pack and (gradle_text == "" or gradle_pack):
        add("打包附带许可文件", "PASS", "Maven/Gradle 打包均配置将 LICENSE/NOTICE 放入 META-INF")
    elif pom_pack and gradle_text and not gradle_pack:
        add("打包附带许可文件", "WARN", "Maven 已配置，Gradle 未检测到 LICENSE/NOTICE -> META-INF 配置")
    elif not pom_pack and gradle_pack:
        add("打包附带许可文件", "WARN" if pom_path.exists() else "PASS",
            "Gradle 已配置，Maven 未检测到 LICENSE/NOTICE -> META-INF 配置")
    elif pom_path.exists() or gradle_text:
        add("打包附带许可文件", "WARN", "未检测到将 LICENSE/NOTICE 打入 META-INF 的配置")
    else:
        add("打包附带许可文件", "INFO", "未找到 Maven/Gradle 构建文件")

    # 11. 遗留 license.txt
    legacy = root / "license.txt"
    if legacy.exists():
        text = read_text(legacy) or ""
        add("遗留 license.txt", "WARN", "根目录存在旧模板 license.txt（内容可能过期，确认无引用后删除）")

    # 12. jar 实际内容（可选）
    if check_jars and (pom_path.exists() or gradle_text):
        checked, total = scan_jars(root)
        if checked:
            fresh = [j for j in checked if not j.get("stale")]
            stale = [j for j in checked if j.get("stale")]
            bad = [j["jar"] for j in fresh if not (j["license"] and j["notice"])]
            if bad:
                add("jar 内 META-INF", "FAIL",
                    f"抽查 {len(fresh)} 个最新构建的 jar，{len(bad)} 个缺少 META-INF/LICENSE 或 NOTICE", bad)
            elif fresh:
                detail = f"抽查 {len(fresh)} 个最新构建的 jar，均含 META-INF/LICENSE 与 NOTICE"
                if stale:
                    detail += f"（另有 {len(stale)} 个旧构建产物早于构建配置修改，未计入；重新打包后再校验）"
                    add("jar 内 META-INF", "WARN", detail)
                else:
                    add("jar 内 META-INF", "PASS", detail)
            else:
                add("jar 内 META-INF", "WARN",
                    f"抽查 {len(checked)}/{total} 个 jar 均为旧构建产物（早于 LICENSE/NOTICE 或构建配置修改），请重新打包后再校验")
        else:
            add("jar 内 META-INF", "INFO", "未找到已构建的 jar（先打包再检查）")

    return {
        "name": root.name,
        "path": str(root),
        "checks": checks,
        "summary": summarize(checks),
    }


def summarize(checks):
    summary = {"PASS": 0, "WARN": 0, "FAIL": 0, "INFO": 0}
    for c in checks:
        summary[c["status"]] = summary.get(c["status"], 0) + 1
    return summary


def render_markdown(reports):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["# License Compliance Audit Report", "", f"生成时间：{now}", ""]
    icon = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL", "INFO": "INFO"}
    for r in reports:
        s = r["summary"]
        verdict = "需处理（存在 FAIL）" if s["FAIL"] else ("需关注（无 FAIL）" if s["WARN"] else "通过")
        lines += [f"## {r['name']}", "", f"- 路径：`{r['path']}`", f"- 结论：**{verdict}**（PASS {s['PASS']} / WARN {s['WARN']} / FAIL {s['FAIL']} / INFO {s['INFO']}）", ""]
        lines += ["| 检查项 | 状态 | 说明 |", "|---|---|---|"]
        for c in r["checks"]:
            detail = c["detail"].replace("|", "\\|")
            lines.append(f"| {c['item']} | {icon.get(c['status'], c['status'])} | {detail} |")
        details = [c for c in r["checks"] if c.get("items")]
        if details:
            lines += ["", "### 明细", ""]
            for c in details:
                lines.append(f"**{c['item']}**")
                for it in c["items"]:
                    lines.append(f"- `{it}`")
                lines.append("")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Audit license compliance for Maven/Gradle projects")
    parser.add_argument("--repo", action="append", required=True, help="Repository path (repeatable)")
    parser.add_argument("--holder", default="", help="Expected copyright holder string in source headers")
    parser.add_argument("--out", help="Write Markdown report to this path")
    parser.add_argument("--json-out", help="Write JSON report to this path")
    parser.add_argument("--check-jars", action="store_true", help="Also inspect built jars for META-INF/LICENSE and NOTICE")
    parser.add_argument("--fail-on-warn", action="store_true", help="Exit 1 when WARN exists (default: only on FAIL)")
    args = parser.parse_args()

    reports = [audit_repo(r, args.holder.strip(), args.check_jars) for r in args.repo]

    total = {"PASS": 0, "WARN": 0, "FAIL": 0, "INFO": 0}
    for r in reports:
        for k in total:
            total[k] += r["summary"].get(k, 0)
        s = r["summary"]
        print(f"[{r['name']}] PASS={s['PASS']} WARN={s['WARN']} FAIL={s['FAIL']} INFO={s['INFO']}")
        for c in r["checks"]:
            if c["status"] in ("FAIL", "WARN"):
                print(f"  {c['status']}: {c['item']} - {c['detail']}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(reports), encoding="utf-8")
        print(f"Markdown report -> {out}")
    if args.json_out:
        jout = Path(args.json_out)
        jout.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "holder": args.holder,
            "totals": total,
            "reports": [{**r, "checks": [{k: v for k, v in c.items()} for c in r["checks"]]} for r in reports],
        }
        jout.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON report -> {jout}")

    print(f"TOTAL PASS={total['PASS']} WARN={total['WARN']} FAIL={total['FAIL']} INFO={total['INFO']}")
    if total["FAIL"] > 0 or (args.fail_on_warn and total["WARN"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
