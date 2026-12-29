#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成菜单（sys_menu / sys_role_menu）+ 接口权限（sys_permission / sys_role_permission）幂等 SQL。

taybct 框架原生模型（依据 spring-taybct 源码核实）：
- sys_menu：控制左侧菜单与前端动态路由（菜单可见 ≠ 接口有权限）。
- sys_permission：接口与按钮权限表（无 is_deleted 列）：
    id 主键, group_id 权限分组(可空), name 权限名(varchar 64), menu_id 关联菜单id(可空),
    url_perm 接口权限(varchar 128, 格式 `METHOD:/path`，如 `POST:/v1/book/page` 或 cloud 网关 `POST:/module-business/v1/book/page`),
    btn_perm 按钮权限标识(varchar 64, 如 `book:add`)。
- sys_role_permission：角色与权限关联（联合主键 role_id + permission_id），决定哪些角色能访问对应 url_perm。
- sys_permission_group：权限分组（name 有唯一索引）。

重要运行时机制（SingleAuthorizationManager / 网关 AuthorizationManager）：
1. 用 Spring AntPathMatcher 匹配 `请求方法:外部请求路径`（cloud 网关看到的是 StripPrefix 之前的路径，即 modulePath + /v1/...）。
2. `secure.allow-when-no-match` 默认 true：没匹配到任何规则的路径对所有登录用户放行；一旦某 URL 配了规则，
   就只有 sys_role_permission 授权的角色（以及默认租户 ROOT）能访问！所以只插 sys_permission 不给角色授权，会导致非 ROOT 用户 403。
3. 前端按钮权限来自当前角色关联权限的 btnPerm（router/utils.ts: rolePermissions.map(rp => rp.btnPerm)），
   因此按钮权限 btn_perm 也必须配在 sys_permission 并给角色授权，而不是靠 sys_menu menu_type='F'。
4. 权限规则缓存在 Redis Hash（CacheConstants.Perm.URL），直接改库后必须触发
   `POST /system/v1/rolePerm/iniConfig`（或后台界面保存角色权限）刷新缓存才生效。

示例（默认只生成 SQL 不执行；写库需用户确认后加 --apply）：
  python menu_sql.py --name 图书管理 --route-path /business/book --component book/index \
    --route-name BookList --icon "ri:book-2-line" --scaffold single --controller <BookController.java> \
    --role-ids "ADMIN" --project-root <工程根> --out <临时目录>/menu.sql
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

# (HTTP 方法, 相对接口路径, 中文名, btn_perm 动作名) —— 与官方 controller.ftl 生成的接口一一对应
STANDARD_CRUD = [
    ("POST", "", "新增", "add"),
    ("POST", "/page", "分页查询", "page"),
    ("POST", "/list", "列表查询", "list"),
    ("POST", "/total", "查询总数", "total"),
    ("GET", "/{id}", "详情查询", "detail"),
    ("PUT", "", "编辑", "edit"),
    ("DELETE", "/{id}", "删除", "del"),
    ("DELETE", "/batch", "批量删除", "delBatch"),
    ("POST", "/batch", "批量新增", "addBatch"),
    ("PUT", "/batch", "批量编辑", "editBatch"),
    ("PUT", "/condition", "条件修改", "editCondition"),
    ("GET", "/template", "下载导入模板", "template"),
    ("POST", "/imp", "导入Excel", "imp"),
    ("POST", "/exp", "导出Excel", "exp"),
    ("GET", "/exportSelectedField", "查询导出可选字段", "exportField"),
    ("POST", "/exportSelectedField", "按选择字段导出", "exportSelectedField"),
]

ACTION_LABELS = {(m, s): (lbl, act) for m, s, lbl, act in STANDARD_CRUD}

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def esc(s: str) -> str:
    return str(s or "").replace("\x00", "").replace("'", "''")


def to_camel(name: str) -> str:
    parts = re.split(r"[^0-9a-zA-Z\u4e00-\u9fa5]+", str(name or ""))
    parts = [p for p in parts if p]
    if not parts:
        return "item"
    out = parts[0][:1].lower() + parts[0][1:]
    for p in parts[1:]:
        out += p[:1].upper() + p[1:]
    return re.sub(r"[^0-9a-zA-Z]", "", out) or "item"


def normalize_prefix(prefix: str) -> str:
    p = (prefix or "").strip().rstrip("/")
    if p in ("", "/"):
        return ""
    if not p.startswith("/"):
        p = "/" + p
    return re.sub(r"/+", "/", p)


def join_path(*parts: str) -> str:
    segs = [str(p or "").strip().strip("/") for p in parts if str(p or "").strip().strip("/")]
    return "/" + "/".join(segs) if segs else "/"


def check_msys_path(val: str, label: str):
    if re.match(r"^[A-Za-z]:[\\/]", val or ""):
        raise SystemExit(
            f"[menu_sql] {label} 被 Git Bash/MSYS 转成了本地盘符路径: {val}。"
            "请在命令前加 MSYS_NO_PATHCONV=1（Windows Git Bash）后重试。"
        )


