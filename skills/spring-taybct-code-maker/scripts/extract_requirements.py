#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多格式业务需求提取器：把 Word / Excel / PDF / 图片 / 文本 / 目录统一提取为 Markdown + 待视觉识读图片清单。

设计原则（零强制第三方 pip 依赖）：
- Word(.docx)：优先 pandoc（-t gfm + --extract-media），失败回退 zipfile+ElementTree 标准库解析段落、表格与嵌入图。
- Word(.doc) / Excel(.xls)：Windows 下优先 Office/WPS COM（-EncodedCommand 支持中文路径）静默转为 docx/xlsx，或 soffice 转换。
- Excel(.xlsx/.csv/.tsv)：标准库解析所有 Sheet，完整数据导出 UTF-8 CSV，正文生成前 N 行 Markdown 预览。
- PDF：优先内置 workbuddy-pdf CLI（-f md --image-dir）；扫描件/无文字层/页均文字过少时自动 -f png 渲染页面图交给 AI 视觉。
- 图片(.png/.jpg/.jpeg/.webp/.bmp/.gif)：直接复制进 images/ 并列入 allImagesForVision，由 AI 用 ViewImage 视觉识读。

用法：
    python extract_requirements.py --out-dir <工作目录> 需求.docx 原型.png 字段表.xlsx 需求说明.pdf
    python extract_requirements.py --input-dir <需求资料目录> --out-dir <工作目录> --pdf-mode auto
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".json", ".yaml", ".yml"}
WORD_EXTS = {".docx", ".doc"}
EXCEL_EXTS = {".xlsx", ".xls", ".csv", ".tsv"}
PDF_EXTS = {".pdf"}
SUPPORTED_EXTS = IMAGE_EXTS | TEXT_EXTS | WORD_EXTS | EXCEL_EXTS | PDF_EXTS
SMALL_IMAGE_BYTES = 6 * 1024

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def norm_win(p: str | Path) -> str:
    return str(Path(p).resolve())


def clean_path_arg(raw: str) -> Path:
    s = (raw or "").strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'", "“"):
        s = s[1:-1].strip()
    if s.startswith("file://"):
        u = urllib.parse.urlparse(s)
        path = urllib.parse.unquote(u.path)
        if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        elif u.netloc and u.netloc not in ("localhost", ""):
            path = f"//{u.netloc}{path}"
        return Path(path)
    return Path(s)


def find_pandoc() -> str | None:
    p = shutil.which("pandoc")
    if p:
        return p
    cand = Path(r"C:\Program Files\Pandoc\pandoc.exe")
    return str(cand) if cand.is_file() else None


def find_pdf_cli() -> str | None:
    env_cli = os.environ.get("WORKBUDDY_PDF")
    if env_cli and Path(env_cli).is_file():
        return env_cli
    # 优先通过官方 skill 的 run.sh --locate 获取（自动处理 Windows/macOS/Linux 与 PATH）
    home = Path.home()
    patterns = [
        r"C:\Program Files\WorkBuddy\versions\*\resources\app.asar.unpacked\resources\plugins\workbuddy-builtin\skills\workbuddy-pdf\scripts\run.sh",
        str(home / ".workbuddy" / "skills" / "workbuddy-pdf" / "scripts" / "run.sh"),
        str(home / ".workbuddy" / "plugins" / "cache" / "**" / "workbuddy-pdf" / "scripts" / "run.sh"),
    ]
    sh_path = shutil.which("sh")
    if sh_path:
        import glob
        run_shs = []
        for pat in patterns:
            run_shs.extend(glob.glob(pat, recursive="**" in pat))
        for rs in sorted(set(run_shs), reverse=True):
            try:
                r = subprocess.run([sh_path, rs, "--locate"], capture_output=True, text=True, timeout=20)
                loc = (r.stdout or "").strip().splitlines()
                if r.returncode == 0 and loc:
                    cand = loc[-1].strip()
                    if Path(cand).is_file():
                        return cand
            except Exception:
                pass
    w = shutil.which("workbuddy-pdf")
    return w or None


