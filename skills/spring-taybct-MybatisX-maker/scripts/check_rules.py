#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成后规则检查器（对应 12 条固化规则 + 阿里规范排版检查）。

用法：
    python check_rules.py --model model.json --java-root <src/main/java> --xml-root <src/main/resources> \
        [--report report.md] [--quiet]

输出：逐条 PASS/FAIL/WARN，FAIL 时退出码 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BASE_COLUMNS = {
    "id": "id",
    "create_user": "createUser",
    "create_time": "createTime",
    "update_user": "updateUser",
    "update_time": "updateTime",
    "is_deleted": "isDeleted",
    "unique_key": "uniqueKey",
}
AUDIT_COLS = ["id", "create_user", "create_time", "update_user", "update_time"]

FIELD_RE = re.compile(
    r"((?:^[ \t]*@[^\r\n]*\r?\n)*)"
    r"^[ \t]*private[ \t]+(?!static)([\w.$<>\[\], ?]+?)[ \t]+(\w+)[ \t]*(?:=[^;]*)?;",
    re.M,
)
CLASS_RE = re.compile(r"public\s+(?:class|interface|enum)\s+(\w+)([^{]*)\{")
PK_ANN = "@TableFieldDefault(handler = TableFieldDefaultPKHandler.class)"
UK_ANN = "@TableFieldDefault(handler = TableFieldDefaultUKHandler.class)"
DEL_ANN = '@TableFieldDefault("0")'
JSON_ANN = "@TableFieldJSON"


class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str, str]] = []  # (table, level, code, message)

    def add(self, table: str, level: str, code: str, message: str) -> None:
        self.items.append((table, level, code, message))

    def ok(self, table: str, code: str, message: str) -> None:
        self.add(table, "PASS", code, message)

    def fail(self, table: str, code: str, message: str) -> None:
        self.add(table, "FAIL", code, message)

    def warn(self, table: str, code: str, message: str) -> None:
        self.add(table, "WARN", code, message)

    def counts(self) -> tuple[int, int, int]:
        p = sum(1 for i in self.items if i[1] == "PASS")
        f = sum(1 for i in self.items if i[1] == "FAIL")
        w = sum(1 for i in self.items if i[1] == "WARN")
        return p, f, w


def read(path: Path) -> str | None:
    if not path.exists():
        return None
    # 按字节读取，保留原始换行符（CRLF/LF），便于检查换行是否符合项目约定
    return path.read_bytes().decode("utf-8")


def parse_fields(src: str) -> dict[str, dict]:
    """提取非 static 字段：{fieldName: {type, anns}}"""
    result: dict[str, dict] = {}
    for m in FIELD_RE.finditer(src):
        anns, typ, name = m.group(1), m.group(2).strip(), m.group(3)
        result[name] = {"type": typ, "anns": anns}
    return result


def expected_base(columns: set[str]) -> str | None:
    audit = all(c in columns for c in AUDIT_COLS)
    if audit and "is_deleted" in columns and "unique_key" in columns:
        return "UniqueDeleteLogic"
    if audit and "is_deleted" in columns:
        return "DeleteLogicEntity"
    if audit:
        return "BaseEntity"
    return None


