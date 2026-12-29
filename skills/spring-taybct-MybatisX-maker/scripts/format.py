#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对生成的 Java / Mapper XML 做阿里规范排版。

处理顺序：
  1. Java：统一换行（CRLF）/ 去尾空白 / 去多余空行
  2. Java：Javadoc 规范化（星号后补空格、@param 名称列对齐）
  3. Java：import 去重、去未使用（非通配符）、排序分组（第三方在前、java.* 在后，空行分隔）
  4. Java：调用 Eclipse JDT Formatter（4 空格缩进、行宽 120、不重排注释）
  5. XML ：按标签层级用 4 空格缩进（保留 DOCTYPE / 注释 / 文本内容）

用法：
    python format.py --files <生成文件清单.txt> [--jdt/--no-jdt]
文件清单每行一个绝对路径（Java 或 XML），由 run.py 生成。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path.home() / ".workbuddy" / ".cache" / "spring-taybct-mybatisx-maker"

JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const",
    "continue", "default", "do", "double", "else", "enum", "extends", "final", "finally", "float",
    "for", "goto", "if", "implements", "import", "instanceof", "int", "interface", "long", "native",
    "new", "package", "private", "protected", "public", "return", "short", "static", "strictfp",
    "super", "switch", "synchronized", "this", "throw", "throws", "transient", "try", "void",
    "volatile", "while", "true", "false", "null", "var", "record", "yield", "sealed", "permits",
}


# ----------------------------------------------------------------------------
# 基础文本处理
# ----------------------------------------------------------------------------
def to_crlf(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "\r\n")


def normalize_java_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    # 去掉文件头尾空行
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    # 代码中 3 行及以上连续空行压缩为 1 行（Javadoc 块内保留单空行）
    out: list[str] = []
    blank = 0
    for line in lines:
        if line == "":
            blank += 1
            if blank <= 1:
                out.append(line)
        else:
            blank = 0
            out.append(line)
    return "\r\n".join(out) + "\r\n"


# ----------------------------------------------------------------------------
# Javadoc 规范化
# ----------------------------------------------------------------------------
JAVADOC_BLOCK_RE = re.compile(r"/\*\*.*?\*/", re.DOTALL)
PARAM_LINE_RE = re.compile(r"^(\s*\*\s?)@param\s+(\S+)(?:\s+(.*))?$")


def _norm_javadoc_block(block: str) -> str:
    lines = block.split("\n")
    if len(lines) <= 2 and "@param" not in block:
        # 单行 javadoc：/** 内容 */，规范为 /** 内容 */
        content = block[3:-2].strip()
        return f"/** {content} */" if content else "/** */"
    # 规范：以 "*" 开头的行，星号后必须有一个空格（空行 "*" 除外）
    fixed: list[str] = []
    for line in lines:
        m = re.match(r"^(\s*)\*(.*)$", line)
        if not m:
            fixed.append(line)
            continue
        indent, rest = m.group(1), m.group(2)
        if rest.startswith("/"):
            fixed.append(line)
        elif rest == "":
            fixed.append(f"{indent}*")
        elif rest.startswith(" "):
            fixed.append(f"{indent}*{rest}")
        else:
            fixed.append(f"{indent}* {rest}")

    # @param 对齐：同一 Javadoc 块内所有 @param 名称列对齐
    entries = []
    for idx, line in enumerate(fixed):
        m = PARAM_LINE_RE.match(line)
        if m:
            entries.append((idx, m))
    if entries:
        width = max(len(m.group(2)) for _, m in entries)
        for idx, m in entries:
            prefix, name, desc = m.group(1), m.group(2), (m.group(3) or "").strip()
            if desc:
                fixed[idx] = f"{prefix}@param {name.ljust(width)} {desc}"
            else:
                fixed[idx] = f"{prefix}@param {name}"
    return "\n".join(fixed)


def normalize_javadoc(text: str) -> str:
    return JAVADOC_BLOCK_RE.sub(lambda m: _norm_javadoc_block(m.group(0)), text)