def tref(name: str, db_type: str, schema: str = "") -> str:
    if db_type == "pg":
        return f'"{schema or "public"}".{name}'
    if db_type == "mysql":
        return f"`{schema}`.`{name}`" if schema else f"`{name}`"
    return name  # sqlite


def strip_java_comments(text: str) -> str:
    """用等长空格替换注释内容（保留换行），保证剥离后的字符串与原文字符串下标 1:1 对齐。"""
    return re.sub(
        r"/\*.*?\*/|//[^\n]*",
        lambda m: re.sub(r"[^\n]", " ", m.group(0)),
        text,
        flags=re.S,
    )


def _extract_mapping_path_and_method(ann: str, args: str) -> tuple[str, str]:
    m_method = re.search(r"RequestMethod\.(GET|POST|PUT|DELETE|PATCH)", args)
    if ann == "RequestMapping":
        http_method = m_method.group(1) if m_method else "POST"
    else:
        http_method = ann.replace("Mapping", "").upper()
    mp = re.search(r'(?:value|path)\s*=\s*"([^"]*)"', args)
    if not mp:
        mp = re.search(r'"([^"]*)"', args)
    sub = mp.group(1) if mp else ""
    return http_method, sub


def extract_endpoints_from_controller(controller_path: Path) -> tuple[str, list[tuple[str, str, str, str]]]:
    """解析生成的 Controller .java，返回 (类上 @RequestMapping basePath, [(method, subPath, label, action)])。

    自动覆盖模板自带 CRUD 与 AI 在阶段 4 新增的自定义业务接口。
    """
    raw = controller_path.read_text(encoding="utf-8", errors="replace")
    code = strip_java_comments(raw)
    cls_idx = code.find(" class ")
    head = code[:cls_idx] if cls_idx > 0 else code
    base_path = "/"
    m_cls = re.search(r"@RequestMapping\s*(\([^)]*\))?", head)
    if m_cls:
        _mm = re.search(r'"([^"]*)"', m_cls.group(1) or "")
        if _mm:
            base_path = _mm.group(1)

    endpoints: list[tuple[str, str, str, str]] = []
    seen_sub: set[str] = set()
    ann_pat = re.compile(r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|PatchMapping|RequestMapping)\s*(\([^)]*\))?")
    for m in ann_pat.finditer(code):
        if cls_idx > 0 and m.start() < cls_idx:
            continue  # 跳过类级 @RequestMapping
        # 确认注解后确实是方法定义（过滤字段/常量上的注解）
        after = code[m.end(): m.end() + 400]
        sig_m = re.search(r"\)\s*(?:throws\s+[\w.,\s]+)?\s*\{", after)
        if not sig_m:
            continue
        http_method, sub = _extract_mapping_path_and_method(m.group(1), m.group(2) or "")
        sub_norm = sub.strip()
        key = f"{http_method} {sub_norm}"
        if key in seen_sub:
            continue
        seen_sub.add(key)

        # 找该接口前紧邻（上一个方法结束 } 或语句结束 ; 之后）的 @Operation(summary=...) 或 Javadoc 中文描述
        boundary = max(raw.rfind("}", 0, m.start()), raw.rfind(";", 0, m.start()))
        pre_raw = raw[max(0, boundary + 1, m.start() - 1500): m.start()]
        summaries = re.findall(r'@Operation\s*\([^)]*summary\s*=\s*"([^"]+)"', pre_raw)
        label = summaries[-1].strip() if summaries else ""
        if not label:
            jdocs = re.findall(r"/\*\*(.*?)\*/", pre_raw, flags=re.S)
            if jdocs:
                for line in jdocs[-1].splitlines():
                    ln = line.strip().lstrip("*").strip()
                    if ln and not ln.startswith("@") and re.search(r"[\u4e00-\u9fa5]", ln):
                        label = ln[:24]
                        break

        # 计算相对 base 的子路径用于匹配动作名
        base_clean = base_path.strip().rstrip("/")
        full_clean = join_path(base_path, sub)
        rel = full_clean[len(base_clean):] if base_clean and full_clean.startswith(base_clean) else full_clean
        known = ACTION_LABELS.get((http_method, rel))
        if known:
            lbl, act = known
            label = label or lbl
            if label.endswith("列表(分页)"):
                label = "分页查询"
            action = act
        else:
            label = label or f"{http_method} {sub_norm or '/'}"
            seg = [s for s in rel.strip("/").split("/") if s and not s.startswith("{")]
            act_base = to_camel("-".join(seg)) if seg else http_method.lower()
            action = act_base
        endpoints.append((http_method, sub_norm, label, action))

    # btn_perm 动作名去重（例如自定义同名子路径不同方法）
    used_act: set[str] = set()
    out: list[tuple[str, str, str, str]] = []
    for http_method, sub, label, action in endpoints:
        a = action
        if a in used_act:
            a = f"{action}{http_method.lower()}"
        used_act.add(a)
        out.append((http_method, sub, label, a))
    return base_path, out


def build_crud_endpoints(api_base: str) -> list[tuple[str, str, str, str]]:
    """返回 (method, 完整controller相对路径, label, action)（含 base 路径）。"""
    return [(m, join_path(api_base, sub), lbl, act) for m, sub, lbl, act in STANDARD_CRUD]


