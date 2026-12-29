#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后端数据库连接配置自动发现与统一访问（支持 spring-taybct cloud / single）。

能力：
- 扫描模块 src/main/resources/application*.yml（含 profile/datasource 文件）及 cloud 本地 _ini/nacos/nacos-config.zip。
- 支持 dynamic-datasource（spring.datasource.dynamic.primary + datasource.<name>）和标准 spring.datasource.url。
- 支持框架 ENC(...) 数据源密文自动解密：纯 Python 实现 SM4/ECB/PKCS5Padding（与 SM4Coder.De 一致），密钥自动查找 sm4.key。
- 解析 JDBC URL（postgresql / mysql / sqlite），返回 host/port/database/schema/user/password 或 sqlite 文件路径。
- DbRunner 统一连接执行器：pg(pg8000) / sqlite(sqlite3 标准库) / mysql(pymysql)。
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sqlite3
import urllib.parse
import zipfile
from pathlib import Path

# ---------------- SM4 纯 Python 解密（SM4/ECB/PKCS5Padding） ----------------

_SBOX = [
    0xd6, 0x90, 0xe9, 0xfe, 0xcc, 0xe1, 0x3d, 0xb7, 0x16, 0xb6, 0x14, 0xc2, 0x28, 0xfb, 0x2c, 0x05,
    0x2b, 0x67, 0x9a, 0x76, 0x2a, 0xbe, 0x04, 0xc3, 0xaa, 0x44, 0x13, 0x26, 0x49, 0x86, 0x06, 0x99,
    0x9c, 0x42, 0x50, 0xf4, 0x91, 0xef, 0x98, 0x7a, 0x33, 0x54, 0x0b, 0x43, 0xed, 0xcf, 0xac, 0x62,
    0xe4, 0xb3, 0x1c, 0xa9, 0xc9, 0x08, 0xe8, 0x95, 0x80, 0xdf, 0x94, 0xfa, 0x75, 0x8f, 0x3f, 0xa6,
    0x47, 0x07, 0xa7, 0xfc, 0xf3, 0x73, 0x17, 0xba, 0x83, 0x59, 0x3c, 0x19, 0xe6, 0x85, 0x4f, 0xa8,
    0x68, 0x6b, 0x81, 0xb2, 0x71, 0x64, 0xda, 0x8b, 0xf8, 0xeb, 0x0f, 0x4b, 0x70, 0x56, 0x9d, 0x35,
    0x1e, 0x24, 0x0e, 0x5e, 0x63, 0x58, 0xd1, 0xa2, 0x25, 0x22, 0x7c, 0x3b, 0x01, 0x21, 0x78, 0x87,
    0xd4, 0x00, 0x46, 0x57, 0x9f, 0xd3, 0x27, 0x52, 0x4c, 0x36, 0x02, 0xe7, 0xa0, 0xc4, 0xc8, 0x9e,
    0xea, 0xbf, 0x8a, 0xd2, 0x40, 0xc7, 0x38, 0xb5, 0xa3, 0xf7, 0xf2, 0xce, 0xf9, 0x61, 0x15, 0xa1,
    0xe0, 0xae, 0x5d, 0xa4, 0x9b, 0x34, 0x1a, 0x55, 0xad, 0x93, 0x32, 0x30, 0xf5, 0x8c, 0xb1, 0xe3,
    0x1d, 0xf6, 0xe2, 0x2e, 0x82, 0x66, 0xca, 0x60, 0xc0, 0x29, 0x23, 0xab, 0x0d, 0x53, 0x4e, 0x6f,
    0xd5, 0xdb, 0x37, 0x45, 0xde, 0xfd, 0x8e, 0x2f, 0x03, 0xff, 0x6a, 0x72, 0x6d, 0x6c, 0x5b, 0x51,
    0x8d, 0x1b, 0xaf, 0x92, 0xbb, 0xdd, 0xbc, 0x7f, 0x11, 0xd9, 0x5c, 0x41, 0x1f, 0x10, 0x5a, 0xd8,
    0x0a, 0xc1, 0x31, 0x88, 0xa5, 0xcd, 0x7b, 0xbd, 0x2d, 0x74, 0xd0, 0x12, 0xb8, 0xe5, 0xb4, 0xb0,
    0x89, 0x69, 0x97, 0x4a, 0x0c, 0x96, 0x77, 0x7e, 0x65, 0xb9, 0xf1, 0x09, 0xc5, 0x6e, 0xc6, 0x84,
    0x18, 0xf0, 0x7d, 0xec, 0x3a, 0xdc, 0x4d, 0x20, 0x79, 0xee, 0x5f, 0x3e, 0xd7, 0xcb, 0x39, 0x48,
]
_FK = [0xa3b1bac6, 0x56aa3350, 0x677d9197, 0xb27022dc]
_CK = [
    0x00070e15, 0x1c232a31, 0x383f464d, 0x545b6269, 0x70777e85, 0x8c939aa1, 0xa8afb6bd, 0xc4cbd2d9,
    0xe0e7eef5, 0xfc030a11, 0x181f262d, 0x343b4249, 0x50575e65, 0x6c737a81, 0x888f969d, 0xa4abb2b9,
    0xc0c7ced5, 0xdce3eaf1, 0xf8ff060d, 0x141b2229, 0x30373e45, 0x4c535a61, 0x686f767d, 0x848b9299,
    0xa0a7aeb5, 0xbcc3cad1, 0xd8dfe6ed, 0xf4fb0209, 0x10171e25, 0x2c333a41, 0x484f565d, 0x646b7279,
]