def check_table(table: dict, base_pkg: str, java_root: Path, xml_root: Path, rep: Report) -> None:
    tname = table["className"]
    tfile = f"{tname} ({table['tableName']})"
    fields = table["fields"]
    columns = {f["columnName"] for f in fields}
    field_by_col = {f["columnName"]: f for f in fields}
    obj_fields = [f for f in fields if f["shortTypeName"] == "Object"]

    pkg_root = java_root / Path(*base_pkg.split("."))
    paths = {
        "domain": pkg_root / "domain" / f"{tname}.java",
        "add": pkg_root / "dto" / "add" / f"{tname}AddDTO.java",
        "update": pkg_root / "dto" / "update" / f"{tname}UpdateDTO.java",
        "query": pkg_root / "dto" / "query" / "dto" / f"{tname}QueryDTO.java",
        "body": pkg_root / "dto" / "query" / "body" / f"{tname}QueryBody.java",
        "imp": pkg_root / "poi" / "imp" / f"{tname}ImpDTO.java",
        "exp": pkg_root / "poi" / "exp" / f"{tname}ExpVO.java",
        "controller": pkg_root / "controller" / f"{tname}Controller.java",
        "service": pkg_root / "service" / f"I{tname}Service.java",
        "serviceImpl": pkg_root / "service" / "impl" / f"{tname}ServiceImpl.java",
        "mapper": pkg_root / "mapper" / f"{tname}Mapper.java",
    }
    xml_path = xml_root / "mapper" / f"{tname}Mapper.xml"

    sources: dict[str, str] = {}
    for key, path in paths.items():
        text = read(path)
        if text is None:
            rep.fail(tfile, "FILES", f"缺少生成文件: {path}")
            sources[key] = ""
        else:
            sources[key] = text
    xml_text = read(xml_path)
    if xml_text is None:
        rep.fail(tfile, "FILES", f"缺少生成文件: {xml_path}")
        xml_text = ""

    # ---------------- 规则 1/2/3/10：domain 字段注解 ----------------
    domain_src = sources["domain"]
    domain_fields = parse_fields(domain_src) if domain_src else {}
    domain_pk = [f for f in fields if f["pk"] and f["fieldName"] in domain_fields]
    if not domain_pk:
        rep.ok(tfile, "R1", "domain 无独立主键字段（主键已由父类承载或由模板处理），R1 跳过")
    else:
        bad = [f["fieldName"] for f in domain_pk if PK_ANN not in domain_fields[f["fieldName"]]["anns"]]
        if bad:
            rep.fail(tfile, "R1", f"domain 主键字段缺少 @TableFieldDefault(PKHandler): {bad}")
        else:
            rep.ok(tfile, "R1", "domain 主键字段均带 @TableFieldDefault(handler = TableFieldDefaultPKHandler.class)")

    if "isDeleted" in domain_fields:
        ok = DEL_ANN in domain_fields["isDeleted"]["anns"]
        (rep.ok if ok else rep.fail)(tfile, "R2", "domain.isDeleted 带 @TableFieldDefault(\"0\")" if ok
                                     else "domain.isDeleted 缺少 @TableFieldDefault(\"0\")")
    else:
        rep.ok(tfile, "R2", "domain 不含 isDeleted 字段（由父类承载），R2 无需检查")

    if "uniqueKey" in domain_fields:
        ok = UK_ANN in domain_fields["uniqueKey"]["anns"]
        (rep.ok if ok else rep.fail)(tfile, "R3", "domain.uniqueKey 带 @TableFieldDefault(UKHandler)" if ok
                                     else "domain.uniqueKey 缺少 @TableFieldDefault(handler = TableFieldDefaultUKHandler.class)")
    else:
        rep.ok(tfile, "R3", "domain 不含 uniqueKey 字段（由父类承载或无该列），R3 无需检查")

    obj_in_domain = [f for f in obj_fields if f["fieldName"] in domain_fields]
    bad_obj = [f["fieldName"] for f in obj_in_domain if JSON_ANN not in domain_fields[f["fieldName"]]["anns"]]
    if bad_obj:
        rep.fail(tfile, "R10", f"domain 中 Object 类型字段缺少 @TableFieldJSON: {bad_obj}")
    else:
        names = [f["fieldName"] for f in obj_in_domain]
        rep.ok(tfile, "R10", f"domain 中 Object 类型字段均带 @TableFieldJSON {names or '（无 Object 字段）'}")

    # ---------------- 规则 4/5/6：DTO 去掉基础字段 ----------------
    base_field_names = set(BASE_COLUMNS.values())
    for code, key, label in [("R4", "add", "AddDTO"), ("R5", "update", "UpdateDTO"), ("R6", "imp", "ImpDTO")]:
        src = sources[key]
        if not src:
            continue
        present = base_field_names & set(parse_fields(src).keys())
        if present:
            rep.fail(tfile, code, f"{label} 仍包含基础字段: {sorted(present)}")
        else:
            rep.ok(tfile, code, f"{label} 已移除 7 个基础字段（id/createUser/createTime/updateUser/updateTime/isDeleted/uniqueKey）")

    # ---------------- 规则 7/8/9：domain 继承 ----------------
    exp = expected_base(columns)
    m = CLASS_RE.search(domain_src)
    declared_ext = None
    implements_serializable = False
    if m:
        header = m.group(2)
        em = re.search(r"extends\s+(\w+)\s*<", header)
        declared_ext = em.group(1) if em else None
        implements_serializable = "implements" in header and "Serializable" in header
    code = "R7" if exp == "BaseEntity" else ("R8" if exp == "DeleteLogicEntity" else ("R9" if exp == "UniqueDeleteLogic" else "R7-9"))
    base_present = base_field_names & set(domain_fields.keys())
    if exp:
        problems = []
        if declared_ext != exp:
            problems.append(f"应继承 {exp}，实际为 {declared_ext or ('implements Serializable' if implements_serializable else '未继承')}")
        if "@EqualsAndHashCode(callSuper = true)" not in domain_src:
            problems.append("缺少 @EqualsAndHashCode(callSuper = true)")
        if base_present:
            problems.append(f"仍包含应由父类承载的基础字段: {sorted(base_present)}")
        if problems:
            rep.fail(tfile, code, "；".join(problems))
        else:
            rep.ok(tfile, code, f"domain 正确继承 {exp} 并带 @EqualsAndHashCode(callSuper = true)，基础字段已移除")
    else:
        problems = []
        if not implements_serializable:
            problems.append("不满足继承条件时应 implements Serializable")
        missing_fields = [f["fieldName"] for f in fields if f["fieldName"] not in domain_fields]
        if missing_fields:
            problems.append(f"不继承父类时 domain 应保留全部字段，缺少: {missing_fields}")
        if problems:
            rep.fail(tfile, code, "；".join(problems))
        else:
            rep.ok(tfile, code, "domain 不满足继承条件（审计字段不完整）→ implements Serializable 且保留全部字段")

    # 主键处理：继承父类后主键字段被移除，需确认 domain 不含 id（规则 7/8/9 的基础字段移除已覆盖）

    # ---------------- 规则 11：QueryDTO 与 Mapper XML 去掉 Object 字段 ----------------
    query_src = sources["query"]
    if query_src:
        q_fields = parse_fields(query_src)
        obj_names = [f["fieldName"] for f in obj_fields]
        bad_q = [n for n in obj_names if n in q_fields]
        if bad_q:
            rep.fail(tfile, "R11-DTO", f"QueryDTO 仍包含 Object 类型字段: {bad_q}")
        else:
            rep.ok(tfile, "R11-DTO", "QueryDTO 已移除 Object 类型字段（json/jsonb）")

        # Selection 字段存在性（主键/普通字段过滤后）
        missing_sel = []
        for f in fields:
            if f["shortTypeName"] == "Object":
                continue
            if f["pk"] and f["fieldName"] not in q_fields:
                missing_sel.append(f["fieldName"])
        if missing_sel:
            rep.warn(tfile, "R11-SEL", f"QueryDTO 缺少主键字段（可能被基础字段规则移除）: {missing_sel}")
        extra_obj = [f["fieldName"] for f in obj_fields if f["fieldName"] in q_fields]
        if extra_obj:
            rep.fail(tfile, "R11-SEL", f"QueryDTO 仍存在 Object 字段: {extra_obj}")

    if xml_text:
        cond = re.search(r'<sql\s+id="DTO_Condition">(.*?)</sql>', xml_text, re.S)
        if cond:
            block = cond.group(1)
            bad_cond = []
            for f in obj_fields:
                if re.search(r"\b" + re.escape(f["fieldName"]) + r"\b", block) or re.search(
                    r"\b" + re.escape(f["columnName"]) + r"\b", block
                ):
                    bad_cond.append(f["fieldName"])
            if bad_cond:
                rep.fail(tfile, "R11-XML", f"Mapper XML 的 DTO_Condition 仍包含 Object 字段查询条件: {bad_cond}")
            else:
                rep.ok(tfile, "R11-XML", "Mapper XML 的 DTO_Condition 已移除 Object 字段查询条件")
        else:
            rep.fail(tfile, "R11-XML", "Mapper XML 未找到 <sql id=\"DTO_Condition\"> 区块")
    else:
        rep.fail(tfile, "R11-XML", "Mapper XML 为空，无法检查")

    # ---------------- 规则 12：ExpVO 去掉 Object 字段 ----------------
    exp_src = sources["exp"]
    if exp_src:
        e_fields = parse_fields(exp_src)
        bad_e = [f["fieldName"] for f in obj_fields if f["fieldName"] in e_fields]
        if bad_e:
            rep.fail(tfile, "R12", f"ExpVO 仍包含 Object 类型字段: {bad_e}")
        else:
            rep.ok(tfile, "R12", "ExpVO 已移除 Object 类型字段（json/jsonb）")

    # ---------------- Mapper XML 基础检查 ----------------
    if xml_text:
        try:
            ET.fromstring(xml_text)
            rep.ok(tfile, "XML-WELLFORMED", "Mapper XML 可被 ElementTree 正常解析")
        except ET.ParseError as e:
            rep.fail(tfile, "XML-WELLFORMED", f"Mapper XML 解析失败: {e}")

    # ---------------- 排版规范检查（Java） ----------------
    for key, label in [
        ("domain", "domain"), ("controller", "Controller"), ("service", "Service 接口"),
        ("serviceImpl", "ServiceImpl"), ("mapper", "Mapper 接口"), ("add", "AddDTO"),
        ("update", "UpdateDTO"), ("query", "QueryDTO"), ("body", "QueryBody"),
        ("imp", "ImpDTO"), ("exp", "ExpVO"),
    ]:
        src = sources.get(key, "")
        if not src:
            continue
        check_java_style(tfile, label, src, rep)
    if xml_text:
        check_xml_style(tfile, xml_text, rep)


