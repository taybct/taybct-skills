#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载并缓存本技能所需的最小依赖 jar（FreeMarker + JDT 格式化器）。

用法：
    python prepare_deps.py [--cache-dir DIR] [--check]

默认缓存目录：~/.workbuddy/.cache/spring-taybct-mybatisx-maker/
成功后生成 <cache>/classpath.txt（Windows 用 ; 分隔，其他系统用 :）。

依赖解析策略：从根坐标出发递归读取 POM 的 dependencies（跳过 optional=true、
scope=test/provided），兼容 POM properties 中的 ${xxx} 版本占位符；遇到无法解析的
版本占位符时用父 POM / 已解析 properties 兜底，仍失败则跳过并记录。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOTS = [
    ("org.freemarker", "freemarker", "2.3.33"),
    ("org.eclipse.jdt", "org.eclipse.jdt.core", "3.33.0"),
    ("org.osgi", "org.osgi.service.prefs", "1.1.2"),
]
MIRRORS = [
    "https://maven.aliyun.com/repository/public",
    "https://repo1.maven.org/maven2",
]
NS = "{http://maven.apache.org/POM/4.0.0}"


def default_cache_dir() -> Path:
    return Path.home() / ".workbuddy" / ".cache" / "spring-taybct-mybatisx-maker"


def http_get(url: str, timeout: int = 30) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "spring-taybct-mybatisx-maker/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return resp.read()
    except Exception:
        return None
    return None


def fetch_pom(g: str, a: str, v: str) -> ET.Element | None:
    rel = f"{g.replace('.', '/')}/{a}/{v}/{a}-{v}.pom"
    for mirror in MIRRORS:
        data = http_get(f"{mirror}/{rel}")
        if data:
            try:
                return ET.fromstring(data)
            except ET.ParseError:
                continue
    return None


def fetch_jar(g: str, a: str, v: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        return True
    rel = f"{g.replace('.', '/')}/{a}/{v}/{a}-{v}.jar"
    for mirror in MIRRORS:
        data = http_get(f"{mirror}/{rel}", timeout=120)
        if data:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".jar.part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return True
    return False


def _text(node, tag, default=None):
    el = node.find(f"{NS}{tag}") if node is not None else None
    if el is None:
        el = node.find(tag) if node is not None else None
    return el.text.strip() if el is not None and el.text else default


def resolve_props(pom: ET.Element) -> dict:
    props = {}
    pe = pom.find(f"{NS}properties")
    if pe is not None:
        for child in pe:
            tag = child.tag.replace(NS, "")
            if child.text:
                props[tag] = child.text.strip()
    # project.* 常见变量
    props.setdefault("project.version", _text(pom, "version", ""))
    props.setdefault("project.groupId", _text(pom, "groupId", ""))
    return props


def interpolate(value: str, props: dict) -> str | None:
    if value is None:
        return None
    m = re.fullmatch(r"\$\{([^}]+)\}", value.strip())
    if m and m.group(1) in props:
        return props[m.group(1)]
    if "${" in value:
        out = value
        for k, v in props.items():
            out = out.replace("${" + k + "}", v)
        return None if "${" in out else out
    return value


def is_range(v: str | None) -> bool:
    return bool(v) and v.strip()[:1] in "[("


def ver_tuple(v: str) -> tuple:
    parts = []
    for p in re.findall(r"\d+", v):
        parts.append(int(p))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def range_contains(rng: str, ver: str) -> bool:
    m = re.match(r"([\[(])\s*([^,]+)\s*,\s*([^\])]+)\s*([\])])", rng.strip())
    if not m:
        return False
    lo_inc, lo, hi, hi_inc = m.group(1) == "[", ver_tuple(m.group(2)), ver_tuple(m.group(3)), m.group(4) == "]"
    t = ver_tuple(ver)
    return (lo <= t if lo_inc else lo < t) and (t <= hi if hi_inc else t < hi)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", default=str(default_cache_dir()))
    ap.add_argument("--check", action="store_true", help="只检查依赖是否齐全，不下载")
    args = ap.parse_args()

    cache = Path(args.cache_dir)
    jars = cache / "jars"
    cp_file = cache / "classpath.txt"

    if args.check and cp_file.exists() and all(Path(p).exists() for p in cp_file.read_text().split(os.pathsep) if p):
        print(f"[deps] OK: {cp_file}")
        return 0

    seen: set[tuple[str, str]] = set()
    artifacts: list[tuple[str, str, str]] = []
    missing: list[str] = []
    fixed: dict[tuple[str, str], str] = {}
    pending: list[tuple[str, str, str, dict]] = []

    def walk(g: str, a: str, v: str, props: dict | None = None) -> None:
        key = (g, a)
        if key in seen:
            return
        seen.add(key)
        pom = fetch_pom(g, a, v)
        if pom is None:
            missing.append(f"{g}:{a}:{v} (pom)")
            return
        artifacts.append((g, a, v))
        p = resolve_props(pom)
        if props:
            for k, val in props.items():
                p.setdefault(k, val)
        deps = pom.find(f"{NS}dependencies")
        if deps is None:
            return
        specs: list[tuple[str, str, str, dict]] = []
        for d in deps.findall(f"{NS}dependency"):
            dg = _text(d, "groupId")
            da = _text(d, "artifactId")
            dv = _text(d, "version")
            opt = (_text(d, "optional", "false") or "false").lower() == "true"
            scope = (_text(d, "scope", "compile") or "compile").lower()
            if opt or scope in ("test", "provided", "system"):
                continue
            if not dg or not da or not dv:
                continue
            dg = interpolate(dg, p) or dg
            da = interpolate(da, p) or da
            rng = interpolate(dv, p)
            if not rng:
                continue
            if is_range(rng):
                # 范围版本：优先用已声明的固定版本
                fv = fixed.get((dg, da))
                if fv and not range_contains(rng, fv):
                    fv = None
                if fv is None:
                    pending.append((dg, da, rng, p))
                    continue
                dv = fv
            else:
                dv = rng
                fixed.setdefault((dg, da), dv)
            specs.append((dg, da, dv, p))
        for dg, da, dv, pp in specs:
            walk(dg, da, dv, pp)

    for g, a, v in ROOTS:
        walk(g, a, v)

    # 第二轮：范围版本依赖，用后出现的固定版本回溯解析
    for _ in range(3):
        rest = []
        for dg, da, rng, pp in pending:
            fv = fixed.get((dg, da))
            if fv and range_contains(rng, fv):
                walk(dg, da, fv, pp)
            else:
                rest.append((dg, da, rng, pp))
        if len(rest) == len(pending):
            break
        pending = rest

    ok = True
    for g, a, v in artifacts:
        dest = jars / f"{a}-{v}.jar"
        if dest.exists() and dest.stat().st_size > 0:
            continue
        if args.check:
            print(f"[deps] missing: {dest.name}")
            ok = False
            continue
        if fetch_jar(g, a, v, dest):
            print(f"[deps] downloaded: {dest.name} ({dest.stat().st_size // 1024} KB)")
        else:
            print(f"[deps] FAILED: {g}:{a}:{v}")
            ok = False

    if not ok:
        print(f"[deps] 依赖不完整；根坐标: {ROOTS}")
        return 1

    paths = [str((jars / f"{a}-{v}.jar").resolve()) for g, a, v in artifacts]
    cp_file.write_text(os.pathsep.join(paths), encoding="utf-8")
    print(f"[deps] OK: {len(paths)} jars -> {cp_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
