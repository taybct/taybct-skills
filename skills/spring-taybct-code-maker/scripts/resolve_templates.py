#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""解析并缓存后端 / 前端 MyBatisX ftl 模板目录。

后端：优先使用项目内 spring-taybct-common 的 Controller-Service-Mapper-MP3（须通过 12 条规则校验），
否则下载/复用 Gitee main（或指定 ref）的官方模板到 ~/.workbuddy/.cache/spring-taybct-code-maker/templates/。
前端：按前端底座选择 VUE3-TS-Template 或 vue-pure-admin-template（下载/复用官方模板，不修改项目内 spring-taybct-common）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import (
    BACKEND_TPL_NAME,
    FRONTEND_TPL_MAP,
    GITEE_REPO,
    GITEE_TPL_PREFIX,
    TEMPLATE_FILES,
    CACHE_ROOT,
    find_backend_maker_skill,
    http_get,
)

BACKEND_TPL_REL = Path("spring-taybct-common/src/main/resources/MyBatisX/templates") / BACKEND_TPL_NAME


def download_templates(tpl_name: str, ref: str = "main", force: bool = False) -> Path:
    dest = CACHE_ROOT / "templates" / ref / tpl_name
    names = TEMPLATE_FILES[tpl_name]
    # 缓存命中判断：所有 ftl 都存在
    if not force and all((dest / n).is_file() for n in names if n.endswith(".ftl")):
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    base_raw = f"https://gitee.com/{GITEE_REPO}/raw/{ref}/{GITEE_TPL_PREFIX}/{tpl_name}"
    for name in names:
        try:
            data = http_get(f"{base_raw}/{name}")
        except Exception:  # noqa: BLE001
            # 兜底：通过 API 列表查找（可能新增了模板文件）
            api = f"https://gitee.com/api/v5/repos/{GITEE_REPO}/contents/{GITEE_TPL_PREFIX}/{tpl_name}?ref={ref}"
            items = json.loads(http_get(api).decode("utf-8"))
            match = [it for it in items if it.get("name") == name]
            if not match:
                continue
            data = http_get(match[0]["download_url"])
        (dest / name).write_bytes(data)
    return dest


def find_local_backend_templates(module_dir: Path) -> Path | None:
    for parent in [module_dir, *module_dir.parents]:
        cand = parent / BACKEND_TPL_REL
        if cand.is_dir() and (cand / "domain.ftl").is_file():
            return cand
    return None


def template_problems(templates: Path, maker_skill) -> list[str]:
    try:
        from check_template import check as check_templates  # type: ignore
    except Exception:
        import sys
        sys.path.insert(0, str(maker_skill / "scripts"))
        from check_template import check as check_templates  # type: ignore
    return check_templates(templates)


def resolve_backend_templates(module_dir: Path, explicit: str = "", ref: str = "main",
                              maker_skill_arg: str = "") -> tuple[Path, str]:
    """返回 (模板目录, 来源说明)。"""
    maker_skill = find_backend_maker_skill(maker_skill_arg)
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"指定的模板目录不存在: {p}")
        return p, "用户指定目录"

    local = find_local_backend_templates(module_dir)
    if local is not None:
        problems = template_problems(local, maker_skill)
        if not problems:
            return local, "项目内 spring-taybct-common 模板（已通过 12 条规则校验）"
        print(f"[tpl] 项目内模板未通过 12 条规则校验（{len(problems)} 项），改用 Gitee {ref} 官方固化模板（不修改项目模板）")

    cached = download_templates(BACKEND_TPL_NAME, ref=ref)
    problems = template_problems(cached, maker_skill)
    if problems:
        raise RuntimeError(f"下载的官方模板未通过 12 条规则校验: {problems[:3]}")
    return cached, f"Gitee {ref} 官方模板缓存"


def resolve_frontend_templates(base_choice: str, ref: str = "main", explicit: str = "") -> tuple[Path, str]:
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"指定的前端模板目录不存在: {p}")
        return p, "用户指定目录"
    if base_choice not in FRONTEND_TPL_MAP:
        raise ValueError(f"未知前端底座: {base_choice}，可选: {', '.join(FRONTEND_TPL_MAP)}")
    tpl_name = FRONTEND_TPL_MAP[base_choice]
    return download_templates(tpl_name, ref=ref), f"Gitee {ref} {tpl_name}"


def main() -> int:
    ap = argparse.ArgumentParser(description="解析/下载 MyBatisX 模板目录")
    ap.add_argument("--kind", choices=["backend", "frontend"], required=True)
    ap.add_argument("--module", default="", help="后端目标模块目录（kind=backend 时推荐传）")
    ap.add_argument("--base", default="gx-web-monorepo-template", help="前端底座：gx-web-monorepo-template / vue-pure-admin")
    ap.add_argument("--templates", default="", help="显式模板目录")
    ap.add_argument("--ref", default="main")
    args = ap.parse_args()
    if args.kind == "backend":
        module = Path(args.module or ".").resolve()
        path, src = resolve_backend_templates(module, args.templates, args.ref)
    else:
        path, src = resolve_frontend_templates(args.base, args.ref, args.templates)
    print(json.dumps({"ok": True, "templates": str(path), "source": src}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