def _rotl(x: int, n: int) -> int:
    return ((x << n) | (x >> (32 - n))) & 0xffffffff


def _tau(x: int) -> int:
    return (_SBOX[(x >> 24) & 0xff] << 24) | (_SBOX[(x >> 16) & 0xff] << 16) | (_SBOX[(x >> 8) & 0xff] << 8) | _SBOX[x & 0xff]


def _round_keys(mk: bytes) -> list[int]:
    K = [int.from_bytes(mk[i * 4:i * 4 + 4], "big") ^ _FK[i] for i in range(4)]
    rk = []
    for i in range(32):
        x = _tau(K[i + 1] ^ K[i + 2] ^ K[i + 3] ^ _CK[i])
        L = x ^ _rotl(x, 13) ^ _rotl(x, 23)
        K.append(K[i] ^ L)
        rk.append(K[i + 4])
    return rk


def sm4_ecb_decrypt_b64(cipher_b64: str, key: bytes) -> str:
    if len(key) != 16:
        raise ValueError(f"SM4 密钥必须为 16 字节，实际 {len(key)} 字节")
    data = base64.b64decode(cipher_b64.strip())
    if not data or len(data) % 16 != 0:
        raise ValueError("SM4 密文长度不是 16 的倍数")
    rk = _round_keys(key)
    out = b""
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        X = [int.from_bytes(blk[j * 4:j * 4 + 4], "big") for j in range(4)]
        for r in range(32):
            x = _tau(X[r + 1] ^ X[r + 2] ^ X[r + 3] ^ rk[31 - r])
            L = x ^ _rotl(x, 2) ^ _rotl(x, 10) ^ _rotl(x, 18) ^ _rotl(x, 24)
            X.append(X[r] ^ L)
        out += b"".join(v.to_bytes(4, "big") for v in X[-4:][::-1])
    pad = out[-1]
    if 1 <= pad <= 16 and out.endswith(bytes([pad]) * pad):
        out = out[:-pad]
    return out.decode("utf-8")


# ---------------- 轻量 YAML 解析（仅字典与标量，零第三方依赖） ----------------

def _strip_comment(line: str) -> str:
    in_s = in_d = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or line[i - 1] in (" ", "\t")):
            return line[:i]
    return line


def _scalar(v: str):
    v = v.strip()
    if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
        return v[1:-1]
    if v in ("", "null", "Null", "NULL", "~"):
        return "" if v == "" else None
    return v