def check_java_style(tfile: str, label: str, src: str, rep: Report) -> None:
    problems: list[str] = []
    warns: list[str] = []
    lines = src.split("\n")
    # 换行
    if "\r\r\n" in src:
        problems.append("存在 \\r\\r\\n 重复回车换行（换行符被二次翻译）")
    elif "\n" in src and "\r\n" not in src:
        warns.append("文件非 CRLF 换行（项目约定 CRLF）")
    # Tab
    if "\t" in src:
        problems.append("存在 Tab 字符（禁止使用 Tab 缩进）")
    # 行宽与缩进
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        if line.startswith("import ") or line.startswith("package "):
            continue
        if len(line) > 120:
            hint = "注解" if line.strip().startswith("@") else "声明/表达式"
            warns.append(f"第 {i} 行（{hint}）长度 {len(line)} 超过 120，建议 AI 复核时按规范换行")
        stripped = line.lstrip(" ")
        if stripped and not stripped.startswith(("*", "*/")):
            lead = len(line) - len(stripped)
            if lead % 4 != 0:
                problems.append(f"第 {i} 行缩进 {lead} 空格不是 4 的倍数")
    # 连续空行
    for m in re.finditer(r"\r?\n\r?\n\r?\n", src):
        problems.append("存在连续 2 个以上空行")
        break
    # 末尾换行
    if src and not src.endswith("\n"):
        problems.append("文件末尾缺少换行")
    # import 检查
    imports = re.findall(r"^import\s+(?:static\s+)?([\w.*]+)\s*;", src, re.M)
    body = re.sub(r"^import\s+.*$", "", src, flags=re.M)
    seen = set()
    dup = set()
    for name in imports:
        if name in seen:
            dup.add(name)
        seen.add(name)
    if dup:
        problems.append(f"存在重复 import: {sorted(dup)}")
    unused = []
    for name in imports:
        simple = name.rsplit(".", 1)[-1]
        if simple == "*":
            warns.append(f"使用通配符 import: {name}（模板自带，如需严格符合规范可改为显式 import）")
            continue
        if not re.search(r"\b" + re.escape(simple) + r"\b", body):
            unused.append(name)
    if unused:
        problems.append(f"存在未使用 import: {unused}")
    # 类注释
    cm = CLASS_RE.search(src)
    if cm:
        head = src[: cm.start()]
        if "/**" not in head[-1200:] or "@author" not in head[-1200:]:
            problems.append("缺少类级 Javadoc 或 @author")
    # 单行 if 无大括号
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        if re.search(r"\bif\s*\([^)]*\)\s*(?!\{)[^\s{]", line) and "{" not in line:
            problems.append(f"第 {i} 行 if 语句缺少大括号")
    if problems:
        rep.fail(tfile, f"STYLE-{label}", "；".join(problems[:8]) + (" ..." if len(problems) > 8 else ""))
    elif warns:
        rep.warn(tfile, f"STYLE-{label}", "；".join(warns))
    else:
        rep.ok(tfile, f"STYLE-{label}", "阿里规范排版检查通过（4 空格/W120/无 Tab/import 规范/无连续空行）")