def build_endpoints_from_controller(controller_path: Path) -> list[tuple[str, str, str, str]]:
    base_path, raw_eps = extract_endpoints_from_controller(controller_path)
    return [(m, join_path(base_path, sub), lbl, act) for m, sub, lbl, act in raw_eps]


def build_sql_bundle(
    name: str, route_path: str, component: str, route_name: str,
    icon: str = "ri:menu-line", parent_id: int | None = None,
    roles: list[str] | None = None, menu_type: str = "C", db_type: str = "pg",
    schema: str = "", with_perms: bool = True, perms_only: bool = False,
    endpoints: list[tuple[str, str, str, str]] | None = None,
    url_prefix: str = "", btn_prefix: str = "book", perm_group: str = "",
    extra_perms: list[dict] | None = None,
) -> tuple[str, dict]:
    roles = roles or []
    t_menu = tref("sys_menu", db_type, schema)
    t_role_menu = tref("sys_role_menu", db_type, schema)
    t_role = tref("sys_role", db_type, schema)
    t_perm = tref("sys_permission", db_type, schema)
    t_rp = tref("sys_role_permission", db_type, schema)
    t_pg = tref("sys_permission_group", db_type, schema)
    now_sql = "CURRENT_TIMESTAMP"
    rp_esc = esc(route_path)
    pid = "0" if parent_id is None else str(int(parent_id))
    props = '{"frameLoading":true,"hiddenTag":false,"fixedTag":false,"menuType":0,"transition":{}}'

    role_subs: list[str] = []
    for r in roles:
        rs = str(r).strip()
        if not rs:
            continue
        if re.fullmatch(r"\d+", rs):
            role_subs.append(f"(SELECT id FROM {t_role} WHERE id = {int(rs)} LIMIT 1)")
        else:
            role_subs.append(
                f"(SELECT id FROM {t_role} WHERE code = '{esc(rs)}' AND COALESCE(is_deleted, 0) = 0 ORDER BY id LIMIT 1)"
            )
    # 去重保持顺序
    role_subs = list(dict.fromkeys(role_subs))

    menu_match_cond = f"route_path = '{rp_esc}' AND COALESCE(is_deleted, 0) = 0"
    menu_id_sub = f"(SELECT id FROM {t_menu} WHERE {menu_match_cond} ORDER BY id LIMIT 1)"

    sql_parts: list[str] = []
    if not perms_only:
        sql_parts.append(f"-- ========== 菜单：{name}（幂等：按 route_path 去重） ==========")
        cols = (
            "id, name, parent_id, always_show, props, sort, route_name, route_path,\n"
            "    component, redirect, is_cache, menu_type, hidden, status, icon, is_blank,\n"
            "    create_user, create_time, update_user, update_time, is_deleted"
        )
        vals_mid = (
            f"'{esc(name)}', {pid}, 1, '{esc(props)}', 100, '{esc(route_name)}', '{rp_esc}',\n"
            f"    '{esc(component)}', NULL, 1, '{esc(menu_type)}', 0, 1, '{esc(icon)}', 0,\n"
            f"    1, {now_sql}, 1, {now_sql}, 0"
        )
        if db_type == "pg":
            sql_parts.append(
                f"WITH new_menu AS (\n    SELECT COALESCE(MAX(id), 1000000) + 1 AS id FROM {t_menu}\n)\n"
                f"INSERT INTO {t_menu} (\n    {cols}\n)\nSELECT\n    (SELECT id FROM new_menu), {vals_mid}\n"
                f"WHERE NOT EXISTS (\n    SELECT 1 FROM {t_menu} WHERE {menu_match_cond}\n);"
            )
        elif db_type == "sqlite":
            sql_parts.append(
                f"INSERT INTO {t_menu} (\n    {cols}\n)\n"
                f"SELECT (SELECT COALESCE(MAX(id), 1000000) + 1 FROM {t_menu}), {vals_mid}\n"
                f"WHERE NOT EXISTS (SELECT 1 FROM {t_menu} WHERE {menu_match_cond});"
            )
        else:
            derived = f"(SELECT id FROM `sys_menu` WHERE {menu_match_cond} LIMIT 1) sm"
            sql_parts.append(
                f"INSERT INTO {t_menu} (\n    {cols}\n)\n"
                f"SELECT COALESCE((SELECT MAX(id) FROM (SELECT id FROM {t_menu}) t), 1000000) + 1, {vals_mid}\n"
                f"WHERE NOT EXISTS (SELECT 1 FROM (SELECT route_path, is_deleted FROM {t_menu}) t2 WHERE route_path = '{rp_esc}' AND COALESCE(is_deleted, 0) = 0);"
            )

        for rsub in role_subs:
            if db_type == "mysql":
                sql_parts.append(
                    f"-- 菜单授权角色\nINSERT INTO {t_role_menu} (`role_id`, `menu_id`, `checked`)\n"
                    f"SELECT rm.role_id, m.id, 1 FROM (SELECT {rsub} AS role_id) rm CROSS JOIN {t_menu} m\n"
                    f"LEFT JOIN (SELECT role_id, menu_id FROM {t_role_menu}) ex ON ex.role_id = rm.role_id AND ex.menu_id = m.id\n"
                    f"WHERE rm.role_id IS NOT NULL AND m.route_path = '{rp_esc}' AND COALESCE(m.is_deleted, 0) = 0 AND ex.role_id IS NULL;"
                )
            else:
                sql_parts.append(
                    f"-- 菜单授权角色\nINSERT INTO {t_role_menu} (role_id, menu_id, checked)\n"
                    f"SELECT {rsub}, m.id, 1 FROM {t_menu} m\n"
                    f"WHERE {rsub} IS NOT NULL AND m.route_path = '{rp_esc}' AND COALESCE(m.is_deleted, 0) = 0\n"
                    f"  AND NOT EXISTS (\n      SELECT 1 FROM {t_role_menu} rm WHERE rm.role_id = {rsub} AND rm.menu_id = m.id\n  );"
                )

    perm_summary: list[dict] = []
    perm_url_perms: list[str] = []
    if with_perms:
        sql_parts.append(f"\n-- ========== 接口与按钮权限：{name}（写入 sys_permission，关联 menu_id） ==========")
        if perm_group:
            pg_esc = esc(perm_group)
            if db_type == "mysql":
                sql_parts.append(
                    f"INSERT INTO {t_pg} (`id`, `name`, `create_user`, `create_time`, `update_user`, `update_time`)\n"
                    f"SELECT COALESCE((SELECT MAX(id) FROM (SELECT id FROM {t_pg}) mx), 1000000) + 1, '{pg_esc}', 1, {now_sql}, 1, {now_sql}\n"
                    f"WHERE NOT EXISTS (SELECT 1 FROM (SELECT name FROM {t_pg}) chk WHERE chk.name = '{pg_esc}');"
                )
            else:
                sql_parts.append(
                    f"INSERT INTO {t_pg} (id, name, create_user, create_time, update_user, update_time)\n"
                    f"SELECT (SELECT COALESCE(MAX(id), 1000000) + 1 FROM {t_pg}), '{pg_esc}', 1, {now_sql}, 1, {now_sql}\n"
                    f"WHERE NOT EXISTS (SELECT 1 FROM {t_pg} WHERE name = '{pg_esc}');"
                )
        group_expr = (
            f"(SELECT id FROM {t_pg} WHERE name = '{esc(perm_group)}' ORDER BY id LIMIT 1)"
            if perm_group else "NULL"
        )

        # 统一规范化 (perm_name, url_perm, btn_perm)
        norm_items: list[tuple[str, str, str]] = []
        prefix_clean = normalize_prefix(url_prefix)
        for m, rel_path, label, action in (endpoints or []):
            rel_norm = join_path(rel_path)
            # 防重复拼接：Controller 类级 @RequestMapping 已带模块前缀（如 single 按 taybct.serve 注入 /module-erp/v1/xxx）时，
            # 即使调用方传了相同的 --url-prefix /module-erp，也不会拼成 /module-erp/module-erp/...
            if prefix_clean and (rel_norm == prefix_clean or rel_norm.startswith(prefix_clean + "/")):
                full_path = rel_norm
            else:
                full_path = join_path(prefix_clean, rel_path)
            url_perm = f"{m.upper()}:{full_path}"
            p_name = f"{name}-{label}" if not label.startswith(name) else label
            p_name = p_name[:64]
            btn_perm = f"{btn_prefix}:{action}" if btn_prefix else str(action)
            btn_perm = btn_perm[:64]
            norm_items.append((p_name, url_perm, btn_perm))
        for ep in extra_perms or []:
            up = str(ep.get("urlPerm") or ep.get("url_perm") or "").strip()
            if not up:
                continue
            if ":" not in up:
                up = f"POST:{up}"
            p_name = str(ep.get("name") or f"{name}-{up.split(':', 1)[1]}")[:64]
            btn_perm = str(ep.get("btnPerm") or ep.get("btn_perm") or f"{btn_prefix}:{to_camel(up.split(':', 1)[1].strip('/').split('/')[-1])}")[:64]
            norm_items.append((p_name, up, btn_perm))

        # 按 (url_perm, btn_perm) 去重
        seen_k: set[tuple[str, str]] = set()
        uniq_items: list[tuple[str, str, str]] = []
        for pn, up, bp in norm_items:
            if ";" in up or ";" in bp or "\n" in up:
                raise ValueError(f"权限串包含非法分号或换行: {up}")
            if len(up) > 128:
                raise ValueError(f"url_perm 超过 128 字符限制（{len(up)} 字符），请缩短 --url-prefix 或接口路径: {up}")
            k = (up, bp)
            if k in seen_k:
                continue
            seen_k.add(k)
            uniq_items.append((pn, up, bp))

        for pn, up, bp in uniq_items:
            up_e, bp_e, pn_e = esc(up), esc(bp), esc(pn)
            # 兼容已存在的同 url_perm + btn_perm 记录但 menu_id 为空的情况：只补 menu_id 关联，不覆盖人工配置
            sql_parts.append(
                f"-- {pn} | {up}\nUPDATE {t_perm} SET menu_id = {menu_id_sub}, update_user = 1, update_time = {now_sql}\n"
                f"WHERE url_perm = '{up_e}' AND COALESCE(btn_perm, '') = '{bp_e}' AND menu_id IS NULL;"
            )
            cols = "id, group_id, name, menu_id, url_perm, btn_perm, create_user, create_time, update_user, update_time"
            vals = f"{{ID_EXPR}}, {group_expr}, '{pn_e}', {menu_id_sub}, '{up_e}', '{bp_e}', 1, {now_sql}, 1, {now_sql}"
            if db_type == "pg":
                id_expr = f"(SELECT COALESCE(MAX(id), 1000000) + 1 FROM {t_perm})"
                sql_parts.append(
                    f"INSERT INTO {t_perm} ({cols})\nSELECT {vals.replace('{ID_EXPR}', id_expr)}\n"
                    f"WHERE NOT EXISTS (\n    SELECT 1 FROM {t_perm} WHERE url_perm = '{up_e}' AND COALESCE(btn_perm, '') = '{bp_e}'\n);"
                )
            elif db_type == "sqlite":
                id_expr = f"(SELECT COALESCE(MAX(id), 1000000) + 1 FROM {t_perm})"
                sql_parts.append(
                    f"INSERT INTO {t_perm} ({cols})\nSELECT {vals.replace('{ID_EXPR}', id_expr)}\n"
                    f"WHERE NOT EXISTS (SELECT 1 FROM {t_perm} WHERE url_perm = '{up_e}' AND COALESCE(btn_perm, '') = '{bp_e}');"
                )
            else:
                id_expr = f"COALESCE((SELECT MAX(id) FROM (SELECT id FROM {t_perm}) mx), 1000000) + 1"
                sql_parts.append(
                    f"INSERT INTO {t_perm} (`id`, `group_id`, `name`, `menu_id`, `url_perm`, `btn_perm`, `create_user`, `create_time`, `update_user`, `update_time`)\n"
                    f"SELECT {vals.replace('{ID_EXPR}', id_expr)}\n"
                    f"WHERE NOT EXISTS (SELECT 1 FROM (SELECT url_perm, btn_perm FROM {t_perm}) chk WHERE chk.url_perm = '{up_e}' AND COALESCE(chk.btn_perm, '') = '{bp_e}');"
                )
            perm_summary.append({"name": pn, "urlPerm": up, "btnPerm": bp})
            perm_url_perms.append(up)

        # 角色-接口权限授权（sys_role_permission），确保角色能访问接口且拿到 btn_perm 按钮权限
        if perm_url_perms:
            in_list = ", ".join(f"'{esc(u)}'" for u in dict.fromkeys(perm_url_perms))
            for rsub in role_subs:
                if db_type == "mysql":
                    sql_parts.append(
                        "-- 角色接口权限授权（写入 sys_role_permission）\n"
                        f"INSERT INTO {t_rp} (`role_id`, `permission_id`)\n"
                        f"SELECT rm.role_id, p.id FROM (SELECT {rsub} AS role_id) rm CROSS JOIN {t_perm} p\n"
                        f"LEFT JOIN (SELECT role_id, permission_id FROM {t_rp}) ex ON ex.role_id = rm.role_id AND ex.permission_id = p.id\n"
                        f"WHERE rm.role_id IS NOT NULL AND p.url_perm IN ({in_list}) AND ex.role_id IS NULL;"
                    )
                else:
                    sql_parts.append(
                        f"-- 角色接口权限授权（写入 sys_role_permission）\n"
                        f"INSERT INTO {t_rp} (role_id, permission_id)\n"
                        f"SELECT {rsub}, p.id FROM {t_perm} p\n"
                        f"WHERE {rsub} IS NOT NULL AND p.url_perm IN ({in_list})\n"
                        f"  AND NOT EXISTS (\n      SELECT 1 FROM {t_rp} rp WHERE rp.role_id = {rsub} AND rp.permission_id = p.id\n  );"
                    )

    meta = {
        "menuCountExpected": 0 if perms_only else 1,
        "permissions": perm_summary,
        "permissionCount": len(perm_summary),
        "roleCount": len(role_subs),
        "urlPrefix": normalize_prefix(url_prefix),
        "btnPrefix": btn_prefix,
        "permGroup": perm_group,
    }
    return "\n\n".join(sql_parts) + "\n", meta