def parse_simple_yaml(text: str) -> dict:
    root: dict = {}
    # 栈元素: (indent, dict) 根 indent 为 -1
    stack: list[tuple[int, dict]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        s = _strip_comment(raw.rstrip())
        if not s.strip() or s.strip() in ("---", "..."):
            continue
        indent = len(s) - len(s.lstrip(" "))
        body = s.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        cur = stack[-1][1]
        if body.startswith("- "):
            continue
        if ":" not in body:
            continue
        k, _, rest = body.partition(":")
        key = k.strip().strip("\"'")
        val = rest.strip()
        if not key:
            continue
        if val == "" or val.startswith("#"):
            child: dict = {}
            cur[key] = child
            stack.append((indent, child))
        else:
            cur[key] = _scalar(val)
    return root


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        elif v is not None:
            out[k] = v
    return out


def _get_path(d: dict, *keys):
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


# ---------------- 配置发现与数据源选择 ----------------

def _read_zip_ymls(zip_path: Path) -> list[tuple[str, str]]:
    out = []
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if n.lower().endswith((".yml", ".yaml")) and not n.endswith("/")]
        # 普通配置先合并，taybct-datasource 相关后合并以获得更高优先级
        names.sort(key=lambda n: (0 if "datasource" not in n.lower() else 1, n))
        for n in names:
            out.append((f"{zip_path.name}!{n}", z.read(n).decode("utf-8", errors="replace")))
    return out


def collect_config_docs(project_root: Path, module: Path | None, scaffold: str) -> tuple[dict, list[str]]:
    docs: list[tuple[str, str]] = []
    # 1. cloud 本地 Nacos 配置包（init 导入 Nacos 的配置源）
    if scaffold == "cloud":
        nacos_dir = project_root / "_ini" / "nacos"
        for zp in sorted(nacos_dir.glob("*.zip")):
            try:
                docs.extend(_read_zip_ymls(zp))
            except Exception:
                pass
        for y in sorted(nacos_dir.rglob("*.yml")):
            if y.is_file():
                docs.append((str(y), y.read_text(encoding="utf-8", errors="replace")))

    res_dirs: list[Path] = []
    if module and (module / "src/main/resources").is_dir():
        res_dirs.append(module / "src/main/resources")
    if scaffold == "single" and (project_root / "run/src/main/resources").is_dir():
        p = project_root / "run/src/main/resources"
        if p not in res_dirs:
            res_dirs.append(p)
    if scaffold == "cloud":
        # 不为非目标模块混入数据源，仅收集顶层公共 bootstrap（若存在）
        for bp in project_root.glob("*/src/main/resources/bootstrap*.yml"):
            if bp.is_file():
                docs.append((str(bp), bp.read_text(encoding="utf-8", errors="replace")))

    # 模块本地优先级高于 Nacos 包
    ordered_local: list[Path] = []
    for rd in res_dirs:
        base_names = ["bootstrap.yml"] + [p.name for p in sorted(rd.glob("bootstrap-*.yml"))] + [
            "application.yml",
        ]
        ordered_local.extend(rd / n for n in base_names if (rd / n).is_file())
        ordered_local.extend(sorted(rd.glob("application-datasource*.yml")))
        # 排除 datasource 的其它 profile 文件稍后按 active profile 追加
        others = sorted(p for p in rd.glob("application-*.yml") if "datasource" not in p.name)
        ordered_local.extend(others)
    seen_files = set()
    local_docs = []
    for p in ordered_local:
        rp = str(p.resolve()).lower()
        if rp not in seen_files and p.is_file():
            seen_files.add(rp)
            local_docs.append((str(p), p.read_text(encoding="utf-8", errors="replace")))

    merged: dict = {}
    sources: list[str] = []
    for name, text in docs + local_docs:
        try:
            y = parse_simple_yaml(text)
            merged = deep_merge(merged, y)
            if "datasource" in text:
                sources.append(name)
        except Exception:
            pass
    # active profile 对应的 application-<profile>.yml / application-datasource-<profile>.yml 最后覆盖
    active = str(_get_path(merged, "spring", "profiles", "active") or "dev").strip()
    for rd in res_dirs:
        for pat in (f"application-{active}.yml", f"application-datasource-{active}.yml"):
            p = rd / pat
            if p.is_file():
                merged = deep_merge(merged, parse_simple_yaml(p.read_text(encoding="utf-8", errors="replace")))
                if "datasource" in p.name or "datasource" in p.read_text(encoding="utf-8", errors="replace"):
                    sources.append(str(p))
    return merged, sources


