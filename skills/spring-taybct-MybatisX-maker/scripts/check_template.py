#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验项目内 MyBatisX 模板是否已固化规则 1-12。

用法：python check_template.py --templates <Controller-Service-Mapper-MP3 目录>
退出码 0 表示通过；1 表示有缺失项（提示按 references/template-rules.md 修复模板）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

TEMPLATE_FILES = [
    "domain.ftl", "controller.ftl", "serviceInterface.ftl", "serviceImpl.ftl",
    "mapperInterface.ftl", "mapperXml.ftl", "addDTO.ftl", "updateDTO.ftl",
    "queryDTO.ftl", "queryBody.ftl", "poiDTO.ftl", "poiVO.ftl",
]

REQUIRED_MARKERS = {
    "domain.ftl": [
        ("规则 1-3/10 注解", "TableFieldDefaultPKHandler"),
        ("规则 3 uniqueKey 注解", "TableFieldDefaultUKHandler"),
        ("规则 2 is_deleted 默认值", 'TableFieldDefault("0")'),
        ("规则 10 @TableFieldJSON", "TableFieldJSON"),
        ("规则 7-9 继承判定", "entityBaseClass"),
        ("规则 7-9 callSuper", "EqualsAndHashCode(callSuper = true)"),
    ],
    "addDTO.ftl": [("规则 4 基础字段过滤", "excludeBaseColumns")],
    "updateDTO.ftl": [("规则 5 基础字段过滤", "excludeBaseColumns")],
    "poiDTO.ftl": [("规则 6 基础字段过滤", "excludeBaseColumns")],
    "queryDTO.ftl": [("规则 11 过滤 Object 字段", 'shortTypeName != "Object"')],
    "poiVO.ftl": [("规则 12 过滤 Object 字段", 'shortTypeName != "Object"')],
    "mapperXml.ftl": [
        ("规则 11 条件过滤 Object 字段", 'shortTypeName != "Object"'),
        ("批量更新排除基础字段", "excludeBaseColumns"),
    ],
}


def check(templates_dir: Path) -> list[str]:
    problems: list[str] = []
    if not templates_dir.is_dir():
        return [f"模板目录不存在: {templates_dir}"]
    for name in TEMPLATE_FILES:
        path = templates_dir / name
        if not path.is_file():
            problems.append(f"缺少模板文件: {name}")
    for name, markers in REQUIRED_MARKERS.items():
        path = templates_dir / name
        if not path.is_file():
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for desc, marker in markers:
            if marker not in content:
                problems.append(f"{name} 缺少规则固化标记 [{desc}]: {marker}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--templates", required=True)
    args = ap.parse_args()
    problems = check(Path(args.templates))
    if problems:
        print("[template] 模板校验未通过：")
        for p in problems:
            print(f"  - {p}")
        print("[template] 请先按 references/template-rules.md 将规则固化进 ftl，再重新生成。")
        return 1
    print("[template] 模板校验通过：12 个 ftl 存在，且已包含规则 1-12 固化标记")
    return 0


if __name__ == "__main__":
    sys.exit(main())