def resolve_roles(args) -> list[str]:
    out: list[str] = []
    for raw in [args.role_id, args.role_ids]:
        for part in str(raw or "").split(","):
            p = part.strip()
            if p and p not in out:
                out.append(p)
    return out


def load_extra_perms(raw: str) -> list[dict]:
    if not raw:
        return []
    p = Path(raw)
    txt = p.read_text(encoding="utf-8") if p.exists() and p.is_file() else raw
    data = json.loads(txt)
    if isinstance(data, dict):
        data = data.get("permissions") or data.get("perms") or []
    return list(data)


def detect_scaffold(project_root: str, module: str) -> str:
    pr = Path(project_root) if project_root else None
    if pr and pr.is_dir():
        if list(pr.glob("*modules/*module-business")) or (pr / "spring-taybct-modules").is_dir():
            return "cloud"
        if (pr / "run").is_dir():
            return "single"
    m = Path(module) if module else None
    if m and m.name.startswith("module-"):
        return "cloud"
    return "single"


def refresh_permission_cache(gateway_url: str, token: str, timeout: int = 15) -> dict:
    base = gateway_url.rstrip("/")
    url = f"{base}/system/v1/rolePerm/iniConfig"
    tk = token.strip()
    if not tk.lower().startswith("bearer "):
        tk = "bearer " + tk
    req = urllib.request.Request(url, method="POST", data=b"", headers={"Authorization": tk})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")[:300]
            return {"attempted": True, "ok": 200 <= resp.status < 300, "status": resp.status, "url": url, "response": body}
    except Exception as e:  # noqa: BLE001
        return {"attempted": True, "ok": False, "url": url, "error": str(e)}


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 sys_menu + sys_permission 接口权限幂等 SQL（默认只生成 SQL，--apply 才写库）")
    ap.add_argument("--name", required=True, help="菜单中文名，如 图书管理")
    ap.add_argument("--route-path", required=True, help="前端路由路径，如 /business/book")
    ap.add_argument("--component", required=True, help="相对 src/views 的组件路径（不带扩展名），如 book/index")
    ap.add_argument("--route-name", required=True, help="路由 name（建议与页面 defineOptions name 一致，如 BookList）")
    ap.add_argument("--icon", default="ri:menu-line")
    ap.add_argument("--parent-id", type=int, default=None)
    ap.add_argument("--role-id", default=None, help="角色ID或角色编码（可逗号分隔多个，如 1 或 ADMIN）")
    ap.add_argument("--role-ids", default="", help="同 --role-id，可逗号分隔多个角色ID或编码")
    ap.add_argument("--menu-type", default="C", help="菜单类型（M目录 C菜单 L外部连接），默认 C")

    ap.add_argument("--no-perms", action="store_true", help="只生成 sys_menu/sys_role_menu，不生成 sys_permission/sys_role_permission")
    ap.add_argument("--perms-only", action="store_true", help="不插入菜单本身，只给 route_path 对应菜单补充 sys_permission 接口权限（适合追加自定义接口权限）")
    ap.add_argument("--scaffold", default="auto", help="single / cloud / auto（默认 auto，根据 --project-root 判断）")
    ap.add_argument("--url-prefix", "--module-path", dest="url_prefix", default=None,
                    help="url_perm 的外部网关/服务路径前缀（single 默认空；cloud 默认 /module-business，须与前端 modulePath 一致）")
    ap.add_argument("--api-base", default="", help="Controller 基础路径（默认从 --controller 读取，未给时按 --camel 拼 /v1/<camel>）")
    ap.add_argument("--camel", default="", help="业务小驼峰名（如 book），用于默认 /v1/<camel> 与 btn_perm 前缀")
    ap.add_argument("--btn-prefix", default="", help="btn_perm 前缀（默认取 camel，生成 book:add、book:page 等）")
    ap.add_argument("--controller", default="", help="生成的 *Controller.java 路径：自动提取全部接口（含自定义业务接口）写入 sys_permission")
    ap.add_argument("--perm-group", default="", help="可选：权限分组名称（幂等写入 sys_permission_group 并设置 group_id）")
    ap.add_argument("--extra-perms", default="", help="追加自定义权限 JSON 字符串或文件路径：[{name,urlPerm,btnPerm}]")
    ap.add_argument("--no-default-crud", action="store_true", help="未传 --controller 时不自动带 16 个默认 CRUD 接口权限（仅配 --extra-perms 时有用）")

    ap.add_argument("--project-root", default="", help="后端项目根目录（用于自动识别 scaffold、默认输出项目 sql/business 及 --apply 读数据库配置）")
    ap.add_argument("--module", default="", help="后端模块目录（--apply 读多模块数据库配置用）")
    ap.add_argument("--config-root", default="", help="--apply 读取数据库配置/sm4.key 的后端工程根目录（默认取 --project-root）")
    ap.add_argument("--sql-name", default="", help="项目内 SQL 文件名前缀，默认 <camel>_menu.sql")
    ap.add_argument("--no-project-sql", action="store_true", help="即使传了 --project-root 也不写 <project_root>/sql/business/<name>_menu.sql")
    ap.add_argument("--ds", default="", help="--apply 指定数据源名（默认后端 dynamic primary）")
    ap.add_argument("--sm4-key", default="", help="--apply ENC(...) 解密用的 sm4.key 路径")
    ap.add_argument("--sqlite-path", default="", help="--apply 覆盖 SQLite 文件路径")
    ap.add_argument("--no-backend-config", action="store_true", help="--apply 时不读后端 yml 配置，仅使用命令行连接覆盖参数")
    ap.add_argument("--host", default="")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--database", default="")
    ap.add_argument("--schema", default="")
    ap.add_argument("--user", default="")
    ap.add_argument("--password", default=None)
    ap.add_argument("--db-type", choices=["pg", "mysql", "sqlite"], default=None, help="默认根据 --apply 数据源或参数自动判断（无连接信息时默认 pg）")

    ap.add_argument("--apply", action="store_true", help="实际把生成的 SQL 执行到数据库（必须已征得用户确认！默认只生成 SQL 文件与预览）")
    ap.add_argument("--gateway-url", default="", help="权限缓存刷新用网关或单体后端地址（如 http://127.0.0.1:9102），配合 --refresh-token")
    ap.add_argument("--refresh-token", default="", help="具备权限的有效 Bearer JWT（不含 'bearer ' 前缀也可），用于调用 /system/v1/rolePerm/iniConfig 刷新 Redis 权限缓存")
    ap.add_argument("--out", default="", help="额外输出 SQL 文件路径（如临时目录预览文件）")
    args = ap.parse_args()

    check_msys_path(args.route_path, "--route-path")
    check_msys_path(args.url_prefix or "", "--url-prefix")

    scaffold = args.scaffold if args.scaffold in ("single", "cloud") else detect_scaffold(args.project_root, args.module)
    url_prefix = args.url_prefix if args.url_prefix is not None else ("" if scaffold == "single" else "/module-business")
    url_prefix = normalize_prefix(url_prefix)
    check_msys_path(url_prefix, "--url-prefix")

    camel = args.camel or to_camel(args.component.split("/")[0] or re.sub(r"List$", "", args.route_name or "book"))
    btn_prefix = (args.btn_prefix or camel).strip(":").replace(" ", "")

    db_type = args.db_type or ("sqlite" if args.sqlite_path else "pg")
    schema = args.schema or ("public" if db_type == "pg" else "")

    # 构建接口清单
    endpoints: list[tuple[str, str, str, str]] = []
    if not args.no_perms:
        if args.controller:
            cp = Path(args.controller)
            if not cp.is_file():
                print(json.dumps({"ok": False, "error": f"--controller 文件不存在: {cp}"}, ensure_ascii=False))
                return 2
            endpoints = build_endpoints_from_controller(cp)
        if not endpoints and not args.no_default_crud:
            api_base = args.api_base or f"/v1/{camel}"
            endpoints = build_crud_endpoints(api_base)

    roles = resolve_roles(args)
    extra_perms = load_extra_perms(args.extra_perms)

    info = None
    if args.apply:
        from db_config import discover_datasource
        overrides = {k: v for k, v in {
            "host": args.host, "port": args.port, "database": args.database,
            "user": args.user, "password": args.password, "dbType": args.db_type,
        }.items() if v is not None and v != ""}
        if args.no_backend_config:
            if not (args.db_type and (args.host or args.sqlite_path)):
                print(json.dumps({"ok": False, "error": "--no-backend-config 需同时传 --db-type 及 --host/--sqlite-path 等连接参数"}, ensure_ascii=False))
                return 2
            if args.db_type == "sqlite":
                info = {"dbType": "sqlite", "sqlitePath": str(Path(args.sqlite_path).resolve()), "schema": ""}
            else:
                info = {"dbType": args.db_type, "host": args.host, "port": args.port, "database": args.database,
                        "user": args.user, "password": args.password or "", "schema": args.schema or ("public" if args.db_type == "pg" else "")}
        else:
            cfg_root = Path(args.config_root or args.project_root or ".").resolve()
            disc_module = Path(args.module) if args.module else (cfg_root / "run" if (cfg_root / "run").is_dir() else None)
            info = discover_datasource(
                cfg_root, disc_module,
                "", ds_name=args.ds, db_type=args.db_type or "", overrides=overrides, sm4_key_path=args.sm4_key,
            )
        if not info:
            print(json.dumps({"ok": False, "error": "未能从后端配置发现数据源，请检查 --project-root/--module/--ds"}, ensure_ascii=False))
            return 2
        db_type = info["dbType"]
        schema = args.schema or (info.get("schema") or ("public" if db_type == "pg" else ""))
        if args.sqlite_path:
            info["sqlitePath"] = str(Path(args.sqlite_path).resolve())
        if info.get("dsName") or info.get("url"):
            pass

    sql_text, meta = build_sql_bundle(
        name=args.name, route_path=args.route_path, component=args.component, route_name=args.route_name,
        icon=args.icon, parent_id=args.parent_id, roles=roles, menu_type=args.menu_type, db_type=db_type,
        schema=schema, with_perms=not args.no_perms, perms_only=args.perms_only, endpoints=endpoints,
        url_prefix=url_prefix, btn_prefix=btn_prefix, perm_group=args.perm_group, extra_perms=extra_perms,
    )

    written_files: list[str] = []
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(sql_text, encoding="utf-8")
        written_files.append(str(out_p))

    project_sql_file = ""
    if args.project_root and not args.no_project_sql:
        ps_name = (args.sql_name or f"{camel}_menu").strip()
        if not ps_name.endswith(".sql"):
            ps_name += ".sql"
        project_sql_file = str(Path(args.project_root) / "sql" / "business" / ps_name)
        if args.apply:
            # 正式执行时才把迁移 SQL 写入项目目录（dry-run 预览不污染工程），除非显式指定了 --out
            ps_path = Path(project_sql_file)
            ps_path.parent.mkdir(parents=True, exist_ok=True)
            ps_path.write_text(sql_text, encoding="utf-8")
            written_files.append(project_sql_file)
        else:
            # dry-run 时若文件不存在也生成供审阅，已存在则写入待应用版本供 git diff
            ps_path = Path(project_sql_file)
            ps_path.parent.mkdir(parents=True, exist_ok=True)
            ps_path.write_text(sql_text, encoding="utf-8")
            written_files.append(project_sql_file)

    apply_result = None
    cache_refresh = {"attempted": False}
    if args.apply:
        from db_config import DbRunner
        with DbRunner(info) as runner:
            stmts = [s.strip() for s in sql_text.split(";")
                     if s.strip() and not all(l.strip().startswith("--") or not l.strip() for l in s.splitlines())]
            ok_count, errors = 0, []
            for idx, st in enumerate(stmts):
                try:
                    runner.execute(st)
                    ok_count += 1
                except Exception as e:  # noqa: BLE001
                    errors.append({"index": idx, "error": str(e), "sqlPreview": st[:200]})
            # 回查验证（真实落库行数）
            verify = {}
            try:
                if db_type == "pg":
                    mid = runner.fetch_scalar(
                        f'SELECT COUNT(*) FROM "{schema}".sys_menu WHERE route_path = :rp AND COALESCE(is_deleted,0)=0',
                        {"rp": args.route_path},
                    )
                    pids = runner.fetch_scalar(
                        f'SELECT COUNT(*) FROM "{schema}".sys_permission p WHERE EXISTS (SELECT 1 FROM "{schema}".sys_menu m WHERE m.id = p.menu_id AND m.route_path = :rp AND COALESCE(m.is_deleted,0)=0)',
                        {"rp": args.route_path},
                    )
                elif db_type == "sqlite":
                    mid = runner.fetch_scalar("SELECT COUNT(*) FROM sys_menu WHERE route_path = ? AND COALESCE(is_deleted,0)=0", (args.route_path,))
                    pids = runner.fetch_scalar(
                        "SELECT COUNT(*) FROM sys_permission p WHERE EXISTS (SELECT 1 FROM sys_menu m WHERE m.id = p.menu_id AND m.route_path = ? AND COALESCE(m.is_deleted,0)=0)",
                        (args.route_path,),
                    )
                else:
                    mid = runner.fetch_scalar("SELECT COUNT(*) FROM sys_menu WHERE route_path = %s AND COALESCE(is_deleted,0)=0", (args.route_path,))
                    pids = runner.fetch_scalar(
                        "SELECT COUNT(*) FROM sys_permission p WHERE EXISTS (SELECT 1 FROM sys_menu m WHERE m.id = p.menu_id AND m.route_path = %s AND COALESCE(m.is_deleted,0)=0)",
                        (args.route_path,),
                    )
                verify = {"menuRows": mid, "permissionsLinkedToMenu": pids}
            except Exception as ve:  # noqa: BLE001
                verify = {"error": str(ve)}
            apply_result = {"executedStatements": ok_count, "errors": errors, "verify": verify, "dbType": db_type, "schema": schema}

            if errors:
                print(json.dumps({"ok": False, "applied": True, "applyResult": apply_result, "sqlFile": written_files, "meta": meta}, ensure_ascii=False, indent=2))
                return 1

        if args.gateway_url and args.refresh_token:
            cache_refresh = refresh_permission_cache(args.gateway_url, args.refresh_token)

    cache_hint = (
        "直接 SQL 写库后 Redis 权限缓存不会自动更新！需用有效登录 token 调用 POST /system/v1/rolePerm/iniConfig "
        "（single 直连 9102 或 cloud 经网关 9102 路径相同；在后台已登录页面可用 axios.post('/system/v1/rolePerm/iniConfig') "
        "或 fetch('/api/system/v1/rolePerm/iniConfig', {method:'POST', headers:{Authorization:'Bearer '+token}})），"
        "或在后台菜单管理重新保存菜单/角色权限触发 iniConfig，并让使用户重新登录或刷新路由。"
    )

    result = {
        "ok": True,
        "dryRun": not args.apply,
        "applied": bool(args.apply),
        "scaffold": scaffold,
        "dbType": db_type,
        "routePath": args.route_path,
        "urlPrefix": url_prefix,
        "rolesGranted": roles,
        "menuSqlFile": project_sql_file or args.out,
        "writtenFiles": written_files,
        "meta": meta,
        "applyResult": apply_result,
        "cacheRefresh": cache_refresh,
        "cacheRefreshHint": None if cache_refresh.get("ok") else cache_hint,
        "warnings": (
            ["开启接口权限后，未在 sys_role_permission 授权的非 ROOT 角色访问这些接口会被拒绝(403)；"
             "确认 rolesGranted 覆盖了需要访问的角色（如 ADMIN），并通过 --refresh-token 或后台操作刷新 Redis 权限缓存。"]
            if not args.no_perms and not roles else []
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