def _resolve_placeholders(val: str, root: dict, user_dir: str) -> str:
    if not isinstance(val, str):
        return val

    def repl(m: re.Match) -> str:
        expr = m.group(1).strip()
        if ":" in expr:
            key, default = expr.split(":", 1)
            if key == "user.dir":
                return user_dir
            env_v = os.environ.get(key.strip())
            return env_v if env_v is not None else default
        if expr == "user.dir":
            return user_dir
        # 尝试从配置树中按路径找值
        cur = root
        for part in expr.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                cur = None
                break
        return str(cur) if cur is not None and not isinstance(cur, (dict, list)) else m.group(0)

    for _ in range(3):
        nxt = re.sub(r"\$\{([^}]+)\}", repl, val)
        if nxt == val:
            break
        val = nxt
    return val


def find_sm4_key(project_root: Path, module: Path | None, config: dict, explicit_key: str = "") -> bytes | None:
    candidates: list[Path] = []
    if explicit_key:
        candidates.append(Path(explicit_key))
    prop_path = config.get("sm4-key-path")
    if isinstance(prop_path, str) and prop_path.strip():
        candidates.append(Path(prop_path.strip()))
    candidates.extend([
        project_root / "sm4.key",
        project_root / "run/src/main/resources/sm4.key",
        project_root / "spring-taybct-common/src/main/resources/sm4.key",
    ])
    if module:
        candidates.extend([
            module / "src/main/resources/sm4.key",
            module / "target/classes/sm4.key",
        ])
    for c in candidates:
        if c.is_file():
            return c.read_bytes()
    for k in sorted(project_root.rglob("sm4.key")):
        if "generated-sources" not in str(k):
            return k.read_bytes()
    return None


def parse_jdbc_url(jdbc_url: str, project_root: Path) -> dict:
    u = jdbc_url.strip()
    if u.startswith("jdbc:postgresql:"):
        m = re.match(r"jdbc:postgresql://([^/:?]+)(?::(\d+))?/([^?]+)(?:\?(.*))?", u)
        if not m:
            raise ValueError(f"无法解析 PostgreSQL JDBC URL: {u}")
        host, port, db, qs = m.groups()
        params = urllib.parse.parse_qs(qs or "")
        schema = (params.get("currentSchema") or params.get("currentschema") or ["public"])[0]
        return {"dbType": "pg", "host": host, "port": int(port or 5432), "database": db, "schema": schema, "sqlitePath": ""}
    if u.startswith("jdbc:mysql:"):
        m = re.match(r"jdbc:mysql://([^/:?]+)(?::(\d+))?/([^?]+)", u)
        if not m:
            raise ValueError(f"无法解析 MySQL JDBC URL: {u}")
        host, port, db = m.groups()
        return {"dbType": "mysql", "host": host, "port": int(port or 3306), "database": db, "schema": "", "sqlitePath": ""}
    if u.startswith("jdbc:sqlite:"):
        sp = u[len("jdbc:sqlite:"):]
        if sp in (":memory:", "file:memory"):
            raise ValueError("内存 SQLite(:memory:) 重启即失，不能作为持久业务表目标")
        # sqlite-jdbc 支持 jdbc:sqlite:file:path 写法
        if sp.startswith("file:") and not re.match(r"^file:/[A-Za-z]:", sp):
            sp = sp[5:]
        p = Path(sp)
        if not p.is_absolute():
            p = (project_root / sp).resolve()
        return {"dbType": "sqlite", "host": "", "port": 0, "database": p.name, "schema": "", "sqlitePath": str(p)}
    raise ValueError(f"暂不支持的数据库 JDBC 类型: {u[:60]}（支持 postgresql / mysql / sqlite）")