# ----------------------------------------------------------------------------
# 超长注解行换行（阿里规范：单行不超过 120 字符）
# ----------------------------------------------------------------------------
def _split_top_level(s: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_str = False
    esc = False
    for ch in s:
        if in_str:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            cur.append(ch)
            continue
        if ch in "([{":
            depth += 1
            cur.append(ch)
            continue
        if ch in ")]}":
            depth -= 1
            cur.append(ch)
            continue
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if cur or parts:
        parts.append("".join(cur).strip())
    return parts


def wrap_long_annotations(text: str, limit: int = 120) -> str:
    """把超过 limit 的单行注解按参数拆成多行（续行缩进 8 空格）。"""
    src = text.replace("\r\n", "\n")
    trailing = src.endswith("\n")
    lines = src.split("\n")
    if trailing:
        lines = lines[:-1]
    out: list[str] = []
    for line in lines:
        st = line.strip()
        if len(line) > limit and st.startswith("@") and st.endswith(")") and "(" in st and "," in st:
            lp = st.find("(")
            head = st[: lp + 1]
            args = _split_top_level(st[lp + 1:-1])
            if len(args) > 1:
                indent = line[: len(line) - len(line.lstrip(" "))]
                cont = indent + " " * 8
                chunks: list[str] = []
                cur: str | None = None
                for idx, a in enumerate(args):
                    piece = a + ("," if idx < len(args) - 1 else ")")
                    if cur is None:
                        cur = indent + head + piece
                    elif len(cur) + 1 + len(piece) <= limit:
                        cur += " " + piece
                    else:
                        chunks.append(cur)
                        cur = cont + piece
                chunks.append(cur)
                out.extend(chunks)
                continue
        out.append(line)
    return "\r\n".join(out) + ("\r\n" if trailing else "")

# ----------------------------------------------------------------------------
# import 整理
# ----------------------------------------------------------------------------
IMPORT_RE = re.compile(r"^import\s+(static\s+)?([\w.*]+)\s*;\s*$")
IMPORT_LINE_RE = re.compile(r"^import\s+(?:static\s+)?[\w.*]+\s*;\s*$")


def _simple_name(full: str) -> str:
    return full.rsplit(".", 1)[-1]


def reorder_imports(text: str) -> tuple[str, list[str]]:
    lines = text.split("\n")
    import_idx = [i for i, line in enumerate(lines) if IMPORT_LINE_RE.match(line.strip())]
    removed: list[str] = []
    if not import_idx:
        return text, removed

    start, end = import_idx[0], import_idx[-1]
    block = lines[start:end + 1]
    body = "\n".join(lines[:start] + lines[end + 1:])

    kept: list[str] = []
    seen: set[str] = set()
    for raw in block:
        s = raw.strip()
        if not s:
            continue
        m = IMPORT_RE.match(s)
        if not m:
            continue
        is_static, name = bool(m.group(1)), m.group(2)
        if name in seen:
            continue
        seen.add(name)
        simple = _simple_name(name)
        if not is_static and simple != "*":
            if not re.search(r"\b" + re.escape(simple) + r"\b", body):
                removed.append(name)
                continue
        kept.append(("static " if is_static else "") + name)

    static_imports = sorted({k for k in kept if k.startswith("static ")})
    normal = sorted({k for k in kept if not k.startswith("static ")})
    third_party = [k for k in normal if not k.startswith(("java.", "javax."))]
    jdk = [k for k in normal if k.startswith(("java.", "javax."))]

    groups: list[list[str]] = []
    if static_imports:
        groups.append(static_imports)
    if third_party:
        groups.append(third_party)
    if jdk:
        groups.append(jdk)

    new_block: list[str] = []
    for gi, group in enumerate(groups):
        if gi > 0:
            new_block.append("")
        for name in group:
            new_block.append(f"import {name};")

    new_lines = lines[:start] + new_block + lines[end + 1:]
    return "\n".join(new_lines), removed


# ----------------------------------------------------------------------------
# XML 缩进
# ----------------------------------------------------------------------------
def format_xml(text: str) -> str:
    """按标签层级用 4 空格重排 XML 标签行；DOCTYPE 与纯文本行（SQL 片段）保持原有缩进。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    level = 0
    in_doctype = False
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        orig_indent = len(raw) - len(raw.lstrip(" "))
        if in_doctype:
            out.append(" " * orig_indent + s)
            if s.endswith(">"):
                in_doctype = False
            continue
        if s.startswith("<?xml"):
            out.append(s)
            continue
        if s.startswith("<!DOCTYPE"):
            out.append(" " * orig_indent + s)
            if not s.endswith(">"):
                in_doctype = True
            continue
        if s.startswith("</"):
            level = max(0, level - 1)
            out.append("    " * level + s)
            continue
        if s.startswith("<!--"):
            out.append("    " * level + s)
            continue
        if s.startswith("<"):
            out.append("    " * level + s)
            if not s.endswith("/>") and "</" not in s:
                level += 1
            continue
        # 纯文本行（SQL 片段、注释文本等）：沿用原缩进，不改变其相对结构
        out.append(" " * orig_indent + s)
    return "\r\n".join(out) + "\r\n"


# ----------------------------------------------------------------------------
# JDT 格式化
# ----------------------------------------------------------------------------
def ensure_deps() -> list[str]:
    cp_file = CACHE_DIR / "classpath.txt"
    if not cp_file.exists():
        subprocess.run([sys.executable, str(SCRIPT_DIR / "prepare_deps.py")], check=True)
    cp = [p for p in cp_file.read_text(encoding="utf-8").split(os.pathsep) if p]
    classes = CACHE_DIR / "classes"
    marker = classes / "JdtFmt.class"
    src = SCRIPT_DIR / "java" / "JdtFmt.java"
    if not marker.exists() or marker.stat().st_mtime < src.stat().st_mtime:
        classes.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["javac", "-encoding", "UTF-8", "-cp", os.pathsep.join(cp), "-d", str(classes), str(src)],
            check=True,
        )
    return cp + [str(classes)]


def run_jdt(java_files: list[str]) -> int:
    cp = ensure_deps()
    java_exe = shutil.which("java") or "java"
    # Windows 命令行长度有限，直接传入文件列表（12 个/表，量少）
    cmd = [java_exe, "-cp", os.pathsep.join(cp), "JdtFmt"] + java_files
    proc = subprocess.run(cmd)
    return proc.returncode


# ----------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", required=True, help="生成文件清单（每行一个绝对路径）")
    ap.add_argument("--no-jdt", action="store_true", help="跳过 JDT 格式化（仅跑文本规则）")
    args = ap.parse_args()

    files = [line.strip() for line in Path(args.files).read_text(encoding="utf-8").splitlines() if line.strip()]
    java_files = [f for f in files if f.lower().endswith(".java")]
    xml_files = [f for f in files if f.lower().endswith(".xml")]

    for f in java_files:
        p = Path(f)
        text = p.read_bytes().decode("utf-8")
        text = normalize_java_text(text)
        text = normalize_javadoc(text)
        text, removed = reorder_imports(text)
        if removed:
            print(f"[format] {p.name}: 移除未使用 import {removed}")
        # 用 bytes 写入避免 Python 文本模式把 \n 再翻译成 os.linesep 造成 \r\r\n
        p.write_bytes(text.encode("utf-8"))

    for f in xml_files:
        p = Path(f)
        text = p.read_bytes().decode("utf-8")
        p.write_bytes(format_xml(text).encode("utf-8"))

    if java_files and not args.no_jdt:
        rc = run_jdt(java_files)
        if rc != 0:
            print("[format] JDT 格式化出现失败，请检查上方错误", file=sys.stderr)
            return rc
        # JDT 完成后：超长注解行换行 + 统一去除多余空行（JDT 已保证 CRLF）
        for f in java_files:
            p = Path(f)
            text = p.read_bytes().decode("utf-8")
            text = wrap_long_annotations(text)
            p.write_bytes(normalize_java_text(text).encode("utf-8"))

    print(f"[format] DONE\tjava={len(java_files)} xml={len(xml_files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