def read_text_auto(path: Path) -> str:
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def run_ps_encoded(script: str, timeout: int = 90) -> tuple[int, str]:
    script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n" + script
    b64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    exe = shutil.which("powershell") or str(win_dir / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    p = subprocess.run(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", b64],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    return p.returncode, ((p.stdout or "") + "\n" + (p.stderr or "")).strip()


def com_convert(src: Path, dst: Path, kind: str) -> tuple[bool, str]:
    """用 Office/WPS COM 把 .doc->.docx 或 .xls->.xlsx 静默转换（只读打开，不影响已开窗口）。"""
    src_ps = src.resolve().as_posix().replace("'", "''")
    dst_ps = dst.resolve().as_posix().replace("'", "''")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if kind == "word":
        prog_ids = ["Word.Application", "KWPS.Application"]
        script = f"""
$ErrorActionPreference = 'Stop'
$app = $null; $doc = $null
try {{
  $prog = $null
  foreach ($p in {', '.join(repr(x) for x in prog_ids)}) {{
    try {{ $app = New-Object -ComObject $p; $prog = $p; break }} catch {{ }}
  }}
  if (-not $app) {{ throw 'No Word/WPS COM available' }}
  $app.Visible = $false
  try {{ $app.DisplayAlerts = 0 }} catch {{}}
  try {{ $app.AutomationSecurity = 3 }} catch {{}}
  $doc = $app.Documents.Open('{src_ps}', $false, $true, $false)
  try {{ $doc.SaveAs2('{dst_ps}', 16) }} catch {{ $doc.SaveAs('{dst_ps}', 16) }}
  try {{ $doc.Close($false) }} catch {{}}
  try {{ $app.Quit() }} catch {{}}
  Write-Output ('CONVERTED_BY=' + $prog)
}} finally {{
  if ($doc -ne $null) {{ [void][Runtime.InteropServices.Marshal]::ReleaseComObject($doc) }}
  if ($app -ne $null) {{ [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) }}
  [GC]::Collect()
}}
"""
    else:
        prog_ids = ["Excel.Application", "KET.Application"]
        script = f"""
$ErrorActionPreference = 'Stop'
$app = $null; $wb = $null
try {{
  $prog = $null
  foreach ($p in {', '.join(repr(x) for x in prog_ids)}) {{
    try {{ $app = New-Object -ComObject $p; $prog = $p; break }} catch {{ }}
  }}
  if (-not $app) {{ throw 'No Excel/ET COM available' }}
  $app.Visible = $false
  $app.DisplayAlerts = $false
  $wb = $app.Workbooks.Open('{src_ps}', 0, $true)
  $wb.SaveAs('{dst_ps}', 51)
  try {{ $wb.Close($false) }} catch {{}}
  try {{ $app.Quit() }} catch {{}}
  Write-Output ('CONVERTED_BY=' + $prog)
}} finally {{
  if ($wb -ne $null) {{ [void][Runtime.InteropServices.Marshal]::ReleaseComObject($wb) }}
  if ($app -ne $null) {{ [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) }}
  [GC]::Collect()
}}
"""
    try:
        code, out = run_ps_encoded(script, timeout=100)
    except Exception as e:  # noqa: BLE001
        return False, f"COM 调用异常: {e}"
    # 文件已落盘即视为成功（个别机器在 Quit 阶段抛非关键 COM 异常不影响产物）
    if dst.is_file() and dst.stat().st_size > 0:
        by = next((ln for ln in out.splitlines() if ln.startswith("CONVERTED_BY=")), "")
        return True, by or "COM"
    return False, f"COM 转换失败(exit={code}): {out[-400:]}"


def soffice_convert(src: Path, out_dir: Path, to_ext: str) -> tuple[Path | None, str]:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None, "未找到 LibreOffice/soffice"
    try:
        p = subprocess.run(
            [soffice, "--headless", "--convert-to", to_ext, "--outdir", str(out_dir), str(src)],
            capture_output=True, text=True, timeout=90,
        )
        cand = out_dir / (src.stem + "." + to_ext)
        if cand.is_file():
            return cand, f"LibreOffice 转换为 .{to_ext}"
        return None, f"soffice exit={p.returncode}: {(p.stderr or p.stdout or '')[-300:]}"
    except Exception as e:  # noqa: BLE001
        return None, f"soffice 调用异常: {e}"


def md_escape_cell(s: object) -> str:
    t = "" if s is None else str(s)
    t = re.sub(r"[\r\n]+", "<br>", t.strip())
    return t.replace("|", "\\|")


def rows_to_md_table(rows: list[list[str]], max_cols: int = 40) -> str:
    if not rows:
        return "_（空表）_"
    width = min(max(len(r) for r in rows), max_cols)
    norm = [(r + [""] * width)[:width] for r in rows]
    lines = ["| " + " | ".join(md_escape_cell(c) for c in norm[0]) + " |",
             "|" + "---|" * width]
    for r in norm[1:]:
        lines.append("| " + " | ".join(md_escape_cell(c) for c in r) + " |")
    return "\n".join(lines)


def copy_image(src: Path, dst_dir: Path, prefix: str = "") -> str | None:
    try:
        if not src.is_file():
            return None
        dst_dir.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", src.name)
        dst = dst_dir / f"{prefix}{safe_name}"
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        return str(dst.resolve())
    except Exception:
        return None


# ---------------- Word ----------------

def extract_docx_stdlib(path: Path, out_md: Path, img_dir: Path) -> tuple[list[str], list[str]]:
    """无 pandoc 时的标准库兜底：提取段落标题、表格和嵌入图。"""
    images: list[str] = []
    notes: list[str] = []
    with zipfile.ZipFile(path) as z:
        xml = ET.fromstring(z.read("word/document.xml"))
        body = xml.find(f"{W_NS}body")
        lines: list[str] = []
        if body is not None:
            for el in list(body):
                tag = el.tag
                if tag == f"{W_NS}p":
                    texts = [t.text or "" for t in el.iter(f"{W_NS}t")]
                    txt = "".join(texts).strip()
                    if txt:
                        style_el = el.find(f"./{W_NS}pPr/{W_NS}pStyle")
                        val = style_el.get(f"{W_NS}val", "") if style_el is not None else ""
                        m = re.search(r"(\d+)$", val or "")
                        if val.lower().startswith("heading") and m and 1 <= int(m.group(1)) <= 6:
                            lines.append("#" * int(m.group(1)) + " " + txt)
                        else:
                            lines.append(txt)
                        lines.append("")
                elif tag == f"{W_NS}tbl":
                    rows = []
                    for tr in el.findall(f"./{W_NS}tr"):
                        row = []
                        for tc in tr.findall(f"./{W_NS}tc"):
                            row.append("".join(t.text or "" for t in tc.iter(f"{W_NS}t")).strip())
                        if row:
                            rows.append(row)
                    if rows:
                        lines.append(rows_to_md_table(rows))
                        lines.append("")
        out_md.write_text("\n".join(lines), encoding="utf-8")
        for name in z.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                p = Path(name)
                if p.suffix.lower() in IMAGE_EXTS:
                    target = img_dir / f"docx_media_{p.name}"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(name))
                    cp = str(target.resolve())
                    images.append(cp)
    notes.append("docx 使用标准库 XML 兜底解析（未走 pandoc，复杂排版可能有差异）")
    return images, notes


def handle_docx(path: Path, base_dir: Path, img_dir: Path, texts_dir: Path) -> dict:
    out_md = texts_dir / f"{path.stem}.docx.md"
    media_dir = base_dir / f"{path.stem}_media"
    images: list[str] = []
    notes: list[str] = []
    pandoc = find_pandoc()
    ok = False
    if pandoc:
        try:
            p = subprocess.run(
                [pandoc, str(path), "-f", "docx", "-t", "gfm", "--wrap=none",
                 f"--extract-media={media_dir.as_posix()}", "-o", str(out_md)],
                capture_output=True, text=True, timeout=90,
            )
            if p.returncode == 0 and out_md.is_file():
                ok = True
                content = out_md.read_text(encoding="utf-8", errors="replace")
                # 收集 pandoc markdown 引用的图片绝对路径（兼容 ![]() 与 <img src="...">）
                refs = [m.group(1) for m in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)", content)]
                refs += [m.group(1) for m in re.finditer(r'<img[^>]+src=["\']([^"\']+)["\']', content)]
                for ref in refs:
                    ref = urllib.parse.unquote(ref.strip("\"'"))
                    rp = Path(ref)
                    if not rp.is_absolute():
                        rp = Path.cwd() / rp
                    if not rp.is_file() and not Path(ref).is_absolute():
                        # pandoc 可能把含盘符的绝对路径写成了相对样式，尝试在 media_dir 下按文件名匹配
                        cands = list(media_dir.rglob(Path(ref).name)) if media_dir.is_dir() else []
                        rp = cands[0] if cands else rp
                    if rp.is_file():
                        s = str(rp.resolve())
                        if s not in images:
                            images.append(s)
                # 补充 media_dir 下所有未被引用的嵌入图（不按大小丢弃，避免误漏简洁原型线框图）
                if media_dir.is_dir():
                    for f in sorted(media_dir.rglob("*")):
                        if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                            s = str(f.resolve())
                            if s not in images:
                                images.append(s)
            else:
                notes.append(f"pandoc 转换失败(exit={p.returncode}): {(p.stderr or '')[-300:]}，改用标准库兜底")
        except Exception as e:  # noqa: BLE001
            notes.append(f"pandoc 异常: {e}，改用标准库兜底")
    if not ok:
        s_imgs, s_notes = extract_docx_stdlib(path, out_md, img_dir)
        images.extend(s_imgs)
        notes.extend(s_notes)
    # 统一把外部 media 图片复制/汇总到 images 目录便于管理（已在 img_dir 的不重复复制）
    final_imgs = []
    seen = set()
    for s in images:
        fp = Path(s)
        dst = fp if fp.parent == img_dir else (copy_image(fp, img_dir, "docx_") or s)
        if dst not in seen:
            seen.add(dst)
            final_imgs.append(dst)
    text_len = len(re.sub(r"\s+", "", out_md.read_text(encoding="utf-8", errors="replace")))
    return {"markdown": str(out_md.resolve()), "textChars": text_len, "images": final_imgs, "notes": notes}


def handle_doc(path: Path, work: Path, conv_dir: Path, img_dir: Path, texts_dir: Path, warnings: list[str]) -> dict | None:
    ok, msg = com_convert(path, conv_dir / f"{path.stem}.docx", "word")
    conv_path = conv_dir / f"{path.stem}.docx"
    if not ok:
        conv_path2, msg2 = soffice_convert(path, conv_dir, "docx")
        if conv_path2:
            ok, msg, conv_path = True, msg2, conv_path2
        else:
            msg = msg + " | " + msg2
    if not ok or not conv_path.is_file():
        warnings.append(f"旧版 .doc 文件 {path.name} 转换失败（{msg}）。请在 Word/WPS 中另存为 .docx 后重新提供，或直接粘贴文字。")
        return None
    res = handle_docx(conv_path, work, img_dir, texts_dir)
    res["notes"].insert(0, f"原文件为 .doc，已自动转换（{msg}）")
    res["markdown"] = str(Path(res["markdown"]).resolve())
    return res


# ---------------- Excel ----------------

def col_letter_to_idx(letters: str) -> int:
    n = 0
    for ch in letters:
        if "A" <= ch <= "Z":
            n = n * 26 + (ord(ch) - ord("A") + 1)
    return max(0, n - 1)


def parse_xlsx_sheets(path: Path) -> list[tuple[str, list[list[str]]]]:
    """纯标准库解析 .xlsx 所有 sheet（支持共享字符串、内联字符串、数值、布尔、公式缓存值）。"""
    sheets: list[tuple[str, list[list[str]]]] = []
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in sst.findall(f"{S_NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{S_NS}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in z.namelist():
            rroot = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in list(rroot):
                rid = rel.get("Id") or ""
                target = rel.get("Target") or ""
                target = target.lstrip("/")
                if not target.startswith("xl/"):
                    target = "xl/" + target.lstrip("/")
                target = str(Path(target).as_posix())
                rels[rid] = target
        sheet_nodes = list(wb.iter(f"{S_NS}sheet"))
        ws_targets = []
        for idx, sn in enumerate(sheet_nodes, 1):
            name = sn.get("name") or f"Sheet{idx}"
            rid = sn.get(f"{R_NS}id") or ""
            t = rels.get(rid) or f"xl/worksheets/sheet{idx}.xml"
            ws_targets.append((name, t))
        if not ws_targets:
            ws_targets = [(Path(n).stem, n) for n in sorted(z.namelist()) if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
        for name, target in ws_targets:
            if target not in z.namelist():
                continue
            root = ET.fromstring(z.read(target))
            rows_out: list[list[str]] = []
            for row in root.iter(f"{S_NS}row"):
                r_idx = int(float(row.get("r", len(rows_out) + 1))) - 1
                while len(rows_out) <= r_idx:
                    rows_out.append([])
                cur_row = rows_out[r_idx]
                for c in row.findall(f"{S_NS}c"):
                    ref = c.get("r") or ""
                    m = re.match(r"([A-Z]+)", ref)
                    c_idx = col_letter_to_idx(m.group(1)) if m else len(cur_row)
                    while len(cur_row) <= c_idx:
                        cur_row.append("")
                    ctype = c.get("t") or "n"
                    val = ""
                    if ctype == "inlineStr":
                        is_el = c.find(f"{S_NS}is")
                        if is_el is not None:
                            val = "".join(t.text or "" for t in is_el.iter(f"{S_NS}t"))
                    else:
                        v = c.find(f"{S_NS}v")
                        if v is not None and v.text is not None:
                            if ctype == "s":
                                si = int(float(v.text))
                                val = shared[si] if 0 <= si < len(shared) else ""
                            elif ctype == "b":
                                val = "TRUE" if v.text == "1" else "FALSE"
                            else:
                                val = v.text
                    cur_row[c_idx] = val
            # 去掉尾部全空行
            while rows_out and all((c == "" or c is None) for c in rows_out[-1]):
                rows_out.pop()
            sheets.append((name, rows_out))
    return sheets


def write_sheet_outputs(stem: str, sheets: list[tuple[str, list[list[str]]]], tables_dir: Path,
                        preview_rows: int) -> tuple[list[str], str, list[str]]:
    tables_dir.mkdir(parents=True, exist_ok=True)
    csvs: list[str] = []
    notes: list[str] = []
    md_parts: list[str] = [f"# 表格数据提取：{stem}\n"]
    for s_idx, (sname, rows) in enumerate(sheets, 1):
        safe_sname = re.sub(r"[\\/:*?\"<>|\s]+", "_", sname)[:50]
        csv_path = tables_dir / f"{stem}__{s_idx:02d}_{safe_sname}.csv"
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerows(rows)
        csvs.append(str(csv_path.resolve()))
        nrows = len(rows)
        ncols = max((len(r) for r in rows), default=0)
        md_parts.append(f"\n## Sheet: {sname}（{nrows} 行 × {ncols} 列）\n")
        # 寻找表头行（前 5 行内非空单元格最多的一行）
        header_idx = 0
        if rows:
            header_idx = max(range(min(5, len(rows))), key=lambda i: sum(1 for c in rows[i] if str(c).strip()))
        hdr_text = " ".join(rows[header_idx]) if rows else ""
        if re.search(r"字段|列名|column|field", hdr_text, re.I) and re.search(r"类型|type|说明|注释|长度|必填", hdr_text, re.I):
            notes.append(f"Sheet「{sname}」疑似字段定义/数据字典表，请重点核对字段英文名、中文名、类型、长度、必填与枚举值")
        if rows:
            show = rows[:preview_rows]
            if header_idx > 0:
                md_parts.append("前几行（含表头前的标题/说明行）：\n")
                md_parts.append(rows_to_md_table(rows[:header_idx]) + "\n")
                show_body = rows[header_idx:preview_rows]
            else:
                show_body = show
            md_parts.append(rows_to_md_table(show_body) + "\n")
        if nrows > preview_rows:
            md_parts.append(f"> 仅预览前 {preview_rows} 行，其余 {nrows - preview_rows} 行已完整导出到 CSV：{csv_path.resolve()}\n")
        md_parts.append(f"CSV 完整路径：{csv_path.resolve()}\n")
    return csvs, "\n".join(md_parts), notes


def handle_xlsx(path: Path, tables_dir: Path, texts_dir: Path, preview_rows: int) -> dict:
    sheets = parse_xlsx_sheets(path)
    csvs, md, notes = write_sheet_outputs(path.stem, sheets, tables_dir, preview_rows)
    md_path = texts_dir / f"{path.stem}.excel.md"
    md_path.write_text(md, encoding="utf-8")
    return {"markdown": str(md_path.resolve()), "csvFiles": csvs,
            "sheetSummary": [{"name": n, "rows": len(r)} for n, r in sheets],
            "images": [], "notes": notes}


def handle_csv(path: Path, tables_dir: Path, texts_dir: Path, preview_rows: int) -> dict:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    if path.suffix.lower() == ".csv":
        try:
            sample = text[:2048]
            delim = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except Exception:
            pass
    rows = [list(r) for r in csv.reader(text.splitlines(), delimiter=delim)]
    csvs, md, notes = write_sheet_outputs(path.stem, [(path.stem, rows)], tables_dir, preview_rows)
    md_path = texts_dir / f"{path.stem}.csv.md"
    md_path.write_text(md, encoding="utf-8")
    return {"markdown": str(md_path.resolve()), "csvFiles": csvs,
            "sheetSummary": [{"name": path.stem, "rows": len(rows)}], "images": [], "notes": notes}


def handle_excel(path: Path, work: Path, conv_dir: Path, tables_dir: Path, texts_dir: Path,
                 preview_rows: int, warnings: list[str]) -> dict | None:
    ext = path.suffix.lower()
    if ext == ".xlsx":
        return handle_xlsx(path, tables_dir, texts_dir, preview_rows)
    if ext in (".csv", ".tsv"):
        return handle_csv(path, tables_dir, texts_dir, preview_rows)
    if ext == ".xls":
        dst = conv_dir / f"{path.stem}.xlsx"
        ok, msg = com_convert(path, dst, "excel")
        conv_path = dst
        if not ok:
            p2, msg2 = soffice_convert(path, conv_dir, "xlsx")
            if p2:
                ok, msg, conv_path = True, msg2, p2
            else:
                msg += " | " + msg2
        if not ok or not conv_path.is_file():
            warnings.append(f"旧版 .xls 文件 {path.name} 转换失败（{msg}）。请另存为 .xlsx 后重新提供。")
            return None
        res = handle_xlsx(conv_path, tables_dir, texts_dir, preview_rows)
        res["notes"].insert(0, f"原文件为 .xls，已自动转换（{msg}）")
        return res
    return None


# ---------------- PDF ----------------

WINRT_PDF_PS = r"""
$ErrorActionPreference = 'Stop'
[void][System.Reflection.Assembly]::LoadWithPartialName('System.Runtime.WindowsRuntime')
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType=WindowsRuntime]
function Await-Op($asyncOp, [Type]$t) {
    $m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 })[0]
    $task = $m.MakeGenericMethod($t).Invoke($null, @($asyncOp))
    try { $task.Wait() } catch { throw $task.Exception.GetBaseException().Message }
    return $task.Result
}
function Await-Action($asyncAction) {
    $m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 })[0]
    $task = $m.Invoke($null, @($asyncAction))
    try { $task.Wait() } catch { throw $task.Exception.GetBaseException().Message }
}
$pdfPath = '__PDF_PATH__'
$outDir = '__OUT_DIR__'
$maxWidth = __WIDTH__
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$bytes = [System.IO.File]::ReadAllBytes($pdfPath)
$mem = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$writer = New-Object Windows.Storage.Streams.DataWriter($mem.GetOutputStreamAt(0))
$writer.WriteBytes($bytes)
Await-Op ($writer.StoreAsync()) ([UInt32]) | Out-Null
$mem.Seek(0)
$doc = Await-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromStreamAsync($mem)) ([Windows.Data.Pdf.PdfDocument])
for ($i = 0; $i -lt $doc.PageCount; $i++) {
    $page = $doc.GetPage([uint32]$i)
    $opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
    $opts.DestinationWidth = [uint32]$maxWidth
    $outStream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    Await-Action ($page.RenderToStreamAsync($outStream, $opts))
    $reader = New-Object Windows.Storage.Streams.DataReader($outStream.GetInputStreamAt(0))
    Await-Op ($reader.LoadAsync([uint32]$outStream.Size)) ([UInt32]) | Out-Null
    $imgBytes = New-Object byte[] ($outStream.Size)
    $reader.ReadBytes($imgBytes)
    $outFile = Join-Path $outDir ("page_{0:D3}.png" -f ($i + 1))
    [System.IO.File]::WriteAllBytes($outFile, $imgBytes)
    $page.Dispose()
}
$mem.Dispose()
"""


def winrt_render_pdf_pages(pdf_path: Path, pages_dir: Path, width: int = 1400) -> list[str]:
    """Windows 10/11 原生 WinRT 渲染 PDF 页为 PNG（无需 Office/OCR/第三方库，支持中文路径）。"""
    if os.name != "nt":
        return []
    pages_dir.mkdir(parents=True, exist_ok=True)
    p_esc = str(pdf_path.resolve()).replace("'", "''")
    o_esc = str(pages_dir.resolve()).replace("'", "''")
    script = WINRT_PDF_PS.replace("__PDF_PATH__", p_esc).replace("__OUT_DIR__", o_esc).replace("__WIDTH__", str(int(width)))
    code, out = run_ps_encoded(script, timeout=180)
    imgs = sorted(str(p.resolve()) for p in pages_dir.glob("page_*.png"))
    if code != 0 or not imgs:
        raise RuntimeError(f"WinRT PDF 渲染失败(exit={code}): {out[-300:]}")
    return imgs


def handle_pdf(path: Path, work: Path, img_dir: Path, texts_dir: Path, pdf_mode: str,
               pdf_cli: str | None, warnings: list[str]) -> dict:
    out_md = texts_dir / f"{path.stem}.pdf.md"
    pdf_img_dir = img_dir / f"{path.stem}_embedded"
    notes: list[str] = []
    images: list[str] = []
    page_images: list[str] = []
    md_ok = False
    need_page_render = (pdf_mode == "pages")

    if not pdf_cli:
        warnings.append(f"未找到 workbuddy-pdf CLI，无法直接解析 PDF {path.name}；请转换为 Word/图片或先确保 workbuddy-pdf 已就绪。")
        return {"markdown": "", "images": [], "pageImages": [], "notes": ["PDF CLI 不可用"]}

    def run_cli(args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run([pdf_cli] + args, capture_output=True, text=True, timeout=180)

    if pdf_mode != "pages":
        try:
            p = run_cli([str(path), str(out_md), "-f", "md", "--image-dir", str(pdf_img_dir), "-q"])
            if p.returncode == 0 and out_md.is_file():
                md_ok = True
                # workbuddy-pdf 输出编码可能为 UTF-16/系统默认编码，统一转存为 UTF-8 方便 AI Read
                tmp_text = read_text_auto(out_md)
                out_md.write_text(tmp_text, encoding="utf-8")
                txt = tmp_text
                nchars = len(re.sub(r"\s+", "", txt))
                if pdf_img_dir.is_dir():
                    for f in sorted(pdf_img_dir.rglob("*")):
                        if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                            cp = copy_image(f, img_dir, f"{path.stem}_emb_")
                            if cp and cp not in images:
                                images.append(cp)
                need_pages = (pdf_mode == "auto" and nchars < 200)
                notes.append(f"workbuddy-pdf -f md 提取成功，非空白字符约 {nchars} 个，提取嵌入图 {len(images)} 张")
                if need_pages:
                    need_page_render = True
                    notes.append("正文字符过少（疑似扫描件或图片型 PDF），自动追加渲染页面 PNG 供视觉识读")
            else:
                notes.append(f"workbuddy-pdf -f md 提取失败(exit={p.returncode})（常见于扫描件无 OCR 引擎）：{(p.stderr or '')[-250:]}")
        except Exception as e:  # noqa: BLE001
            notes.append(f"workbuddy-pdf 调用异常: {e}")

    if pdf_mode == "auto" and not md_ok:
        need_page_render = True
    if need_page_render:
        pages_dir = img_dir / f"{path.stem}_pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        try:
            p2 = run_cli([str(path), str(pages_dir), "-f", "png", "--dpi", "120", "-q"])
            if p2.returncode == 0:
                for f in sorted(pages_dir.rglob("*")):
                    if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg"):
                        page_images.append(str(f.resolve()))
                notes.append(f"已渲染 PDF 整页图片 {len(page_images)} 张（AI 必须逐页 ViewImage 查看）")
            else:
                raise RuntimeError(f"exit={p2.returncode}: {(p2.stderr or '')[-200:]}")
        except Exception as e:  # noqa: BLE001
            notes.append(f"workbuddy-pdf 渲染页面图不可用，尝试系统原生 WinRT 渲染：{e}")
            try:
                for f in pages_dir.glob("page_*.png"):
                    f.unlink(missing_ok=True)
                page_images = winrt_render_pdf_pages(path, pages_dir)
                if page_images:
                    notes.append(f"已通过 Windows WinRT 渲染 PDF 整页图片 {len(page_images)} 张（AI 必须逐页 ViewImage 查看）")
                else:
                    warnings.append(f"PDF {path.name} 未能渲染出页面图片")
            except Exception as e2:  # noqa: BLE001
                warnings.append(f"PDF {path.name} 渲染页面图失败（CLI 与 WinRT 均失败）: {e2}")

    return {
        "markdown": str(out_md.resolve()) if md_ok else "",
        "images": images,
        "pageImages": page_images,
        "notes": notes,
    }


# ---------------- 主入口 ----------------

def collect_inputs(inputs: list[str], input_dirs: list[str], recursive: bool, warnings: list[str]) -> list[Path]:
    files: list[Path] = []
    seen = set()

    def add_file(p: Path):
        rp = p.resolve()
        if rp.name.startswith("~$"):
            return
        key = str(rp).lower() if os.name == "nt" else str(rp)
        if key not in seen and rp.is_file():
            seen.add(key)
            files.append(rp)

    for raw in inputs:
        p = clean_path_arg(raw)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(it):
                if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS:
                    add_file(f)
        elif p.is_file():
            add_file(p)
        else:
            warnings.append(f"输入路径不存在或不可读，已忽略: {raw}")
    for d in input_dirs:
        p = clean_path_arg(d)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(it):
                if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS:
                    add_file(f)
        else:
            warnings.append(f"--input-dir 目录不存在: {d}")
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description="多格式业务需求文档提取（Word/Excel/PDF/图片/文本 → Markdown + 图片清单）")
    ap.add_argument("inputs", nargs="*", help="一个或多个文件/目录路径（支持带引号路径与 file:// URL）")
    ap.add_argument("--input-dir", action="append", default=[], help="需求资料目录（可重复指定）")
    ap.add_argument("--recursive", action="store_true", help="目录递归扫描子文件夹")
    ap.add_argument("--out-dir", default="", help="提取输出目录（默认 ~/.workbuddy/.cache/spring-taybct-code-maker/req/<时间戳>）")
    ap.add_argument("--pdf-mode", choices=["auto", "text", "pages"], default="auto",
                    help="auto=文字充足走 Markdown 否则渲染页面图；text=只提文本；pages=强制每页渲染 PNG 供视觉查看")
    ap.add_argument("--max-excel-preview-rows", type=int, default=60, help="Excel 每个 Sheet 在 Markdown 中预览的最大行数（完整数据始终写 CSV）")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve() if args.out_dir else (
        Path.home() / ".workbuddy" / ".cache" / "spring-taybct-code-maker" / "req" / time.strftime("%Y%m%d-%H%M%S")
    )
    texts_dir = out_dir / "texts"
    tables_dir = out_dir / "tables"
    img_dir = out_dir / "images"
    conv_dir = out_dir / "converted"
    for d in (out_dir, texts_dir, tables_dir, img_dir):
        d.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    files = collect_inputs(args.inputs, args.input_dir, args.recursive, warnings)
    pdf_cli = find_pdf_cli() if any(f.suffix.lower() == ".pdf" for f in files) else None

    results = []
    all_md: list[str] = []
    all_csv: list[str] = []
    all_vision_imgs: list[str] = []
    seen_img_hash: set[str] = set()

    def add_vision_image(p_str: str):
        p = Path(p_str)
        if not p.is_file():
            return
        try:
            h = hashlib.sha1(p.read_bytes()).hexdigest()
            if h in seen_img_hash:
                return
            seen_img_hash.add(h)
        except OSError:
            pass
        all_vision_imgs.append(str(p.resolve()))

    for idx, f in enumerate(files, 1):
        ext = f.suffix.lower()
        item = {
            "input": str(f),
            "type": ext.lstrip("."),
            "status": "ok",
            "markdown": "",
            "csvFiles": [],
            "images": [],
            "pageImages": [],
            "notes": [],
        }
        work_sub = out_dir / f"doc_{idx:02d}"
        try:
            res = None
            if ext in TEXT_EXTS:
                raw = f.read_bytes()
                text = None
                for enc in ("utf-8-sig", "utf-8", "gb18030"):
                    try:
                        text = raw.decode(enc)
                        break
                    except UnicodeDecodeError:
                        continue
                if text is None:
                    text = raw.decode("utf-8", errors="replace")
                md_path = texts_dir / f"{f.stem}{'.md' if ext in ('.md', '.markdown') else ext + '.md'}"
                md_path.write_text(text, encoding="utf-8")
                res = {"markdown": str(md_path.resolve()), "images": [], "notes": []}
            elif ext == ".docx":
                res = handle_docx(f, work_sub, img_dir, texts_dir)
            elif ext == ".doc":
                res = handle_doc(f, work_sub, conv_dir, img_dir, texts_dir, warnings)
            elif ext in EXCEL_EXTS:
                res = handle_excel(f, work_sub, conv_dir, tables_dir, texts_dir, args.max_excel_preview_rows, warnings)
            elif ext == ".pdf":
                res = handle_pdf(f, work_sub, img_dir, texts_dir, args.pdf_mode, pdf_cli, warnings)
            elif ext in IMAGE_EXTS:
                cp = copy_image(f, img_dir, f"upl_{idx:02d}_")
                res = {"markdown": "", "images": [cp] if cp else [], "notes": ["用户上传图片，直接列入视觉识读清单（未按大小过滤）"]}
            else:
                item["status"] = "unsupported"
                warnings.append(f"暂不支持的文件格式: {f.name}（支持 Word/Excel/PDF/图片/txt/md）")
        except Exception as e:  # noqa: BLE001
            item["status"] = "error"
            item["notes"].append(f"解析异常: {type(e).__name__}: {e}")
            warnings.append(f"解析 {f.name} 时发生异常: {e}")

        if res:
            item.update(res)
            if item.get("markdown"):
                all_md.append(item["markdown"])
            for c in item.get("csvFiles") or []:
                if c not in all_csv:
                    all_csv.append(c)
            for im in item.get("images") or []:
                add_vision_image(im)
            for im in item.get("pageImages") or []:
                add_vision_image(im)
            if not item.get("markdown") and not item.get("images") and not item.get("pageImages") and item["status"] == "ok":
                item["status"] = "empty"
                warnings.append(f"{f.name} 未提取到文本或可用图片，建议补充文字描述或截图。")
        else:
            item["status"] = "failed"
        results.append(item)

    manifest = {
        "outDir": str(out_dir.resolve()),
        "pdfCli": pdf_cli or "",
        "fileCount": len(results),
        "files": results,
        "allMarkdownFiles": all_md,
        "allCsvFiles": all_csv,
        "allImagesForVision": all_vision_imgs,
        "warnings": warnings,
        "nextStepsForAI": [
            "1. 用 Read 工具逐个读取 allMarkdownFiles（大 Excel 的完整数据在 allCsvFiles 中，按需读取核对行数）",
            "2. 用 ViewImage（或当前可用视觉工具）逐张查看 allImagesForVision（原型图/流程图/表结构截图/嵌入图/PDF 页面图），严禁只看文件名猜测内容",
            "3. 融合用户文字描述与提取结果，梳理成 spec.json（tables/fields）与 requirement-summary.md（含 R01、R02... 业务规则编号清单）",
            "4. 仅对文档间矛盾、归属模块不明或核心业务规则缺失等关键歧义提 1-3 个问题进行确认",
        ],
    }
    mpath = out_dir / "manifest.json"
    mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "ok": len(all_md) + len(all_vision_imgs) > 0,
        "manifest": str(mpath.resolve()),
        "files": [r["input"] for r in results],
        "markdownCount": len(all_md),
        "csvCount": len(all_csv),
        "visionImageCount": len(all_vision_imgs),
        "warningCount": len(warnings),
        "warnings": warnings,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