def discover_datasource(project_root: Path | str, module: Path | str | None = None, scaffold: str = "",
                        ds_name: str = "", db_type: str = "", overrides: dict | None = None,
                        sm4_key_path: str = "") -> dict:
    root = Path(project_root).resolve()
    mod = Path(module).resolve() if module else None
    warnings: list[str] = []
    config, sources = collect_config_docs(root, mod, scaffold)
    user_dir = str(root)

    ds_map = _get_path(config, "spring", "datasource", "dynamic", "datasource")
    if not isinstance(ds_map, dict):
        ds_map = {}
    primary = str(_get_path(config, "spring", "datasource", "dynamic", "primary") or "").strip()

    chosen_name = ds_name
    node: dict | None = None
    if chosen_name:
        if chosen_name not in ds_map:
            raise RuntimeError(f"指定数据源 {chosen_name} 在配置中不存在（可选: {', '.join(ds_map.keys()) or '无 dynamic 节点'}）")
        node = ds_map[chosen_name]
    elif db_type:
        # 按用户指定 dbType 选择匹配的数据源节点
        for name, n in ds_map.items():
            if not isinstance(n, dict):
                continue
            u = str(_resolve_placeholders(str(n.get("url") or n.get("jdbc-url") or ""), config, user_dir))
            kind = "sqlite" if "jdbc:sqlite" in u else ("mysql" if "jdbc:mysql" in u else ("pg" if "jdbc:postgresql" in u else ""))
            if kind == db_type:
                chosen_name, node = name, n
                break
    elif primary and primary in ds_map:
        chosen_name, node = primary, ds_map[primary]
    elif "master" in ds_map:
        chosen_name, node = "master", ds_map["master"]
    elif len(ds_map) == 1:
        chosen_name, node = next(iter(ds_map.items()))

    url = user = password = driver = ""
    if node and isinstance(node, dict):
        url = str(node.get("url") or node.get("jdbc-url") or node.get("jdbcUrl") or "")
        user = str(node.get("username") or "")
        password = str(node.get("password") or "")
        driver = str(node.get("driver-class-name") or node.get("driverClassName") or "")
    else:
        # 非 dynamic 标准单数据源
        url = str(_get_path(config, "spring", "datasource", "url") or _get_path(config, "spring", "datasource", "jdbc-url") or "")
        user = str(_get_path(config, "spring", "datasource", "username") or "")
        password = str(_get_path(config, "spring", "datasource", "password") or "")
        driver = str(_get_path(config, "spring", "datasource", "driver-class-name") or "")
        if not url and db_type and chosen_name is None:
            chosen_name = "(cli-overrides)"

    url = _resolve_placeholders(url, config, user_dir)
    user = _resolve_placeholders(user, config, user_dir)
    password = _resolve_placeholders(password, config, user_dir)
    driver = _resolve_placeholders(driver, config, user_dir)

    # 解密 ENC(...)（框架 SM4Coder.De）
    sm4_key = None
    need_dec = any(v.startswith("ENC(") and v.endswith(")") for v in (url, user, password, driver))
    if need_dec:
        sm4_key = find_sm4_key(root, mod, config, sm4_key_path)

    def dec(v: str, label: str) -> str:
        m = re.fullmatch(r"ENC\((.*)\)", v.strip(), re.S)
        if not m:
            return v
        if not sm4_key:
            warnings.append(f"{label} 为 ENC(...) 加密值，但未找到 sm4.key，请用 --password 等参数显式传入")
            return v
        try:
            return sm4_ecb_decrypt_b64(m.group(1), sm4_key)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{label} SM4 解密失败（请确认 sm4.key 匹配或用 --password 覆盖）: {e}")
            return v

    url = dec(url, "url")
    user = dec(user, "username")
    password = dec(password, "password")
    driver = dec(driver, "driver")

    overrides = {k: v for k, v in (overrides or {}).items() if v not in (None, "")}
    info: dict
    if url and url.startswith("jdbc:"):
        info = parse_jdbc_url(url, root)
        if overrides.get("schema") and info["dbType"] == "pg":
            info["schema"] = overrides["schema"]
    else:
        # 无 jdbc url（例如完全走 CLI 覆盖参数时）
        bt = db_type or overrides.get("dbType") or "pg"
        if bt == "sqlite":
            sp = overrides.get("sqlitePath") or str(root / "_ini/sqlite/taybct.db")
            info = {"dbType": "sqlite", "host": "", "port": 0, "database": Path(sp).name, "schema": "", "sqlitePath": str(Path(sp).resolve())}
        else:
            info = {"dbType": bt, "host": "127.0.0.1", "port": 5432 if bt == "pg" else 3306,
                    "database": "taybct", "schema": "public" if bt == "pg" else "", "sqlitePath": ""}
        warnings.append("未从配置中解析到有效的 spring.datasource url，已使用默认/命令行覆盖参数")

    # 命令行显式覆盖
    if overrides.get("host"):
        info["host"] = overrides["host"]
    if overrides.get("port"):
        info["port"] = int(overrides["port"])
    if overrides.get("database"):
        info["database"] = overrides["database"]
    if overrides.get("schema") and info["dbType"] == "pg":
        info["schema"] = overrides["schema"]
    user = overrides.get("user") or user
    password = overrides.get("password") if overrides.get("password") is not None else password
    if info["dbType"] == "pg" and not info.get("schema"):
        info["schema"] = "public"

    info.update({
        "user": user,
        "password": password or "",
        "dsName": chosen_name or "",
        "jdbcUrl": url,
        "sourceFiles": sources,
        "warnings": warnings,
    })
    # 如果环境变量 DB_PASSWORD 设置且未显式覆盖，优先使用环境变量（兼容原行为）
    if not overrides.get("password") and os.environ.get("DB_PASSWORD"):
        info["password"] = os.environ["DB_PASSWORD"]
    return info


