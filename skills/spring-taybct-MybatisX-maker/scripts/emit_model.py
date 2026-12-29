#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 model.json 转换为 FreeMarker 渲染器可用的 ModelData.java。

用法：python emit_model.py model.json --out <build>/src/ModelData.java
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def jstr(value) -> str:
    if value is None:
        return "null"
    s = str(value)
    s = (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{s}"'


FIELD_TEMPLATE = """    public static class Field {
        public String columnName;
        public String fieldName;
        public String jdbcType;
        public String shortTypeName;
        public String remark;
        public boolean nullable;
        public boolean pk;
        public int columnLength;

        public String getColumnName() { return columnName; }
        public String getFieldName() { return fieldName; }
        public String getJdbcType() { return jdbcType; }
        public String getShortTypeName() { return shortTypeName; }
        public String getRemark() { return remark; }
        public boolean isNullable() { return nullable; }
        public int getColumnLength() { return columnLength; }
    }

    public static class Table {
        public String tableName;
        public String className;
        public String remark;
        public int[] pkIndexes;
        public java.util.List<String> importList;
        public java.util.List<Field> fields;
    }
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    model = json.loads(Path(args.model).read_text(encoding="utf-8"))
    lines: list[str] = []
    lines.append("// 由 emit_model.py 自动生成，勿手工修改")
    lines.append("import java.util.ArrayList;")
    lines.append("import java.util.Arrays;")
    lines.append("import java.util.List;")
    lines.append("")
    lines.append("public class ModelData {")
    lines.append(f"    public static final String AUTHOR = {jstr(model.get('author', ''))};")
    lines.append(f"    public static final String BASE_PACKAGE = {jstr(model.get('basePackage', ''))};")
    lines.append(f"    public static final String BASE_SERVICE = {jstr(model.get('baseService', ''))};")
    lines.append("")
    lines.append(FIELD_TEMPLATE)
    lines.append("    public static List<Table> tables() {")
    lines.append("        List<Table> result = new ArrayList<>();")
    for t in model.get("tables", []):
        lines.append("        {")
        lines.append("            Table t = new Table();")
        lines.append(f"            t.tableName = {jstr(t['tableName'])};")
        lines.append(f"            t.className = {jstr(t['className'])};")
        lines.append(f"            t.remark = {jstr(t.get('remark', ''))};")
        pks = ",".join(str(i) for i in t.get("pkFieldIndexes", []))
        lines.append(f"            t.pkIndexes = new int[]{{{pks}}};")
        imports = ", ".join(jstr(i) for i in t.get("importList", []))
        lines.append(f"            t.importList = List.of({imports});")
        lines.append("            List<Field> fs = new ArrayList<>();")
        for f in t.get("fields", []):
            lines.append("            {")
            lines.append("                Field f = new Field();")
            lines.append(f"                f.columnName = {jstr(f['columnName'])};")
            lines.append(f"                f.fieldName = {jstr(f['fieldName'])};")
            lines.append(f"                f.jdbcType = {jstr(f['jdbcType'])};")
            lines.append(f"                f.shortTypeName = {jstr(f['shortTypeName'])};")
            lines.append(f"                f.remark = {jstr(f.get('remark', ''))};")
            lines.append(f"                f.nullable = {'true' if f.get('nullable') else 'false'};")
            lines.append(f"                f.pk = {'true' if f.get('pk') else 'false'};")
            lines.append(f"                f.columnLength = {int(f.get('columnLength') or 0)};")
            lines.append("                fs.add(f);")
            lines.append("            }")
        lines.append("            t.fields = fs;")
        lines.append("            result.add(t);")
        lines.append("        }")
    lines.append("        return result;")
    lines.append("    }")
    lines.append("}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[emit] {out} ({len(model.get('tables', []))} 张表)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