def check_xml_style(tfile: str, src: str, rep: Report) -> None:
    problems: list[str] = []
    if "\t" in src:
        problems.append("XML 存在 Tab 字符")
    for i, raw in enumerate(src.split("\n"), 1):
        line = raw.rstrip("\r")
        stripped = line.lstrip(" ")
        if stripped and not stripped.startswith(("<?xml", "<!DOCTYPE", "PUBLIC", '"')):
            lead = len(line) - len(stripped)
            if lead % 4 != 0:
                problems.append(f"第 {i} 行 XML 缩进 {lead} 空格不是 4 的倍数")
    if problems:
        rep.fail(tfile, "STYLE-XML", "；".join(problems[:8]))
    else:
        rep.ok(tfile, "STYLE-XML", "Mapper XML 缩进规范（4 空格、无 Tab）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--java-root", required=True)
    ap.add_argument("--xml-root", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    model = json.loads(Path(args.model).read_text(encoding="utf-8"))
    base_pkg = model["basePackage"]
    java_root = Path(args.java_root)
    xml_root = Path(args.xml_root)
    rep = Report()

    for table in model["tables"]:
        check_table(table, base_pkg, java_root, xml_root, rep)

    lines = []
    for tfile, level, code, message in rep.items:
        lines.append(f"[{level}] {tfile} {code}: {message}")
    p, f, w = rep.counts()
    lines.append("")
    lines.append(f"汇总: PASS {p} / FAIL {f} / WARN {w}")

    text = "\n".join(lines)
    print(text)
    if args.report:
        md = [f"# MyBatisX 生成检查报告", "", f"- 生成时间: {model.get('generatedAt', '')}",
              f"- 基础包: {base_pkg}", f"- 结果: PASS {p} / FAIL {f} / WARN {w}", ""]
        for tfile, level, code, message in rep.items:
            badge = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️"}[level]
            md.append(f"- {badge} **{code}** ({tfile}): {message}")
        Path(args.report).write_text("\n".join(md) + "\n", encoding="utf-8")
        print(f"[check] 报告已写入 {args.report}")
    return 0 if f == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