def public_datasource_view(info: dict) -> dict:
    """输出到日志/JSON 的脱敏视图（绝不打印明文密码）。"""
    keys = ("dbType", "dsName", "host", "port", "database", "schema", "sqlitePath", "user", "jdbcUrl")
    v = {k: info.get(k, "") for k in keys}
    if v.get("jdbcUrl") and "?" in str(v["jdbcUrl"]):
        v["jdbcUrl"] = str(v["jdbcUrl"]).split("?", 1)[0]
    v["passwordConfigured"] = bool(info.get("password"))
    return v


# ---------------- 统一数据库连接执行器 ----------------

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def qident(name: str, db_type: str) -> str:
    if not IDENT_RE.match(name or ""):
        raise ValueError(f"非法标识符: {name!r}")
    return f"`{name}`" if db_type == "mysql" else f'"{name}"'


def pg_canonical_type(raw_type: str, length: int = 0, precision: int = 0, scale: int = 0) -> str:
    t = (raw_type or "").strip().lower()
    if t in ("int8", "bigint"):
        return "int8"
    if t in ("int4", "integer", "int"):
        return "int4"
    if t in ("int2", "smallint"):
        return "int2"
    if t in ("numeric", "decimal"):
        return f"numeric({precision or 18},{scale})"
    if t in ("float8", "double precision"):
        return "float8"
    if t in ("float4", "real"):
        return "float4"
    if t.startswith("timestamp"):
        return "timestamp(6)"
    if t.startswith("time"):
        return "time"
    if t == "date":
        return "date"
    if t in ("bool", "boolean"):
        return "bool"
    if t in ("jsonb", "json"):
        return "jsonb"
    if t == "bytea":
        return "bytea"
    if t in ("varchar", "character varying"):
        return f"varchar({length})" if length else "text"
    if t in ("char", "character", "bpchar"):
        return f"char({length or 1})"
    return t


def mysql_canonical_type(raw_type: str, length: int = 0, precision: int = 0, scale: int = 0) -> str:
    t = (raw_type or "").strip().lower()
    if t == "bigint":
        return "bigint"
    if t == "int":
        return "int"
    if t == "smallint":
        return "smallint"
    if t in ("decimal", "numeric"):
        return f"decimal({precision or 18},{scale})"
    if t == "double":
        return "double"
    if t == "float":
        return "float"
    if t == "datetime":
        return "datetime"
    if t in ("json", "longtext") and t == "json":
        return "json"
    if t == "varchar":
        return f"varchar({length})" if length else "text"
    if t == "char":
        return f"char({length or 1})"
    if t == "tinyint" and length in (1, 0):
        return "tinyint(1)"
    return t


