#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成幂等的 sys_menu 菜单 / 权限 SQL（只生成 SQL，不自动写库；执行前须经用户确认）。

taybct 前端菜单与动态路由来自数据库 sys_menu，仅把 index.vue 放进 src/views 不会自动出现在左侧菜单。
本脚本生成幂等 INSERT（route_path 已存在则跳过），可选绑定指定角色 sys_role_menu。

示例：
  python menu_sql.py --name 图书管理 --route-path /business/book --component book/index \
    --route-name BookList --icon "ri:book-2-line" --role-id <角色id> --out menu.sql
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def esc(s: str) -> str:
    return str(s or "").replace("'", "''")


def build_menu_sql(name: str, route_path: str, component: str, route_name: str,
                   icon: str = "ri:menu-line", parent_id: int | None = None,
                   role_id: int | None = None, menu_type: str = "C", db_type: str = "pg") -> str:
    # props 中 menuType: 1 目录 / 0 菜单（与框架示例一致）
    props = '{"frameLoading":true,"hiddenTag":false,"fixedTag":false,"menuType":0,"transition":{}}'
    pid = "0" if parent_id is None else str(int(parent_id))
    route_path_sql = esc(route_path)

    if db_type == "pg":
        sql = f"""-- 菜单：{name}（幂等：按 route_path 去重）
WITH new_menu AS (
    SELECT COALESCE(MAX(id), 1000000) + 1 AS id FROM public.sys_menu
)
INSERT INTO public.sys_menu (
    id, name, parent_id, always_show, props, sort, route_name, route_path,
    component, redirect, is_cache, menu_type, hidden, status, icon, is_blank,
    create_user, create_time, update_user, update_time, is_deleted
)
SELECT
    (SELECT id FROM new_menu), '{esc(name)}', {pid}, 1, '{esc(props)}', 100, '{esc(route_name)}', '{route_path_sql}',
    '{esc(component)}', NULL, 1, '{menu_type}', 0, 1, '{esc(icon)}', 0,
    1, CURRENT_TIMESTAMP, 1, CURRENT_TIMESTAMP, 0
WHERE NOT EXISTS (
    SELECT 1 FROM public.sys_menu WHERE route_path = '{route_path_sql}' AND COALESCE(is_deleted, 0) = 0
);"""
        if role_id is not None:
            sql += f"""
INSERT INTO public.sys_role_menu (role_id, menu_id, checked)
SELECT {int(role_id)}, m.id, 1 FROM public.sys_menu m
WHERE m.route_path = '{route_path_sql}' AND COALESCE(m.is_deleted, 0) = 0
  AND NOT EXISTS (
      SELECT 1 FROM public.sys_role_menu rm WHERE rm.role_id = {int(role_id)} AND rm.menu_id = m.id
  );"""
        return sql + "\n"

    # MySQL 兼容：避免 INSERT...SELECT 直接引用同表报错，用派生表包装
    menu_derived = f"(SELECT id FROM `sys_menu` WHERE route_path = '{route_path_sql}' AND COALESCE(is_deleted, 0) = 0 LIMIT 1) sm"
    sql = f"""-- 菜单：{name}（幂等：按 route_path 去重）
INSERT INTO `sys_menu` (
    id, name, parent_id, always_show, props, sort, route_name, route_path,
    component, redirect, is_cache, menu_type, hidden, status, icon, is_blank,
    create_user, create_time, update_user, update_time, is_deleted
)
SELECT
    COALESCE((SELECT MAX(id) FROM (SELECT id FROM `sys_menu`) t), 1000000) + 1,
    '{esc(name)}', {pid}, 1, '{esc(props)}', 100, '{esc(route_name)}', '{route_path_sql}',
    '{esc(component)}', NULL, 1, '{menu_type}', 0, 1, '{esc(icon)}', 0,
    1, NOW(), 1, NOW(), 0
WHERE NOT EXISTS (
    SELECT 1 FROM (SELECT route_path FROM `sys_menu`) t2 WHERE t2.route_path = '{route_path_sql}' AND COALESCE(is_deleted, 0) = 0
);"""
    if role_id is not None:
        sql += f"""
INSERT INTO `sys_role_menu` (`role_id`, `menu_id`, `checked`)
SELECT {int(role_id)}, {menu_derived}.id, 1
WHERE EXISTS ({menu_derived})
  AND NOT EXISTS (
      SELECT 1 FROM `sys_role_menu` rm WHERE rm.role_id = {int(role_id)} AND rm.menu_id = {menu_derived}.id
  );"""
    return sql + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 sys_menu 幂等 SQL（不自动执行）")
    ap.add_argument("--name", required=True, help="菜单中文名，如 图书管理")
    ap.add_argument("--route-path", required=True, help="路由路径，如 /business/book")
    ap.add_argument("--component", required=True, help="相对 src/views 的组件路径（不带扩展名），如 book/index")
    ap.add_argument("--route-name", required=True, help="路由 name（建议与页面 defineOptions name 一致，如 BookList）")
    ap.add_argument("--icon", default="ri:menu-line")
    ap.add_argument("--parent-id", type=int, default=None)
    ap.add_argument("--role-id", type=int, default=None, help="绑定到指定角色 sys_role_menu.role_id")
    ap.add_argument("--menu-type", default="C", help="C 菜单 / F 按钮权限等，默认 C")
    ap.add_argument("--db-type", choices=["pg", "mysql"], default="pg")
    ap.add_argument("--out", default="", help="SQL 输出文件路径")
    args = ap.parse_args()
    import re
    if re.match(r"^[A-Za-z]:[\\/]", args.route_path):
        raise SystemExit(
            "[menu_sql] 路由路径被 Git Bash/MSYS 转成了本地盘符路径: " + args.route_path
            + "。请在命令前加 MSYS_NO_PATHCONV=1（Windows Git Bash）后重试。"
        )
    sql = build_menu_sql(args.name, args.route_path, args.component, args.route_name,
                         args.icon, args.parent_id, args.role_id, args.menu_type, args.db_type)
    if args.out:
        Path(args.out).write_text(sql, encoding="utf-8")
    print(sql)
    print(json.dumps({"ok": True, "out": args.out, "routePath": args.route_path, "component": args.component}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
