#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Add the standard Apache-2.0 copyright header to source files that have none.

Rules:
  - Never overwrite an existing header: any file whose first 2000 chars contain
    "Copyright", "Licensed under" or "SPDX-License-Identifier" is skipped
    (third-party and non-Apache headers are preserved untouched).
  - Preserve UTF-8 BOM and each file's original line ending style (CRLF / LF).
  - Skip build / VCS / IDE directories.

Usage:
  python apply_headers.py --repo /path/to/repo \
      --holder "taybct (https://github.com/taybct)" \
      --years 2025-2026 [--dry-run] [--json-out report.json]

Exit code: 0 on success (including dry-run), 1 when a file failed to process.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IGNORED_DIRS = {
    "target", "build", "out", "bin", "dist",
    ".git", ".idea", ".gradle", ".vscode", "node_modules",
}
HEADER_PAT = re.compile(r"Copyright|Licensed under|SPDX-License-Identifier", re.IGNORECASE)
DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "references" / "file-header.txt"


def main():
    parser = argparse.ArgumentParser(description="Add Apache-2.0 header to source files without one")
    parser.add_argument("--repo", required=True, help="Repository root path")
    parser.add_argument("--holder", required=True, help="Copyright holder, e.g. 'taybct (https://github.com/taybct)'")
    parser.add_argument("--years", default="2026", help="Copyright years, e.g. 2025-2026")
    parser.add_argument("--template", help="Header template file (default: references/file-header.txt)")
    parser.add_argument("--exts", default=".java,.kt,.groovy,.scala", help="Comma separated extensions")
    parser.add_argument("--dry-run", action="store_true", help="Report what would change without writing")
    parser.add_argument("--json-out", help="Write JSON result to this path")
    args = parser.parse_args()

    root = Path(args.repo).resolve()
    if not root.is_dir():
        print(f"ERROR: repo not found: {root}")
        return 1
    template_path = Path(args.template) if args.template else DEFAULT_TEMPLATE
    if not template_path.is_file():
        print(f"ERROR: template not found: {template_path}")
        return 1
    template = template_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    header_text = template.replace("{holder}", args.holder).replace("{years}", args.years)
    header_text = header_text.rstrip("\n")
    exts = tuple(e.strip().lower() for e in args.exts.split(",") if e.strip())

    added, skipped, errors = [], [], []
    for dp, dn, fs in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in IGNORED_DIRS)
        for name in sorted(fs):
            if not name.lower().endswith(exts):
                continue
            path = Path(dp) / name
            r = path.relative_to(root).as_posix()
            try:
                data = path.read_bytes()
                bom = b""
                if data.startswith(b"\xef\xbb\xbf"):
                    bom, data = b"\xef\xbb\xbf", data[3:]
                if b"\x00" in data[:4096]:
                    errors.append({"file": r, "error": "binary file"})
                    continue
                text = data.decode("utf-8")
                if HEADER_PAT.search(text[:2000]):
                    skipped.append(r)
                    continue
                nl = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
                header = header_text.replace("\n", nl) + nl
                body = text.lstrip("\r\n")
                new_data = bom + (header + nl + body).encode("utf-8")
                if not args.dry_run:
                    path.write_bytes(new_data)
                added.append(r)
            except Exception as exc:  # noqa: BLE001
                errors.append({"file": r, "error": str(exc)})

    result = {"repo": str(root), "dry_run": args.dry_run, "added": added, "skipped": skipped, "errors": errors}
    print(f"{'[dry-run] ' if args.dry_run else ''}added={len(added)} skipped(existing header)={len(skipped)} errors={len(errors)}")
    for e in errors:
        print("  ERROR:", e["file"], "-", e["error"])
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON report -> {out}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