class DbRunner:
    def __init__(self, info: dict):
        self.info = info
        self.db_type = info["dbType"]
        self.schema = info.get("schema") or "public"
        self.conn = None
        self._pg = None

    def __enter__(self):
        if self.db_type == "sqlite":
            sp = Path(self.info["sqlitePath"])
            sp.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(sp), timeout=30)
        elif self.db_type == "pg":
            import pg8000.native as pg  # type: ignore
            self.conn = pg.Connection(
                user=self.info.get("user") or "postgres",
                host=self.info.get("host") or "127.0.0.1",
                port=int(self.info.get("port") or 5432),
                database=self.info.get("database") or "taybct",
                password=self.info.get("password") or "",
            )
            self.conn.run(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
            self.conn.run(f'SET search_path TO "{self.schema}", public')
        else:
            try:
                import pymysql  # type: ignore
            except ImportError as e:
                raise RuntimeError("目标数据源为 MySQL，当前 Python 缺少 pymysql，请先执行: python -m pip install pymysql") from e
            self.conn = pymysql.connect(
                host=self.info.get("host") or "127.0.0.1",
                port=int(self.info.get("port") or 3306),
                database=self.info.get("database") or "taybct",
                user=self.info.get("user") or "root",
                password=self.info.get("password") or "",
                charset="utf8mb4", autocommit=False,
            )
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self.conn is not None:
                if self.db_type != "pg":
                    if exc_type is None:
                        self.conn.commit()
                    else:
                        self.conn.rollback()
                self.conn.close()
        except Exception:
            pass

    def _run_pg(self, sql: str, params: dict | None = None):
        # pg8000.native 走扩展查询协议自动提交，无 commit() 方法
        return self.conn.run(sql, **(params or {}))

    def execute(self, sql: str, params=None):
        if self.db_type == "pg":
            return self._run_pg(sql, params or {})
        cur = self.conn.cursor()
        cur.execute(sql, params if params is not None else ())
        self.conn.commit()
        return cur

    def run_statements(self, sql_script: str):
        stmts = [s.strip() for s in sql_script.split(";") if s.strip() and not all(l.strip().startswith("--") or not l.strip() for l in s.splitlines())]
        for st in stmts:
            try:
                self.execute(st)
            except Exception as e:  # noqa: BLE001
                # MySQL 不支持 CREATE INDEX IF NOT EXISTS；已存在的同名索引视为幂等跳过
                msg = str(e)
                if "Duplicate key name" in msg or "1061" in msg or ("already exists" in msg.lower() and "index" in st.lower()):
                    continue
                raise

    def fetch_scalar(self, sql: str, params=None) -> int:
        rows = self._run_pg(sql, params or {}) if self.db_type == "pg" else self.execute(sql, params).fetchall()
        if rows and rows[0]:
            return int(rows[0][0])
        return 0

    def table_exists(self, table: str) -> bool:
        if self.db_type == "pg":
            rows = self._run_pg("SELECT 1 FROM information_schema.tables WHERE table_schema = :sch AND table_name = :t",
                                {"sch": self.schema, "t": table})
            return len(rows) > 0
        if self.db_type == "sqlite":
            return self.fetch_scalar("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?", (table,)) > 0
        return self.fetch_scalar("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
                                 (self.info.get("database"), table)) > 0

    def table_columns(self, table: str) -> set[str]:
        if self.db_type == "pg":
            rows = self._run_pg("SELECT column_name FROM information_schema.columns WHERE table_schema = :sch AND table_name = :t",
                                {"sch": self.schema, "t": table})
            return {r[0] for r in rows}
        if self.db_type == "sqlite":
            rows = self.execute(f"PRAGMA table_info({qident(table, 'sqlite')})").fetchall()
            return {r[1] for r in rows}
        rows = self.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
                            (self.info.get("database"), table)).fetchall()
        return {r[0] for r in rows}

    def table_columns_detail(self, table: str) -> dict[str, dict]:
        """读取数据库真实列详情：{col: {rawType, length, precision, scale, nullable, default, remark}}。

        供增量迁移对比目标 spec 模型使用。
        """
        out: dict[str, dict] = {}
        if self.db_type == "pg":
            rows = self._run_pg(
                "SELECT c.column_name, c.data_type, c.character_maximum_length, c.numeric_precision, "
                "c.numeric_scale, c.is_nullable, c.column_default, "
                "COALESCE(pgd.description, '') AS remark "
                "FROM information_schema.columns c "
                "JOIN pg_catalog.pg_namespace pn ON pn.nspname = c.table_schema "
                "JOIN pg_catalog.pg_class pc ON pc.relnamespace = pn.oid AND pc.relname = c.table_name "
                "LEFT JOIN pg_catalog.pg_description pgd "
                "  ON pgd.objoid = pc.oid AND pgd.objsubid = c.ordinal_position "
                "WHERE c.table_schema = :sch AND c.table_name = :t ORDER BY c.ordinal_position",
                {"sch": self.schema, "t": table},
            )
            for name, dtype, clen, nprec, nscale, is_null, cdef, remark in rows:
                out[str(name)] = {
                    "rawType": str(dtype), "length": int(clen or 0),
                    "precision": int(nprec or 0), "scale": int(nscale or 0),
                    "nullable": str(is_null).upper() != "NO",
                    "default": cdef, "remark": str(remark or ""),
                    "canonType": pg_canonical_type(str(dtype), int(clen or 0), int(nprec or 0), int(nscale or 0)),
                }
            return out
        if self.db_type == "sqlite":
            rows = self.execute(f"PRAGMA table_info({qident(table, 'sqlite')})").fetchall()
            for r in rows:
                raw_t = str(r[2] or "TEXT")
                m = re.match(r"^\s*([A-Za-z ]+)(?:\s*\(\s*(\d+)\s*(?:,\s*(\d+))?\s*\))?\s*$", raw_t)
                base = (m.group(1) if m else raw_t).strip()
                ln = int(m.group(2) or 0) if m else 0
                sc = int(m.group(3) or 0) if m and m.group(3) else 0
                prec = ln if base.lower() == "numeric" else 0
                out[str(r[1])] = {
                    "rawType": raw_t.strip().lower(), "rawTypeFull": raw_t,
                    "length": 0 if base.lower() == "numeric" else ln,
                    "precision": prec, "scale": sc,
                    "nullable": (not bool(r[3])) and (not bool(r[5])),
                    "default": r[4], "pk": bool(r[5]), "remark": "",
                    "canonType": re.sub(r"\s+", "", raw_t.lower()),
                }
            return out
        rows = self.execute(
            "SELECT column_name, data_type, character_maximum_length, numeric_precision, numeric_scale, "
            "is_nullable, column_default, column_comment FROM information_schema.columns "
            "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
            (self.info.get("database"), table),
        ).fetchall()
        for name, dtype, clen, nprec, nscale, is_null, cdef, remark in rows:
            out[str(name)] = {
                "rawType": str(dtype), "length": int(clen or 0),
                "precision": int(nprec or 0), "scale": int(nscale or 0),
                "nullable": str(is_null).upper() != "NO",
                "default": cdef, "remark": str(remark or ""),
                "canonType": mysql_canonical_type(str(dtype), int(clen or 0), int(nprec or 0), int(nscale or 0)),
            }
        return out

    def insert_row(self, table: str, row: dict, jdbc_types: dict[str, str] | None = None):
        cols = list(row.keys())
        if self.db_type == "pg":
            from datetime import datetime as _dt, date as _d
            from decimal import Decimal as _Dec
            jdbc_types = jdbc_types or {}
            names = ", ".join(qident(c, "pg") for c in cols)
            holders = ", ".join(f":p{i}" for i in range(len(cols)))
            params = {}
            for i, c in enumerate(cols):
                v = row[c]
                jt = str(jdbc_types.get(c, "")).upper()
                if isinstance(v, str):
                    try:
                        if jt == "DATE" and len(v) >= 10:
                            v = _d.fromisoformat(v[:10])
                        elif jt in ("TIMESTAMP", "DATETIME") and len(v) >= 10:
                            v = _dt.fromisoformat(v[:19].replace("T", " "))
                        elif jt in ("DECIMAL", "NUMERIC") and v.strip():
                            v = _Dec(v)
                    except ValueError:
                        pass
                elif isinstance(v, float) and jt in ("DECIMAL", "NUMERIC"):
                    v = _Dec(str(v))
                params[f"p{i}"] = v
            self._run_pg(f'INSERT INTO {qident(table, "pg")} ({names}) VALUES ({holders})', params)
        else:
            q = "`" if self.db_type == "mysql" else '"'
            names = ", ".join(f"{q}{c}{q}" for c in cols)
            ph = ", ".join("?" if self.db_type == "sqlite" else "%s" for _ in cols)
            vals = tuple(row[c] for c in cols)
            cur = self.conn.cursor()
            cur.execute(f"INSERT INTO {q}{table}{q} ({names}) VALUES ({ph})", vals)
            self.conn.commit()
