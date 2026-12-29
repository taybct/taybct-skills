#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""业务模块盘点、以 business 为模板新建业务模块（cloud）/ 新建非启动子模块（single）、按大类拆分需求规格。

子命令：
  list    盘点后端项目现有模块（区分默认通用 business/run、已有业务模块、框架内置模块）
  ensure  确保指定业务模块存在：已存在则幂等复用，不存在则按 business（cloud）或框架子模块模板（single）创建并注册
  split   根据 module-plan.json（或 spec.tables[].module）把 spec.json / seed.json 按大类拆分成每模块一组，
          解析或创建各组目标模块，输出可直接驱动 gen_backend.py / gen_frontend.py / menu_sql.py / restart_services.py 的执行清单

设计要点（均已对照 Spring TayBct 源码核实）：
- cloud 新建模块以本项目现有 module-business 为模板，只复制启动类、*ModuleConfig 与根目录 yml，绝不复制模板的业务
  Controller/domain/Mapper XML，避免把 business 里已有代码和 MyBatis statement 重复带进新模块。
- cloud 新模块端口必须同时满足：不与其他模块 yml 中的 server/dubbo/qos 端口冲突，且当前宿主机可绑定；
  保持模板三端口关系（dev/prod: s, s+20000, s+30000；test: s+10000, s+40000, s+50000）。
- single 新建业务子模块固定放在 modules 容器目录下与 module-system 同级（目录命名跟随兄弟 module-system），不建 @SpringBootApplication，
  组件由 mica-auto 生成的 AutoConfiguration.imports 装配（gen_backend.py 也会补写该清单兜底）；Mapper 包必须命中 RunApplication 的
  @MapperScan，不覆盖则自动补入通配项并备份原启动类。
- 前缀与网关配置检查（ensure_module 对新建/复用模块统一执行，gen_backend.py 生成时亦执行）：
  - cloud 每生成模块检查网关模块路由配置与 knife4j OpenAPI 聚合配置（spring.cloud.gateway.*.routes 与 discover.service-config）：
    已有路由沿用其真实 Path 外部前缀，缺失则补齐 StripPrefix=1 路由与 service-config 项（自动算 order、移出 excluded-services），
    并只读检查 Nacos nacos-config.zip 的 gateway.yml 是否覆盖 routes/knife4j（覆盖缺失时给警告与补丁片段）；网关配置改动后重启需带 --restart-gateway。
  - single 每生成模块检查 run/src/main/resources/application-taybct.yml 中 taybct.serve.*.context-path 请求前缀配置：已有条目保留原值，
    缺失补建（默认 /module-<key>/，与 cloud 外部前缀一致）；gen_backend.py 会把该外部前缀写入新 Controller 类级 @RequestMapping，
    使 single 前端 modulePath、Controller 映射与 sys_permission.url_perm 三者一致。run 默认模块保持 /v1 无前缀并做只读检查。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import socket
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(SCRIPT_DIR))

from common import CACHE_ROOT, detect_scaffold  # noqa: E402
from prepare_database import load_seed_map  # noqa: E402

FRAMEWORK_SHORT_SLUGS = {"system", "scheduling", "lf", "online-doc", "auth", "gateway"}
DEFAULT_UNASSIGNED = {"cloud": "business", "single": "run"}
GENERIC_SPEC_STEMS = {"spec", "model", "tables", "table"}


# ---------------------------------------------------------------------------
# 基础命名与 YAML 缩进解析工具
# ---------------------------------------------------------------------------

def normalize_short_slug(raw: str) -> str:
    s = (raw or "").strip().lower().replace("_", "-").replace(" ", "-")
    if s.startswith("module-"):
        s = s[len("module-"):]
    if not s:
        raise ValueError("模块标识 moduleKey 不能为空")
    s = re.sub(r"-+", "-", s).strip("-")
    if not re.match(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", s):
        raise ValueError(f"模块标识 {raw!r} 非法：规范后为 {s!r}，要求以小写字母开头、仅含小写字母/数字/连字符（如 erp、order-mgmt）")
    return s


def pascal_case(slug: str) -> str:
    parts = [p for p in slug.split("-") if p]
    out = "".join(p[:1].upper() + p[1:] for p in parts)
    return out if out and out[0].isalpha() else "M" + out


def pkg_segment(slug: str) -> str:
    seg = re.sub(r"[^a-z0-9]", "", slug.lower())
    return seg if seg and seg[0].isalpha() else "m" + seg


def module_key_from_dir(dir_name: str) -> str:
    m = re.search(r"module-([a-z0-9-]+)$", dir_name)
    if m:
        return m.group(1).strip("-")
    return re.sub(r"[^a-z0-9-]", "", dir_name.lower()) or dir_name.lower()


def yaml_mapping_lines(lines: list[str]) -> dict[tuple, tuple[int, str, str]]:
    """构建 (key路径) -> (行号, 缩进字符串, 值文本) 映射（仅处理普通 key: value 映射，忽略列表项）。"""
    found: dict[tuple, tuple[int, str, str]] = {}
    stack: list[tuple[int, str]] = []
    for idx, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#") or line.lstrip().startswith("-"):
            continue
        m = re.match(r"^(\s*)([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not m:
            continue
        indent_s, key, val = m.group(1), m.group(2), m.group(3)
        indent = len(indent_s.replace("\t", "    "))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        found[tuple(k for _, k in stack)] = (idx, indent_s, val.strip())
    return found


def yaml_get(text: str, path: tuple[str, ...] | list[str], default=None):
    found = yaml_mapping_lines(text.splitlines())
    entry = found.get(tuple(path))
    if not entry:
        return default
    val = entry[2]
    if " #" in val:
        val = val.split(" #", 1)[0].strip()
    val = val.strip("'\"")
    return val if val != "" else default


def yaml_set(text: str, path: tuple[str, ...] | list[str], value_str: str) -> str:
    lines = text.splitlines()
    found = yaml_mapping_lines(lines)
    entry = found.get(tuple(path))
    if entry:
        idx, indent_s, old_val = entry
        comment = ""
        raw_line = lines[idx]
        # 保留行尾 # 注释（引号内的 # 不处理，端口/名称等无引号#）
        m_c = re.search(r"\s+#.*$", raw_line)
        if m_c and old_val not in ("",) and m_c.start() > raw_line.find(":"):
            comment = m_c.group(0)
        lines[idx] = f"{indent_s}{path[-1]}: {value_str}{comment}"
        return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    # 键不存在：在父节末尾插入；父节不存在则在文件末尾补建
    parent = tuple(path[:-1])
    if parent in found:
        p_idx, p_indent, _ = found[parent]
        last = p_idx
        p_ind_len = len(p_indent)
        for j in range(p_idx + 1, len(lines)):
            ln = lines[j]
            if not ln.strip() or ln.lstrip().startswith("#"):
                continue
            cur_ind = len(ln) - len(ln.lstrip(" "))
            if cur_ind <= p_ind_len:
                break
            last = j
        new_indent = p_indent + "  "
        lines.insert(last + 1, f"{new_indent}{path[-1]}: {value_str}")
        return "\n".join(lines) + "\n"
    new_lines = [f"{k}:" if i < len(parent) else f"{path[-1]}: {value_str}" for i, k in enumerate(path)]
    return text.rstrip("\n") + "\n\n" + "\n".join(new_lines) + "\n"


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def backup_file(src: Path, work_dir: Path, tag: str = "") -> str:
    work_dir = Path(work_dir) if work_dir else (CACHE_ROOT / "work" / "module-backup")
    bdir = work_dir / "backup" / datetime.now().strftime("%Y%m%d%H%M%S")
    bdir.mkdir(parents=True, exist_ok=True)
    dest = bdir / (f"{tag}-" if tag else "") / src.name
    # 同一秒多次备份同一文件时自动加序号，避免互相覆盖丢失原始备份
    if dest.exists() and dest.read_bytes() != src.read_bytes():
        idx = 2
        while True:
            cand = bdir / f"{tag}-{idx}-" / src.name if tag else bdir / f"bak-{idx}" / src.name
            if not cand.exists():
                dest = cand
                break
            idx += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return str(dest)


def mapping_block_bounds(lines: list[str], key_idx: int, key_indent_len: int) -> tuple[int, str, int]:
    """返回 (block_end_exclusive, child_indent, last_content_idx)。

    - block_end_exclusive：遇到下一个非空、非注释且缩进 <= key_indent_len 的行（或文件末尾）时截止。
    - last_content_idx：块内最后一个非空、非注释内容行行号（没有子内容时为 key_idx 自身），
      在其后一行插入新子块可以避免切断归属下一段的注释。
    """
    end = len(lines)
    last_content = key_idx
    child_indent = ""
    for j in range(key_idx + 1, len(lines)):
        ln = lines[j]
        stripped = ln.strip()
        cur_ind = len(ln) - len(ln.lstrip(" "))
        if not stripped:
            continue
        if stripped.startswith("#"):
            if cur_ind <= key_indent_len:
                # 顶层/同级注释视为块外注释，停止扩展
                end = j
                break
            continue
        if cur_ind <= key_indent_len:
            end = j
            break
        if not child_indent:
            child_indent = ln[:cur_ind]
        last_content = j
    if not child_indent:
        child_indent = " " * key_indent_len + "  "
    return end, child_indent, last_content


def insert_block_under_key(text: str, parent_path: tuple[str, ...], block_body: str, ensure_parents: bool = True) -> str:
    """在指定映射键块末尾插入多行块（block_body 以顶格/相对缩进书写，自动对齐子键缩进）。

    ensure_parents=True 时若父级链中某些中间映射键不存在，会逐级补齐（绝不产生重复顶层键）。
    """
    if ensure_parents:
        text = ensure_yaml_mapping_chain(text, parent_path)
    lines = text.splitlines()
    found = yaml_mapping_lines(lines)
    entry = found.get(tuple(parent_path))
    if entry is None:
        # 兜底：直接在文件末尾追加父链与块
        parent_lines: list[str] = []
        for i, k in enumerate(parent_path):
            indent = "  " * i
            if i == len(parent_path) - 1:
                parent_lines.append(f"{indent}{k}:")
            else:
                parent_lines.append(f"{indent}{k}:")
        out = "\n".join(lines).rstrip("\n") + "\n\n" + "\n".join(parent_lines) + "\n"
        return insert_block_under_key(out, parent_path, block_body, ensure_parents=False)
    p_idx, p_indent, _ = entry
    _end, child_indent, last_content = mapping_block_bounds(lines, p_idx, len(p_indent))
    body_lines = []
    for raw in block_body.splitlines():
        body_lines.append((child_indent + raw) if raw.strip() else "")
    new_lines = lines[: last_content + 1] + body_lines + lines[last_content + 1:]
    trailing_nl = "\n" if text.endswith("\n") else "\n"
    return "\n".join(new_lines) + trailing_nl


def ensure_yaml_mapping_chain(text: str, path: tuple[str, ...]) -> str:
    """确保 path 上每一级都是映射键存在（不处理值），逐级补齐缺失的中间键。"""
    lines = text.splitlines()
    for depth in range(1, len(path) + 1):
        prefix = tuple(path[:depth])
        lines = text.splitlines()
        if yaml_mapping_lines(lines).get(prefix):
            continue
        if depth == 1:
            out = text.rstrip("\n") + f"\n\n{prefix[-1]}:\n"
            text = out
            continue
        parent = tuple(path[: depth - 1])
        p_entry = yaml_mapping_lines(lines).get(parent)
        if not p_entry:
            text = ensure_yaml_mapping_chain(text, parent)
            lines = text.splitlines()
            p_entry = yaml_mapping_lines(lines).get(parent)
        if not p_entry:
            continue
        p_idx, p_indent, _ = p_entry
        _end, child_indent, last_content = mapping_block_bounds(lines, p_idx, len(p_indent))
        new_line = f"{child_indent}{prefix[-1]}:"
        text = "\n".join(lines[: last_content + 1] + [new_line] + lines[last_content + 1:]) + "\n"
    return text



# ---------------------------------------------------------------------------
# Maven / Gradle 结构解析与幂等编辑（保留原文件注释与排版）
# ---------------------------------------------------------------------------

def strip_parent_block(pom_text: str) -> tuple[str, int]:
    m = re.search(r"<parent>.*?</parent>", pom_text, flags=re.S)
    if not m:
        return pom_text, 0
    return pom_text[:m.start()] + " " * (m.end() - m.start()) + pom_text[m.end():], m.end()


def pom_artifact_id(pom_text: str) -> str:
    no_parent, _ = strip_parent_block(pom_text)
    m = re.search(r"<artifactId>\s*([^<\s]+)\s*</artifactId>", no_parent)
    return m.group(1) if m else ""


def pom_parent_coords(pom_text: str) -> dict[str, str]:
    m = re.search(r"<parent>(.*?)</parent>", pom_text, flags=re.S)
    if not m:
        return {}
    b = m.group(1)
    def pick(tag: str) -> str:
        mm = re.search(rf"<{tag}>\s*([^<]+?)\s*</{tag}>", b)
        return mm.group(1) if mm else ""
    return {"groupId": pick("groupId"), "artifactId": pick("artifactId"), "version": pick("version")}


def pom_group_version(pom_text: str) -> tuple[str, str]:
    no_parent, _ = strip_parent_block(pom_text)
    gm = re.search(r"<groupId>\s*([^<\s]+)\s*</groupId>", no_parent)
    vm = re.search(r"<version>\s*([^<\s]+)\s*</version>", no_parent)
    pc = pom_parent_coords(pom_text)
    return (gm.group(1) if gm else pc.get("groupId", "")), (vm.group(1) if vm else pc.get("version", ""))


def pom_replace_module_identity(pom_text: str, new_artifact_id: str, new_description: str) -> str:
    no_parent, end_pos = strip_parent_block(pom_text)
    # 直接在原文位置替换 parent 之后的第一个 artifactId（模块自身）
    tail = pom_text[end_pos:]
    am = re.search(r"<artifactId>\s*[^<\s]+\s*</artifactId>", tail)
    if am:
        s, e = end_pos + am.start(), end_pos + am.end()
        pom_text = pom_text[:s] + f"<artifactId>{new_artifact_id}</artifactId>" + pom_text[e:]
        tail = pom_text[end_pos:]
    dm = re.search(r"<description>.*?</description>", tail, flags=re.S)
    if dm:
        s, e = end_pos + dm.start(), end_pos + dm.end()
        pom_text = pom_text[:s] + f"<description>{xml_escape(new_description)}</description>" + pom_text[e:]
    return pom_text


def xml_escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pom_list_modules(pom_text: str) -> list[str]:
    m = re.search(r"<modules>(.*?)</modules>", pom_text, flags=re.S)
    if not m:
        return []
    return re.findall(r"<module>\s*([^<]+?)\s*</module>", m.group(1))


def pom_add_module(pom_path: Path, module_rel_name: str) -> bool:
    text = read_text(pom_path)
    if module_rel_name in pom_list_modules(text):
        return False
    m = re.search(r"<modules>.*?</modules>", text, flags=re.S)
    item = f"<module>{module_rel_name}</module>"
    if m:
        block = m.group(0)
        items = list(re.finditer(r"\n(\s*)<module>", block))
        indent = items[-1].group(1) if items else "        "
        close_m = re.search(r"\n(\s*)</modules>", block)
        close_indent = close_m.group(1) if close_m else "    "
        new_block = block[: block.rfind("</modules>")].rstrip("\n") + f"\n{indent}{item}\n{close_indent}</modules>"
        text = text[: m.start()] + new_block + text[m.end():]
    else:
        text = text.replace("</project>", f"    <modules>\n        {item}\n    </modules>\n\n</project>")
    pom_path.write_text(text, encoding="utf-8")
    return True


def pom_add_run_dependency(run_pom_path: Path, group_id: str, artifact_id: str, version: str = "${project.version}") -> bool:
    text = read_text(run_pom_path)
    deps_m = re.search(r"<dependencies>(.*?)</dependencies>", text, flags=re.S)
    if deps_m and re.search(rf"<artifactId>\s*{re.escape(artifact_id)}\s*</artifactId>", deps_m.group(1)):
        return False
    dep_block = (
        f"<dependency>\n"
        f"                <groupId>{group_id}</groupId>\n"
        f"                <artifactId>{artifact_id}</artifactId>\n"
        f"                <version>{version}</version>\n"
        f"            </dependency>"
    )
    if deps_m:
        inner = deps_m.group(1).rstrip()
        new_inner = inner + f"\n\n            <!--{artifact_id}（code-maker 业务子模块）-->\n            {dep_block}\n        "
        text = text[: deps_m.start(1)] + new_inner + text[deps_m.end(1):]
    else:
        text = text.replace("</project>", f"    <dependencies>\n        {dep_block}\n    </dependencies>\n\n</project>")
    run_pom_path.write_text(text, encoding="utf-8")
    return True


def gradle_path_of(module_dir: Path, project_root: Path) -> str:
    rel = module_dir.resolve().relative_to(project_root.resolve()).as_posix()
    return ":" + rel.replace("/", ":")


def gradle_add_include(settings_path: Path, module_dir: Path, project_root: Path) -> bool:
    if not settings_path.is_file():
        return False
    text = read_text(settings_path)
    gp = gradle_path_of(module_dir, project_root)
    if re.search(rf"include\s*['\"]{re.escape(gp)}['\"]", text):
        return False
    lines = text.splitlines()
    last_inc = -1
    for i, l in enumerate(lines):
        if re.match(r"^\s*include\b", l):
            last_inc = i
    line = f"include '{gp}'"
    if last_inc >= 0:
        lines.insert(last_inc + 1, line)
    else:
        lines.append(line)
    settings_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def gradle_add_project_dep(run_build_gradle: Path, module_dir: Path, project_root: Path) -> bool:
    if not run_build_gradle.is_file():
        return False
    text = read_text(run_build_gradle)
    gp = gradle_path_of(module_dir, project_root)
    if f"project('{gp}')" in text or f'project("{gp}")' in text:
        return False
    dep_line = f"    api project('{gp}')"
    # 插入到 dependencies { ... } 块的末尾右花括号前（用花括号配对定位）
    m = re.search(r"dependencies\s*\{", text)
    if m:
        depth = 1
        idx = m.end()
        while idx < len(text) and depth > 0:
            ch = text[idx]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            idx += 1
        close_idx = idx - 1
        before = text[:close_idx].rstrip("\n")
        text = before + f"\n\n{dep_line}\n" + text[close_idx:]
    else:
        text = text.rstrip("\n") + f"\n\ndependencies {{\n{dep_line}\n}}\n"
    run_build_gradle.write_text(text, encoding="utf-8")
    return True


# ---------------------------------------------------------------------------
# 包扫描与 MapperScan 工具
# ---------------------------------------------------------------------------

def java_package(text: str) -> str:
    m = re.search(r"^package\s+([\w.]+)\s*;", text, flags=re.M)
    return m.group(1) if m else ""


def find_run_application(project_root: Path) -> Path | None:
    run_dir = project_root / "run"
    if not run_dir.is_dir():
        return None
    for p in sorted((run_dir / "src" / "main" / "java").rglob("RunApplication.java")):
        return p
    for p in sorted((run_dir / "src" / "main" / "java").rglob("*Application.java")):
        if "@SpringBootApplication" in read_text(p):
            return p
    return None


def infer_single_submodule_base_package(project_root: Path, module_dir: Path) -> str:
    bp = detect_module_base_package(module_dir)
    if bp:
        return bp
    run_app = find_run_application(project_root)
    if not run_app:
        raise RuntimeError(f"无法推导 single 子模块基础包：未找到 {project_root}/run 下的 RunApplication")
    run_pkg = java_package(read_text(run_app))
    parent = run_pkg[: -len(".single")] if run_pkg.endswith(".single") else run_pkg
    short = module_key_from_dir(module_dir.name)
    return f"{parent}.module.{pkg_segment(short)}"


def write_auto_configuration_imports(module: Path, java_files: list[Path]) -> str:
    """非启动 jar 子模块兜底写入 Spring Boot 3 AutoConfiguration.imports（含 Controller 与 ServiceImpl）。

    与 mica-auto 编译期自动生成结果方向一致，保证即使某构建链路未启用 mica-auto，Controller/Service 也能被装配。
    """
    if module_application(module) is not None:
        return ""
    res_dir = module / "src" / "main" / "resources" / "META-INF" / "spring"
    res_dir.mkdir(parents=True, exist_ok=True)
    imp_file = res_dir / "org.springframework.boot.autoconfigure.AutoConfiguration.imports"
    existing: list[str] = []
    if imp_file.is_file():
        for ln in read_text(imp_file).splitlines():
            s = ln.strip().rstrip(",")
            if s and not s.startswith("#") and s not in existing:
                existing.append(s)
    added: list[str] = []
    for jf in java_files:
        p = Path(jf)
        if not p.is_file() or p.suffix != ".java" or p.name == "package-info.java":
            continue
        txt = read_text(p)
        if ("@RestController" not in txt) and ("@Service" not in txt) and ("@Component" not in txt):
            continue
        pkg = java_package(txt)
        if pkg:
            fqcn = f"{pkg}.{p.stem}"
            if fqcn not in existing and fqcn not in added:
                added.append(fqcn)
    all_entries = existing + added
    imp_file.write_text(("# Spring Boot 自动装配配置（由 spring-taybct-code-maker 生成并合并）\n" + "\n".join(all_entries) + "\n"), encoding="utf-8")
    return str(imp_file.resolve())


def module_application(module_dir: Path) -> Path | None:
    jroot = module_dir / "src" / "main" / "java"
    if not jroot.is_dir():
        return None
    apps = sorted(jroot.rglob("*Application.java"))
    for a in apps:
        if "@SpringBootApplication" in read_text(a):
            return a
    return apps[0] if apps else None


def mapper_scan_patterns(app_text: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(r"@MapperScan\s*(\([^)]*\))?", app_text, flags=re.S):
        args = m.group(1) or ""
        out.extend(re.findall(r'"([^"]+)"', args))
    return out


def ant_pkg_matches(pattern: str, target_pkg: str) -> bool:
    regex = re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^.]*")
    return re.fullmatch(regex, target_pkg) is not None


def ensure_mapper_scan_covers(run_app: Path, required_mapper_pkg: str, work_dir: Path) -> tuple[bool, bool, str]:
    text = read_text(run_app)
    patterns = mapper_scan_patterns(text)
    if any(ant_pkg_matches(p, required_mapper_pkg) for p in patterns):
        return True, False, f"现有 @MapperScan {patterns} 已覆盖 {required_mapper_pkg}"
    m = re.search(r"@MapperScan\s*(\([^)]*\))?", text, flags=re.S)
    backup_file(run_app, work_dir, "RunApplication")
    if m and m.group(1):
        quoted = re.findall(r'"([^"]+)"', m.group(1))
        arr_literal = "{" + ", ".join('"' + q + '"' for q in quoted + [required_mapper_pkg]) + "}"
        text = text[: m.start()] + "@MapperScan(" + arr_literal + ")" + text[m.end():]
    else:
        text = text.replace("@SpringBootApplication", '@SpringBootApplication\n@MapperScan("' + required_mapper_pkg + '")', 1)
    if "import org.mybatis.spring.annotation.MapperScan;" not in text:
        pkg_decl = re.search(r"^package\s+[\w.]+\s*;\s*$", text, flags=re.M)
        if pkg_decl:
            pos = pkg_decl.end()
            text = text[:pos] + "\n\nimport org.mybatis.spring.annotation.MapperScan;" + text[pos:]
    run_app.write_text(text, encoding="utf-8")
    return True, True, f"已向 RunApplication 的 @MapperScan 追加 {required_mapper_pkg}"


# ---------------------------------------------------------------------------
# 模块目录与端口发现
# ---------------------------------------------------------------------------

def find_modules_containers(project_root: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(project_root.iterdir()):
        if not p.is_dir() or p.name.startswith("."):
            continue
        if p.name == "modules" or p.name.endswith("-modules"):
            has_mod_sub = any(sub.is_dir() and "module-" in sub.name for sub in p.iterdir())
            if p.name.endswith("-modules") and not has_mod_sub:
                if not (p / "pom.xml").is_file():
                    continue
            out.append(p)
    return out


def find_cloud_modules_container(project_root: Path) -> Path:
    cands = []
    for d in find_modules_containers(project_root):
        if d.name == "spring-taybct-modules" or list(d.glob("*-module-system")) or list(d.glob("*-module-business")):
            cands.append(d)
    if not cands:
        # 兜底：根 pom <modules> 中包含模块聚合 pom 的目录
        root_pom = project_root / "pom.xml"
        if root_pom.is_file():
            for rel in pom_list_modules(read_text(root_pom)):
                p = project_root / rel
                if p.is_dir() and p.name.endswith("-modules"):
                    return p
        raise RuntimeError(f"未在 {project_root} 下找到 cloud 模块聚合目录（如 spring-taybct-modules / *-modules）")
    # 优先含 module-system 的目录
    for c in cands:
        if list(c.glob("*-module-system")):
            return c
    return cands[0]


def find_single_modules_container(project_root: Path) -> Path:
    """定位 single 业务模块聚合目录（module-system 所在的 modules / *-modules 目录）。

    铁律：single 新建业务子模块必须与 module-system 同级。优先返回直接包含 module-system 子目录
    （字面 module-system 或 <前缀>-module-system）的容器目录。
    """
    containers = find_modules_containers(project_root)
    exact_children = [d for d in containers if (d / "module-system").is_dir()]
    if exact_children:
        return exact_children[0]
    prefixed_children = [d for d in containers if any(p.is_dir() for p in d.glob("*-module-system"))]
    if prefixed_children:
        # 多个候选时优先目录名就叫 modules 的
        prefixed_children.sort(key=lambda d: (0 if d.name == "modules" else 1, str(d)))
        return prefixed_children[0]
    cands = []
    for d in containers:
        if list(d.glob("*-module-lf")) or list(d.glob("*-module-scheduling")):
            cands.append(d)
    if cands:
        return cands[0]
    # 标准默认目录名：存在 *-modules 命名风格时用 <前缀>-modules，否则 modules
    root_pom = project_root / "pom.xml"
    root_artifact = pom_artifact_id(read_text(root_pom)) if root_pom.is_file() else ""
    m = re.match(r"^(.*)-(?:api|common|auth)$", root_artifact)
    if root_artifact and root_artifact.startswith("spring-taybct"):
        d = project_root / "modules"
    elif m and m.group(1):
        d = project_root / f"{m.group(1)}-modules"
    else:
        d = project_root / "modules"
    return d


# ---------------------------------------------------------------------------
# 请求前缀配置检查：single application-taybct.yml (taybct.serve) / cloud 网关路由与 knife4j OpenAPI
# ---------------------------------------------------------------------------

def normalize_external_prefix(prefix: str) -> str:
    p = (prefix or "").strip().rstrip("/")
    if p in ("", "/"):
        return ""
    if not p.startswith("/"):
        p = "/" + p
    return re.sub(r"/+", "/", p)


def normalize_context_path(prefix: str) -> str:
    """context-path 规范为带首尾斜杠形式（如 '/module-erp/'），根路径为 '/'。"""
    ep = normalize_external_prefix(prefix)
    return f"{ep}/" if ep else "/"


def default_single_context_path(short_slug: str) -> str:
    """single 非 run 业务模块默认 context-path。

    默认 '/module-<slug>/'，与 cloud 网关默认外部前缀 /module-<slug> 一致，
    遵循框架 ServeConstants 注释里“同一个前端兼容单体与网关”的设计初衷。
    """
    if short_slug in ("run", "default"):
        return "/"
    return f"/module-{normalize_short_slug(short_slug)}/"


def find_single_application_taybct(project_root: Path) -> Path | None:
    run_res = project_root / "run" / "src" / "main" / "resources"
    exact = run_res / "application-taybct.yml"
    if exact.is_file():
        return exact
    for f in sorted(run_res.glob("application-taybct*.yml")) if run_res.is_dir() else []:
        if f.is_file() and not re.search(r"application-taybct-(dev|prod|test)\.yml$", f.name):
            return f
    hits = [p for p in project_root.glob("*/src/main/resources/application-taybct.yml") if p.is_file()]
    return sorted(hits)[0] if hits else None


def read_taybct_serve_entries(yml_text: str) -> dict[str, dict[str, str]]:
    """读取 application-taybct.yml 中 taybct.serve.<key>.{context-path,service-id} 映射。"""
    lines = yml_text.splitlines()
    found = yaml_mapping_lines(lines)
    serve_entry = found.get(("taybct", "serve"))
    if not serve_entry:
        return {}
    s_idx, s_indent, _ = serve_entry
    _end, _ci, _lc = mapping_block_bounds(lines, s_idx, len(s_indent))
    s_ind_len = len(s_indent)
    child_indent = ""
    result: dict[str, dict[str, str]] = {}
    for j in range(s_idx + 1, _end):
        ln = lines[j]
        stripped = ln.strip()
        if not stripped or stripped.startswith("-"):
            continue
        cur_ind = len(ln) - len(ln.lstrip(" "))
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", stripped)
        if not m:
            continue
        if not child_indent and cur_ind > s_ind_len:
            child_indent = ln[:cur_ind]
        if child_indent and ln.startswith(child_indent) and cur_ind == len(child_indent):
            key = m.group(1)
            sub_start = j
            # 找该 serve 子项范围
            sub_end = _end
            for k2 in range(j + 1, _end):
                l2 = lines[k2]
                if l2.strip() and not l2.strip().startswith("#") and (len(l2) - len(l2.lstrip(" "))) <= len(child_indent):
                    sub_end = k2
                    break
            sub_txt = "\n".join(lines[sub_start:sub_end])
            result[key] = {
                "context-path": str(yaml_get(sub_txt, (key, "context-path"), "") or ""),
                "service-id": str(yaml_get(sub_txt, (key, "service-id"), "") or ""),
            }
    return result


def match_serve_entry_for_module(serve_map: dict[str, dict[str, str]], short_slug: str,
                                 module_dir_name: str, artifact_id: str = "") -> tuple[str, dict[str, str]] | None:
    for sk, info in serve_map.items():
        if info.get("service-id") and info["service-id"] in (module_dir_name, artifact_id, f"module-{short_slug}"):
            return sk, info
    want_key = f"taybct-{short_slug}" if not short_slug.startswith("taybct-") else short_slug
    if want_key in serve_map:
        return want_key, serve_map[want_key]
    return None


def ensure_single_module_prefix(project_root: Path, short_slug: str, module_dir_name: str,
                                artifact_id: str = "", default_context_path: str = "",
                                work_dir: Path | None = None, create: bool = True,
                                dry_run: bool = False) -> dict:
    """检查并确保 single application-taybct.yml 中该模块的 taybct.serve 请求前缀配置存在。

    幂等：已有匹配条目（按 service-id 或 serveKey）时保留原 context-path 不覆盖，只读返回；
    缺失时补写 context-path（保留 YAML 注释与缩进，写前自动备份到 work_dir/backup/）。
    """
    project_root = Path(project_root).resolve()
    yml_path = find_single_application_taybct(project_root)
    warnings: list[str] = []
    if yml_path is None:
        ext = normalize_external_prefix(default_context_path or default_single_context_path(short_slug))
        warnings.append("未找到 run/src/main/resources/application-taybct.yml，无法检查 taybct.serve 请求前缀配置，请人工确认模块请求前缀。")
        return {
            "checked": False, "changed": False, "ymlFile": "", "serveKey": "",
            "contextPath": (ext + "/" if ext else "/") if ext else "/", "externalPrefix": ext,
            "servePrefixes": {}, "warnings": warnings,
        }
    txt = read_text(yml_path)
    serve_map = read_taybct_serve_entries(txt)
    matched = match_serve_entry_for_module(serve_map, short_slug, module_dir_name, artifact_id)
    default_ctx = default_context_path or default_single_context_path(short_slug)
    default_ctx = normalize_context_path(default_ctx)
    changed = False
    new_txt = txt

    if matched:
        serve_key, info = matched
        ctx_val = info.get("context-path") or ""
        if not ctx_val.strip():
            ctx_val = default_ctx
            if not dry_run:
                new_txt = yaml_set(txt, ("taybct", "serve", serve_key, "context-path"), f'"{ctx_val}"')
                # yaml_set 不支持跨缺失父级写嵌套键时（已存在 serve_key 则可用），若未生效走块插入兜底
                if yaml_get(new_txt, ("taybct", "serve", serve_key, "context-path")) != ctx_val:
                    new_txt = insert_block_under_key(txt, ("taybct", "serve", serve_key), f'context-path: "{ctx_val}"\n')
                changed = True
    else:
        serve_key = f"taybct-{short_slug}" if not short_slug.startswith("taybct-") else short_slug
        ctx_val = default_ctx
        if create and not dry_run:
            block = f'{serve_key}:\n  context-path: "{ctx_val}"\n'
            new_txt = insert_block_under_key(txt, ("taybct", "serve"), block)
            changed = True

    if changed:
        backup_file(yml_path, work_dir or (CACHE_ROOT / "work" / "module-ensure"), "application-taybct")
        yml_path.write_text(new_txt, encoding="utf-8")
        serve_map = read_taybct_serve_entries(new_txt)

    ext_prefix = normalize_external_prefix(ctx_val)
    return {
        "checked": True, "changed": changed, "createdEntry": not matched and changed,
        "ymlFile": str(yml_path.resolve()), "serveKey": serve_key,
        "contextPath": ctx_val, "externalPrefix": ext_prefix,
        "servePrefixes": {k: v.get("context-path", "") for k, v in serve_map.items()},
        "warnings": warnings,
    }


def find_cloud_gateway_yml_files(project_root: Path) -> list[Path]:
    gw_dirs = [d for d in sorted(project_root.iterdir()) if d.is_dir() and d.name.endswith("-gateway") and not d.name.startswith(".")]
    if not gw_dirs:
        gw_dirs = [d for d in sorted(project_root.iterdir()) if d.is_dir() and d.name == "gateway"]
    out: list[Path] = []
    for d in gw_dirs:
        res = d / "src" / "main" / "resources"
        if not res.is_dir():
            continue
        app_yml = res / "application.yml"
        if app_yml.is_file():
            out.append(app_yml)
        for extra in sorted(res.glob("application*.yml")):
            if extra != app_yml and extra.name in ("application.yaml", "application-dev.yml", "application-test.yml", "application-prod.yml"):
                t = read_text(extra)
                if yaml_mapping_lines(t.splitlines()) and ("routes" in t or "knife4j" in t):
                    out.append(extra)
        if not out:
            for extra in (res / "application.yaml", res / "bootstrap.yml"):
                if extra.is_file():
                    out.append(extra)
    return out


def parse_gateway_routes(yml_text: str) -> tuple[list[dict], tuple[str, ...] | None]:
    """解析网关 yml 中 spring.cloud.gateway.*.routes 列表，返回 (路由项列表, routes 键路径)。"""
    lines = yml_text.splitlines()
    found = yaml_mapping_lines(lines)
    routes_paths = [p for p in found if p[-1] == "routes" and p[:3] == ("spring", "cloud", "gateway")]
    if not routes_paths:
        routes_paths = [p for p in found if p[-1] == "routes"]
    if not routes_paths:
        return [], None
    r_path = sorted(routes_paths, key=lambda p: (len(p) != 6, len(p)))[0]
    r_idx, r_indent, _ = found[r_path]
    _end, _ci, _lc = mapping_block_bounds(lines, r_idx, len(r_indent))
    r_ind_len = len(r_indent)
    item_indent = ""
    item_starts: list[int] = []
    for j in range(r_idx + 1, _end):
        ln = lines[j]
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        cur_ind = len(ln) - len(ln.lstrip(" "))
        if s.startswith("- ") or s == "-":
            if not item_indent:
                item_indent = ln[:cur_ind]
            if cur_ind == len(item_indent):
                item_starts.append(j)
    items: list[dict] = []
    for idx, st in enumerate(item_starts):
        block_limit = item_starts[idx + 1] if idx + 1 < len(item_starts) else _end
        last_content = st
        for k in range(st, block_limit):
            ln = lines[k]
            if ln.strip() and not ln.strip().startswith("#"):
                last_content = k
        chunk = "\n".join(lines[st: last_content + 1])
        # 从 chunk 中提取 key: value（忽略行首 '-'）
        def grab(key: str) -> str:
            m = re.search(rf"^[^\n]*\b{re.escape(key)}\s*:\s*([^\n#]+)", chunk, flags=re.M)
            return m.group(1).strip().strip("'\"") if m else ""
        pm = re.search(r"Path=\s*([^,\n]+)", chunk)
        path_pred = pm.group(1).strip() if pm else ""
        rid = grab("id")
        uri = grab("uri")
        items.append({
            "id": rid, "uri": uri, "path": path_pred,
            "hasStripPrefix": bool(re.search(r"StripPrefix=", chunk)),
            "start_idx": st, "content_end_idx": last_content,
        })
    return items, r_path


def external_prefix_from_path_predicate(path_pred: str) -> str:
    p = (path_pred or "").strip()
    p = re.sub(r"/?\*+$", "", p)  # /module-erp/** -> /module-erp
    return normalize_external_prefix(p)


def _insert_route_block_into_yml(yml_text: str, route_block: str, anchor_id: str = "module-business") -> str:
    lines = yml_text.splitlines()
    items, r_path = parse_gateway_routes(yml_text)
    if r_path is None:
        # 网关文件尚未声明 routes：在 spring.cloud.gateway.server.webflux 或 spring.cloud.gateway 下补建 routes
        found = yaml_mapping_lines(lines)
        target_parent = None
        for cand in (("spring", "cloud", "gateway", "server", "webflux"), ("spring", "cloud", "gateway")):
            if cand in found:
                target_parent = cand
                break
        if target_parent is None:
            target_parent = ("spring", "cloud", "gateway", "server", "webflux")
        return insert_block_under_key(yml_text, target_parent, "routes:\n" + route_block, ensure_parents=True)
    r_idx, r_indent, _ = yaml_mapping_lines(lines)[r_path]
    if items:
        chosen = next((it for it in items if it["id"] == anchor_id), None) or items[-1]
        pos = chosen["content_end_idx"] + 1
        item_indent = lines[chosen["start_idx"]][: len(lines[chosen["start_idx"]]) - len(lines[chosen["start_idx"]].lstrip(" "))]
    else:
        _end, child_indent, last_content = mapping_block_bounds(lines, r_idx, len(r_indent))
        pos = last_content + 1
        item_indent = child_indent
    formatted = [item_indent + raw if raw.strip() else "" for raw in route_block.splitlines()]
    return "\n".join(lines[:pos] + formatted + lines[pos:]) + "\n"


def ensure_cloud_gateway_config(project_root: Path, service_name: str, title: str,
                                desired_route_prefix: str = "", work_dir: Path | None = None,
                                dry_run: bool = False) -> dict:
    """检查（并幂等补齐）cloud 网关模块的路由配置与 knife4j OpenAPI 聚合配置。

    - 路由：已有 id==service_name 或 uri==lb://service_name 的路由时复用其 Path 外部前缀（不改用户前缀）；
      缺失时插入带 StripPrefix=1 的显式路由（优先插在 module-business 路由旁，否则插在 routes 列表末尾）。
    - OpenAPI：knife4j.gateway.discover.service-config 下缺少 <service_name> 时按现有最大 order+1 补齐
      group-name 与 context-path: /；若被误加进 excluded-services 则移除。
    """
    project_root = Path(project_root).resolve()
    warnings: list[str] = []
    gw_files = find_cloud_gateway_yml_files(project_root)
    result: dict = {
        "checked": True, "gatewayFound": bool(gw_files), "gatewayFiles": [str(p.resolve()) for p in gw_files],
        "gatewayChanged": False, "routePrefixUsed": normalize_external_prefix(desired_route_prefix) or f"/{service_name}",
        "route": {}, "openApi": {}, "warnings": warnings,
    }
    if not gw_files:
        warnings.append(f"未找到网关模块 application.yml（项目根 {project_root} 下 *-gateway/src/main/resources），请人工检查 {service_name} 的路由与 knife4j OpenAPI 配置。")
        result["route"] = {"checked": False, "reason": "gateway yml not found"}
        result["openApi"] = {"checked": False, "reason": "gateway yml not found"}
        return result

    main_file = next((p for p in gw_files if p.name == "application.yml"), gw_files[0])
    # 1) 路由检查（在声明了 routes 的文件中找；都没有则在主文件补建）
    route_candidates = [p for p in gw_files if parse_gateway_routes(read_text(p))[1] is not None]
    route_file = route_candidates[0] if route_candidates else main_file
    r_txt = read_text(route_file)
    r_items, r_path = parse_gateway_routes(r_txt)
    r_match = next((it for it in r_items if it["id"] == service_name or it["uri"] == f"lb://{service_name}"), None)
    route_changed = False
    if r_match:
        ext_pref = external_prefix_from_path_predicate(r_match["path"]) if r_match["path"] else normalize_external_prefix(desired_route_prefix) or f"/{service_name}"
        has_sp = r_match["hasStripPrefix"]
        result["route"] = {
            "checked": True, "status": "exists", "existed": True, "changed": False,
            "id": r_match["id"], "uri": r_match["uri"], "path": r_match["path"],
            "stripPrefix": has_sp, "externalPrefix": ext_pref, "file": str(route_file.resolve()),
        }
        result["routePrefixUsed"] = ext_pref
        if r_match["path"] and not has_sp and ext_pref:
            warnings.append(f"网关路由 {r_match['id']} 的 Path={r_match['path']} 未配置 StripPrefix=1；若模块 Controller 不带 {ext_pref} 前缀映射，请检查转发路径。")
    else:
        ext_pref = normalize_external_prefix(desired_route_prefix) or f"/{service_name}"
        path_pattern = f"{ext_pref}/**" if ext_pref else "/**"
        route_block = (
            f"# {title}（code-maker 业务模块）\n"
            f"- id: {service_name}\n"
            f"  uri: lb://{service_name}\n"
            f"  predicates:\n"
            f"    - Path={path_pattern}\n"
            f"  filters:\n"
            f"    - StripPrefix=1\n"
        )
        new_r_txt = _insert_route_block_into_yml(r_txt, route_block)
        route_changed = (new_r_txt != r_txt)
        route_file_txt_after = new_r_txt
        r_txt = new_r_txt
        result["route"] = {
            "checked": True, "status": "added" if route_changed else "exists",
            "existed": False, "changed": route_changed, "path": path_pattern,
            "stripPrefix": True, "externalPrefix": ext_pref, "file": str(route_file.resolve()),
        }
        result["routePrefixUsed"] = ext_pref

    # 2) OpenAPI (knife4j) 检查
    oa_candidates = [p for p in gw_files if any(kp[:1] == ("knife4j",) and kp[-1] == "service-config" for kp in yaml_mapping_lines(read_text(p).splitlines()))]
    oa_file = oa_candidates[0] if oa_candidates else main_file
    o_txt = read_text(oa_file)
    # 若路由刚改过且同一文件，先把路由改动合并进内存文本，避免覆盖
    if route_file.resolve() == oa_file.resolve() and route_changed:
        o_txt = route_file_txt_after
    oa_lines = o_txt.splitlines()
    o_found = yaml_mapping_lines(oa_lines)
    sc_paths = [p for p in o_found if p[:1] == ("knife4j",) and p[-1] == "service-config"]
    oa_changed = False
    openapi_info: dict = {"checked": True}
    if sc_paths:
        sc_path = sorted(sc_paths, key=len)[0]
        sc_idx, sc_indent, _ = o_found[sc_path]
        _end, child_indent, last_content = mapping_block_bounds(oa_lines, sc_idx, len(sc_indent))
        # 扫描 service-config 子项
        sub_indent = ""
        child_keys: list[tuple[str, int, int]] = []  # (key, start, last_content)
        for j in range(sc_idx + 1, _end):
            ln = oa_lines[j]
            s = ln.strip()
            if not s or s.startswith("-"):
                continue
            cur_ind = len(ln) - len(ln.lstrip(" "))
            m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", s)
            if not m:
                continue
            if not sub_indent and cur_ind > len(sc_indent):
                sub_indent = ln[:cur_ind]
            if sub_indent and cur_ind == len(sub_indent) and ln.startswith(sub_indent):
                child_keys.append((m.group(1), j, j))
        child_map: dict[str, int] = {}
        max_order = 0
        for idx_c, (ck, st, _e) in enumerate(child_keys):
            nxt = child_keys[idx_c + 1][1] if idx_c + 1 < len(child_keys) else (_end)
            lc = st
            for k2 in range(st, nxt):
                if oa_lines[k2].strip() and not oa_lines[k2].strip().startswith("#"):
                    lc = k2
            child_map[ck] = st
            chunk = "\n".join(oa_lines[st: lc + 1])
            om = re.search(r"^\s*order\s*:\s*(\d+)", chunk, flags=re.M)
            if om:
                max_order = max(max_order, int(om.group(1)))
        new_order = max_order + 1 if max_order else max(len(child_keys) + 1, 10)

        # 检查 excluded-services 是否误排了新模块
        removed_from_excluded = False
        exc_paths = [p for p in o_found if p[:1] == ("knife4j",) and p[-1] == "excluded-services"]
        working_lines = o_txt.splitlines()
        for ep in exc_paths:
            e_idx, e_indent, _ = yaml_mapping_lines(working_lines)[ep]
            e_end, _eci, _elc = mapping_block_bounds(working_lines, e_idx, len(e_indent))
            to_del = []
            for j in range(e_idx + 1, e_end):
                if working_lines[j].strip() in (f"- {service_name}", f"- '{service_name}'", f'- "{service_name}"'):
                    to_del.append(j)
            for j in reversed(to_del):
                del working_lines[j]
                removed_from_excluded = True
        if removed_from_excluded:
            o_txt = "\n".join(working_lines) + "\n"
            oa_changed = True
            o_found = yaml_mapping_lines(o_txt.splitlines())
            sc_idx, sc_indent, _ = o_found[sc_path]

        if service_name in child_map and not removed_from_excluded:
            sc_lines = o_txt.splitlines()
            c_st = child_map[service_name]
            c_end = len(sc_lines)
            for k2 in range(c_st + 1, len(sc_lines)):
                l2 = sc_lines[k2]
                if l2.strip() and not l2.strip().startswith("#") and (len(l2) - len(l2.lstrip(" "))) <= len(sub_indent):
                    c_end = k2
                    break
            sub_chunk = "\n".join(sc_lines[c_st:c_end])
            has_gn = bool(re.search(r"^\s*group-name\s*:\s*\S", sub_chunk, flags=re.M))
            openapi_info.update({"status": "exists", "existed": True, "changed": False, "groupNamePresent": has_gn})
            if not has_gn and not dry_run:
                o_txt = yaml_set(o_txt, (*sc_path, service_name, "group-name"), f'"{title.replace(chr(34), "")}"')
                oa_changed = True
                openapi_info["changed"] = True
        else:
            if service_name not in child_map:
                safe_title = title.replace('"', "'")
                entry_block = (
                    f"{service_name}:\n"
                    f"  # 排序\n"
                    f"  order: {new_order}\n"
                    f"  # 前端显示名称\n"
                    f'  group-name: "{safe_title}"\n'
                    f"  # 重新指定basePath，一般在OpenAPI3规范中需要\n"
                    f"  context-path: /\n"
                )
                # 直接插入到 service-config 子块末尾（重新计算当前 o_txt 的边界）
                cur_lines = o_txt.splitlines()
                cur_sc = yaml_mapping_lines(cur_lines)[sc_path]
                _e2, cur_child_ind, cur_last = mapping_block_bounds(cur_lines, cur_sc[0], len(cur_sc[1]))
                ind_use = cur_child_ind
                block_lines = [(ind_use + raw) if raw.strip() else "" for raw in entry_block.splitlines()]
                cur_lines = cur_lines[: cur_last + 1] + block_lines + cur_lines[cur_last + 1:]
                o_txt = "\n".join(cur_lines) + "\n"
                oa_changed = True
                openapi_info.update({"status": "added", "existed": False, "changed": True, "order": new_order})
            else:
                # 刚因为移除 excluded 重算时 service_name 不在 child_map（已加过），检查确认
                cur_lines = o_txt.splitlines()
                o_found2 = yaml_mapping_lines(cur_lines)
                openapi_info.update({"status": "exists", "existed": service_name in {p[-1] for p in o_found2 if p[:-1] == sc_path}, "changed": False})
        openapi_info["enabled"] = yaml_get(o_txt, ("knife4j", "gateway", "enabled"), True)
        openapi_info["strategy"] = yaml_get(o_txt, ("knife4j", "gateway", "strategy"), "discover")
        openapi_info["file"] = str(oa_file.resolve())
        if openapi_info.get("enabled") in (False, "false"):
            warnings.append("网关 knife4j.gateway.enabled 为 false，文档聚合未开启，请确认是否需要开启。")
    else:
        openapi_info.update({
            "status": "missing-service-config", "configured": False,
            "file": str(oa_file.resolve()),
        })
        snippet = (
            f"knife4j:\n  gateway:\n    enabled: true\n    strategy: discover\n    discover:\n      enabled: true\n      version: openapi3\n      service-config:\n"
            f"        {service_name}:\n          order: 99\n          group-name: \"{title.replace(chr(34), '')}\"\n          context-path: /\n"
        )
        openapi_info["suggestedSnippet"] = snippet
        if work_dir:
            wd = Path(work_dir)
            wd.mkdir(parents=True, exist_ok=True)
            (wd / f"{service_name}-openapi-snippet.yml").write_text(snippet, encoding="utf-8")
        warnings.append(f"网关 {oa_file.name} 未找到 knife4j.gateway.*.service-config（可能 knife4j 配置在 Nacos gateway.yml 或策略非 discover），已生成建议片段，请确认 {service_name} 的 OpenAPI 聚合配置。")
    result["openApi"] = openapi_info

    # 合并写回改动文件（路由文件与 OpenAPI 文件可能不同）
    per_file: dict[Path, tuple[str, bool]] = {route_file.resolve(): (r_txt, route_changed)}
    if route_file.resolve() == oa_file.resolve():
        per_file[route_file.resolve()] = (o_txt, route_changed or oa_changed)
    else:
        per_file[oa_file.resolve()] = (o_txt, oa_changed)
    gw_changed_any = False
    changed_files: list[str] = []
    for fp, (new_t, is_ch) in per_file.items():
        if is_ch and not dry_run:
            orig_t = read_text(fp)
            if orig_t != new_t:
                if not gw_changed_any:
                    backup_file(fp, work_dir or (CACHE_ROOT / "work" / "module-ensure"), "gateway")
                fp.write_text(new_t, encoding="utf-8")
                gw_changed_any = True
                changed_files.append(str(fp))
    result["gatewayChanged"] = gw_changed_any
    result["changedFiles"] = changed_files

    # 3) 只读检查 Nacos 配置包是否覆盖了路由或 knife4j（Spring 高优先级 list 会整体覆盖本地 list）
    nacos_overrides = check_nacos_gateway_overrides(project_root, service_name)
    if nacos_overrides:
        result["nacosOverrides"] = nacos_overrides
        warnings.extend(nacos_overrides.get("warnings") or [])
        if work_dir and (nacos_overrides.get("suggestedRouteYaml") or nacos_overrides.get("suggestedKnife4jYaml")):
            wd = Path(work_dir)
            wd.mkdir(parents=True, exist_ok=True)
            patch_doc = "# 检测到 Nacos 中存在覆盖本地网关的 routes/knife4j 配置，请将以下片段合入 Nacos 对应命名空间与分组的 gateway.yml 后发布\n"
            patch_doc += (nacos_overrides.get("suggestedRouteYaml") or "") + "\n" + (nacos_overrides.get("suggestedKnife4jYaml") or "")
            (wd / f"{service_name}-nacos-gateway-patch.yml").write_text(patch_doc, encoding="utf-8")
    return result


def check_nacos_gateway_overrides(project_root: Path, service_name: str) -> dict | None:
    """只读检查 _ini/nacos/nacos-config.zip 内的 gateway.yml 是否覆盖了 routes 列表或 knife4j。"""
    import zipfile
    zip_path = project_root / "_ini" / "nacos" / "nacos-config.zip"
    if not zip_path.is_file():
        return None
    warnings: list[str] = []
    has_routes_override = False
    has_knife4j_override = False
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if not name.endswith("/gateway.yml") and name != "gateway.yml":
                    continue
                txt = zf.read(name).decode("utf-8", errors="replace")
                clean_lines = [ln for ln in txt.splitlines() if not ln.lstrip().startswith("#")]
                clean_txt = "\n".join(clean_lines)
                _items, rp = parse_gateway_routes(clean_txt)
                if rp is not None and (not _items or not any(it["id"] == service_name or it["uri"] == f"lb://{service_name}" for it in _items)):
                    has_routes_override = True
                found = yaml_mapping_lines(clean_lines)
                if any(p[:2] == ("knife4j", "gateway") for p in found):
                    if not any(p[:2] == ("knife4j", "gateway") and p[-2] == "service-config" and p[-1] == service_name for p in found):
                        has_knife4j_override = True
    except Exception as e:  # noqa: BLE001
        return {"warnings": [f"读取 nacos-config.zip 检查网关覆盖配置失败: {e}"]}
    if not has_routes_override and not has_knife4j_override:
        return None
    if has_routes_override:
        warnings.append(f"Nacos 配置包 nacos-config.zip 的 gateway.yml 中存在 routes 列表且未包含 {service_name}（运行时高优先级列表会整体覆盖本地 application.yml 的 routes），需将新模块路由同步发布到 Nacos 对应分组的 gateway.yml。")
    if has_knife4j_override:
        warnings.append(f"Nacos 配置包 gateway.yml 中覆盖了 knife4j.gateway 配置但未包含 {service_name} 的服务文档项，需同步发布到 Nacos gateway.yml。")
    return {
        "routesOverrideMissing": has_routes_override,
        "knife4jOverrideMissing": has_knife4j_override,
        "suggestedRouteYaml": (
            f"spring:\n  cloud:\n    gateway:\n      server:\n        webflux:\n          routes:\n            - id: {service_name}\n              uri: lb://{service_name}\n              predicates:\n                - Path=/{service_name}/**\n              filters:\n                - StripPrefix=1\n"
        ) if has_routes_override else "",
        "suggestedKnife4jYaml": "",
        "warnings": warnings,
    }


def module_ports_from_yml(module_dir: Path) -> tuple[int, int, int]:
    res = module_dir / "src" / "main" / "resources"
    sp, dp, qp = 0, 0, 0
    for name in ("application-dev.yml", "application.yml"):
        f = res / name
        if f.is_file():
            t = read_text(f)
            try:
                sp = int(yaml_get(t, ("server", "port"), 0) or 0)
            except ValueError:
                pass
            try:
                dp = int(yaml_get(t, ("dubbo", "protocol", "port"), 0) or 0)
                qp = int(yaml_get(t, ("dubbo", "application", "qos-port"), 0) or 0)
            except ValueError:
                pass
            if sp:
                break
    return sp, dp, qp


def collect_used_ports(project_root: Path) -> set[int]:
    used: set[int] = set()
    for yml in project_root.rglob("application*.yml"):
        if any(part in ("target", "build", "node_modules", ".git") for part in yml.parts):
            continue
        txt = read_text(yml)
        found = yaml_mapping_lines(txt.splitlines())
        for kpath, (_idx, _ind, val) in found.items():
            if kpath[-1] in ("port", "qos-port") and val.isdigit():
                used.add(int(val))
    for props in project_root.rglob("application*.properties"):
        if any(part in ("target", "build", "node_modules", ".git") for part in props.parts):
            continue
        for m in re.finditer(r"port\s*=\s*(\d+)", read_text(props)):
            used.add(int(m.group(1)))
    return used


def port_bindable(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0 if os_is_windows() else 1)
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def os_is_windows() -> bool:
    return sys.platform.startswith("win")


def allocate_module_ports(project_root: Path, template_dir: Path) -> dict[str, dict[str, int]]:
    used = collect_used_ports(project_root)
    t_sp, _, _ = module_ports_from_yml(template_dir)
    base = max(t_sp or 8106, 8106) + 1
    candidate = base
    while True:
        dev_set = [candidate, candidate + 20000, candidate + 30000]
        test_set = [candidate + 10000, candidate + 40000, candidate + 50000]
        six = dev_set + test_set
        if len(set(six)) == 6 and not (set(six) & used) and all(port_bindable(p) for p in six):
            return {
                "dev": {"server": dev_set[0], "dubbo": dev_set[1], "qos": dev_set[2]},
                "prod": {"server": dev_set[0], "dubbo": dev_set[1], "qos": dev_set[2]},
                "test": {"server": test_set[0], "dubbo": test_set[1], "qos": test_set[2]},
            }
        candidate += 1


def detect_module_base_package(module_dir: Path, fallback: str = "") -> str:
    jroot = module_dir / "src" / "main" / "java"
    if not jroot.is_dir():
        return fallback
    # 1) 优先从 controller/domain/service 包推导业务根包
    for sub in ("controller", "domain", "service"):
        for f in sorted(jroot.rglob(f"{sub}/*.java")):
            pkg = java_package(read_text(f))
            if pkg.endswith("." + sub):
                return pkg[: -(len(sub) + 1)]
    # 2) 启动类
    app = module_application(module_dir)
    if app is not None:
        pkg = java_package(read_text(app))
        if pkg:
            return pkg
    # 3) 其它类（排除 config/auto 包）
    for f in sorted(jroot.rglob("*.java")):
        pkg = java_package(read_text(f))
        if pkg and not pkg.endswith((".config", ".auto")):
            return pkg
    return fallback


# ---------------------------------------------------------------------------
# 模块盘点
# ---------------------------------------------------------------------------

def list_modules(project_root: Path, scaffold: str = "") -> dict:
    project_root = Path(project_root).resolve()
    scaffold = scaffold or detect_scaffold(project_root) or "cloud"
    modules: list[dict] = []
    if scaffold == "cloud":
        try:
            container = find_cloud_modules_container(project_root)
        except RuntimeError:
            container = project_root / "spring-taybct-modules"
        parent_pom = container / "pom.xml"
        parent_modules = pom_list_modules(read_text(parent_pom)) if parent_pom.is_file() else []
        settings = project_root / "settings.gradle"
        settings_txt = read_text(settings) if settings.is_file() else ""
        # 读取网关显式路由的 serviceName/id -> 外部 Path 前缀映射（例如 module-system 外部前缀是 /system 而非 /module-system）
        gw_route_map: dict[str, str] = {}
        gw_files = find_cloud_gateway_yml_files(project_root)
        gw_app = next((p for p in gw_files if p.name == "application.yml"), gw_files[0]) if gw_files else None
        if gw_app:
            r_items, _rp = parse_gateway_routes(read_text(gw_app))
            for it in r_items:
                ep = external_prefix_from_path_predicate(it["path"]) if it["path"] else ""
                if it["uri"].startswith("lb://"):
                    gw_route_map[it["uri"][5:]] = ep
                if it["id"]:
                    gw_route_map.setdefault(it["id"], ep)
        for sub in sorted(container.iterdir()):
            if not sub.is_dir() or not ((sub / "pom.xml").is_file() or (sub / "build.gradle").is_file() or (sub / "src").is_dir()):
                continue
            art = pom_artifact_id(read_text(sub / "pom.xml")) if (sub / "pom.xml").is_file() else sub.name
            res = sub / "src" / "main" / "resources"
            app_yml = res / "application.yml"
            service_name = yaml_get(read_text(app_yml), ("spring", "application", "name"), "") if app_yml.is_file() else ""
            title = yaml_get(read_text(app_yml), ("springdoc", "info", "title"), "") if app_yml.is_file() else ""
            desc = art
            if (sub / "pom.xml").is_file():
                dm = re.search(r"<description>(.*?)</description>", read_text(sub / "pom.xml"), flags=re.S)
                if dm:
                    desc = dm.group(1).strip()
            sp, dp, qp = module_ports_from_yml(sub)
            base_pkg = detect_module_base_package(sub)
            app = module_application(sub)
            short = module_key_from_dir(sub.name)
            is_fw = short in FRAMEWORK_SHORT_SLUGS
            is_biz = (short == "business") or (not is_fw and app is not None)
            eff_svc = service_name or art
            mp = gw_route_map.get(eff_svc, "/" + eff_svc) if gw_route_map else "/" + eff_svc
            modules.append({
                "moduleKey": short,
                "dirName": sub.name,
                "path": str(sub.resolve()),
                "artifactId": art,
                "serviceName": eff_svc,
                "modulePath": mp,
                "urlPrefix": mp,
                "title": title or desc,
                "basePackage": base_pkg,
                "isBootApp": app is not None,
                "isFrameworkModule": is_fw,
                "isBusinessModule": is_biz,
                "port": sp, "dubboPort": dp, "qosPort": qp,
                "registeredInMaven": sub.name in parent_modules,
                "registeredInGradle": bool(settings_txt and (sub.name in settings_txt)),
            })
        default_mod = next((m for m in modules if m["moduleKey"] == "business"), None)
        return {
            "ok": True, "scaffold": "cloud", "projectRoot": str(project_root),
            "modulesContainer": str(container), "defaultModule": default_mod,
            "modules": modules,
            "businessModules": [m for m in modules if m["isBusinessModule"]],
        }

    # single
    run_dir = project_root / "run"
    run_app = find_run_application(project_root)
    run_pkg = java_package(read_text(run_app)) if run_app else ""
    run_base_parent = run_pkg[: -len(".single")] if run_pkg.endswith(".single") else run_pkg
    mapper_pats = mapper_scan_patterns(read_text(run_app)) if run_app else []
    modules.append({
        "moduleKey": "run",
        "dirName": "run",
        "path": str(run_dir.resolve()),
        "artifactId": pom_artifact_id(read_text(run_dir / "pom.xml")) if (run_dir / "pom.xml").is_file() else "run",
        "serviceName": "",
        "modulePath": "",
        "title": "启动模块 run",
        "basePackage": run_pkg,
        "isBootApp": True,
        "isFrameworkModule": False,
        "isBusinessModule": True,
        "port": 9102,
        "registeredInRunPom": True,
    })
    try:
        container = find_single_modules_container(project_root)
    except Exception:
        container = project_root / "modules"
    taybct_yml = find_single_application_taybct(project_root)
    serve_map = read_taybct_serve_entries(read_text(taybct_yml)) if taybct_yml else {}
    if container.is_dir():
        for sub in sorted(container.iterdir()):
            if not sub.is_dir() or not ((sub / "pom.xml").is_file() or (sub / "build.gradle").is_file()):
                continue
            short = module_key_from_dir(sub.name)
            is_fw = short in FRAMEWORK_SHORT_SLUGS
            art = pom_artifact_id(read_text(sub / "pom.xml")) if (sub / "pom.xml").is_file() else sub.name
            bp = detect_module_base_package(sub, f"{run_base_parent}.module.{pkg_segment(short)}")
            run_pom_txt = read_text(run_dir / "pom.xml") if (run_dir / "pom.xml").is_file() else ""
            run_bg_txt = read_text(run_dir / "build.gradle") if (run_dir / "build.gradle").is_file() else ""
            m_srv = match_serve_entry_for_module(serve_map, short, sub.name, art)
            serve_key = m_srv[0] if m_srv else ""
            ctx_path = (m_srv[1].get("context-path") or "") if m_srv else ""
            mp = normalize_external_prefix(ctx_path) if ctx_path else ""
            modules.append({
                "moduleKey": short,
                "dirName": sub.name,
                "path": str(sub.resolve()),
                "artifactId": art,
                "serviceName": "",
                "modulePath": mp,
                "urlPrefix": mp,
                "contextPath": ctx_path,
                "serveKey": serve_key,
                "title": short,
                "basePackage": bp,
                "isBootApp": module_application(sub) is not None,
                "isFrameworkModule": is_fw,
                "isBusinessModule": not is_fw,
                "port": 9102,
                "registeredInRunPom": art in run_pom_txt,
                "registeredInRunGradle": (sub.name in run_bg_txt),
            })
    default_mod = next((m for m in modules if m["moduleKey"] == "run"), None)
    return {
        "ok": True, "scaffold": "single", "projectRoot": str(project_root),
        "modulesContainer": str(container), "defaultModule": default_mod,
        "runApplication": str(run_app) if run_app else "", "runBasePackage": run_pkg,
        "mapperScanPatterns": mapper_pats,
        "modules": modules,
        "businessModules": [m for m in modules if m["isBusinessModule"]],
    }


# ---------------------------------------------------------------------------
# 以模板新建 / 复用模块
# ---------------------------------------------------------------------------

def derive_artifact_and_dir(template_dir_name: str, template_artifact: str, short_slug: str) -> tuple[str, str]:
    """根据模板目录名/artifactId 命名风格推导新模块的目录名与 artifactId。"""
    # 优先把末尾的 module-<xxx> 替换为 module-<short_slug>
    def repl_suffix(name: str) -> str:
        m2 = re.search(r"module-[a-z0-9-]+$", name)
        if m2:
            return name[: m2.start()] + f"module-{short_slug}"
        return name + f"-module-{short_slug}"

    new_dir = repl_suffix(template_dir_name)
    new_art = repl_suffix(template_artifact) if template_artifact else new_dir
    return new_dir, new_art


def find_existing_module_match(inventory: dict, short_slug: str, service_name_hint: str = "") -> dict | None:
    target_service = f"module-{short_slug}"
    for m in inventory["modules"]:
        if m["moduleKey"] == short_slug:
            return m
        if m.get("serviceName") == target_service or m.get("artifactId", "").endswith(f"module-{short_slug}"):
            return m
        if m["dirName"].endswith(f"module-{short_slug}"):
            return m
    if service_name_hint:
        for m in inventory["modules"]:
            if m.get("serviceName") == service_name_hint:
                return m
    return None


def scaffold_cloud_module(project_root: Path, short_slug: str, title: str, template_dir: Path, work_dir: Path, dry_run: bool) -> dict:
    modules_container = template_dir.parent.resolve()
    tpl_pom_txt = read_text(template_dir / "pom.xml") if (template_dir / "pom.xml").is_file() else ""
    tpl_art = pom_artifact_id(tpl_pom_txt) or template_dir.name
    dir_name, art_id = derive_artifact_and_dir(template_dir.name, tpl_art, short_slug)
    target = modules_container / dir_name

    # 基础包：替换模板基础包最后一段（通常 ...module.business -> ...module.<pkgSeg>）
    tpl_base_pkg = detect_module_base_package(template_dir)
    if not tpl_base_pkg:
        raise RuntimeError(f"无法从模板模块 {template_dir} 识别基础包名")
    parent_pkg = tpl_base_pkg.rsplit(".", 1)[0] if "." in tpl_base_pkg else tpl_base_pkg
    base_pkg = f"{parent_pkg}.{pkg_segment(short_slug)}"
    cls_pascal = pascal_case(short_slug)
    new_app_cls = f"{cls_pascal}Application"
    new_cfg_cls = f"{cls_pascal}ModuleConfig"

    service_name = f"module-{short_slug}"
    ports = allocate_module_ports(project_root, template_dir)
    warnings: list[str] = []

    if dry_run:
        return {
            "moduleDir": str(target.resolve()), "moduleDirName": dir_name, "artifactId": art_id,
            "serviceName": service_name, "basePackage": base_pkg, "port": ports["dev"]["server"],
            "dubboPort": ports["dev"]["dubbo"], "qosPort": ports["dev"]["qos"], "templateModule": str(template_dir),
            "modulePath": "/" + service_name, "urlPrefix": "/" + service_name,
        }

    if target.exists() and (target / "src" / "main" / "java").is_dir() and any((target / "src" / "main" / "java").rglob("*.java")):
        raise RuntimeError(f"目标新模块目录已存在非空 Java 代码但未识别为可复用模块: {target}（为避免覆盖请指定 --existing-module 或换个 moduleKey）")
    (target / "src" / "main" / "java").mkdir(parents=True, exist_ok=True)
    (target / "src" / "main" / "resources" / "mapper").mkdir(parents=True, exist_ok=True)

    # 1) 构建文件（不复制 target/build/.idea）
    for build_name in ("pom.xml", "build.gradle"):
        src_f = template_dir / build_name
        if src_f.is_file():
            txt = read_text(src_f)
            if build_name == "pom.xml":
                txt = pom_replace_module_identity(txt, art_id, f"{title}业务模块")
            else:
                txt = re.sub(r"description\s*=\s*([\"']).*?\1", f'description = "{title}业务模块"', txt, count=1)
            (target / build_name).write_text(txt, encoding="utf-8")

    # 2) 根目录 yml/properties（绝不复制 mapper/ 等子目录或模板业务 Mapper XML）
    tpl_res = template_dir / "src" / "main" / "resources"
    tgt_res = target / "src" / "main" / "resources"
    if tpl_res.is_dir():
        for f in tpl_res.iterdir():
            if f.is_file() and f.suffix.lower() in (".yml", ".yaml", ".properties"):
                (tgt_res / f.name).write_text(read_text(f), encoding="utf-8")

    # 3) 启动类与 *ModuleConfig（替换类名与包名，保留 @TayBctCloudConfig/@MapperScan/注解与依赖引用）
    java_root_tpl = template_dir / "src" / "main" / "java"
    tpl_app = module_application(template_dir)
    copied_java: list[str] = []
    if tpl_app:
        txt = read_text(tpl_app)
        old_app_name = tpl_app.stem
        new_pkg_for_app = base_pkg
        txt = re.sub(r"^package\s+[\w.]+\s*;", f"package {new_pkg_for_app};", txt, count=1, flags=re.M)
        txt = re.sub(rf"\b{re.escape(old_app_name)}\b", new_app_cls, txt)
        # 若模板 @MapperScan 未覆盖新包 mapper，则追加新包 mapper
        if not any(ant_pkg_matches(p, f"{base_pkg}.mapper") for p in mapper_scan_patterns(txt)):
            pats = mapper_scan_patterns(txt)
            arr_literal = "{" + ", ".join('"' + p + '"' for p in pats + [base_pkg + ".mapper"]) + "}"
            txt = re.sub(r"@MapperScan\s*(\([^)]*\))?", lambda _m: "@MapperScan(" + arr_literal + ")", txt, count=1)
        out_p = target / "src" / "main" / "java" / Path(*base_pkg.split(".")) / f"{new_app_cls}.java"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(txt, encoding="utf-8")
        copied_java.append(str(out_p))

    # config 目录下带 @Configuration / @AutoConfiguration 的 *Config.java
    for cfg_src in sorted(java_root_tpl.rglob("*Config.java")) if java_root_tpl.is_dir() else []:
        if "config" not in cfg_src.parent.name.lower():
            continue
        txt = read_text(cfg_src)
        if "@Configuration" not in txt and "@AutoConfiguration" not in txt:
            continue
        old_cfg_name = cfg_src.stem
        # BusinessModuleConfig -> <New>ModuleConfig；其它 Config 保留类名
        new_cfg_name = new_cfg_cls if old_cfg_name == "BusinessModuleConfig" else old_cfg_name
        tpl_base_rel = Path(*tpl_base_pkg.split("."))
        try:
            rel_to_base = cfg_src.parent.relative_to(java_root_tpl / tpl_base_rel)
            rel_sub = "" if str(rel_to_base) == "." else rel_to_base.as_posix().replace("/", ".")
        except ValueError:
            rel_sub = "config"
        cfg_pkg = f"{base_pkg}.{rel_sub}" if rel_sub else base_pkg
        txt = re.sub(r"^package\s+[\w.]+\s*;", f"package {cfg_pkg};", txt, count=1, flags=re.M)
        txt = re.sub(rf"\b{re.escape(old_cfg_name)}\b", new_cfg_name, txt)
        out_p = target / "src" / "main" / "java" / Path(*cfg_pkg.split(".")) / f"{new_cfg_name}.java"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(txt, encoding="utf-8")
        copied_java.append(str(out_p))

    # 4) 更新 application*.yml：应用名、swagger 标题、端口
    for yml_name in ("application.yml", "application-dev.yml", "application-prod.yml", "application-test.yml"):
        f = tgt_res / yml_name
        if not f.is_file():
            continue
        t = read_text(f)
        if yml_name == "application.yml":
            t = yaml_set(t, ("spring", "application", "name"), service_name)
            if yaml_get(t, ("springdoc", "info", "title")) is not None:
                t = yaml_set(t, ("springdoc", "info", "title"), f'"{title}"')
        else:
            prof = "test" if "-test" in yml_name else ("prod" if "-prod" in yml_name else "dev")
            pp = ports[prof]
            t = yaml_set(t, ("server", "port"), str(pp["server"]))
            if yaml_get(t, ("dubbo", "protocol", "port")) is not None:
                t = yaml_set(t, ("dubbo", "protocol", "port"), str(pp["dubbo"]))
            if yaml_get(t, ("dubbo", "application", "qos-port")) is not None:
                t = yaml_set(t, ("dubbo", "application", "qos-port"), str(pp["qos"]))
        f.write_text(t, encoding="utf-8")

    # 5) Maven / Gradle 注册
    reg: dict = {}
    parent_pom = modules_container / "pom.xml"
    if parent_pom.is_file():
        reg["parentPomModule"] = pom_add_module(parent_pom, dir_name)
    root_pom = project_root / "pom.xml"
    if root_pom.is_file():
        root_txt = read_text(root_pom)
        mods = pom_list_modules(root_txt)
        # 若根 pom 直接聚合叶子模块而非聚合目录，或连聚合目录都未声明，则同步补齐
        if dir_name in mods or (template_dir.name in mods and dir_name not in mods):
            reg["rootPomModule"] = pom_add_module(root_pom, f"{modules_container.name}/{dir_name}" if f"{modules_container.name}/{dir_name}" not in mods else dir_name)
    reg["settingsGradle"] = gradle_add_include(project_root / "settings.gradle", target, project_root)

    # 6) 网关路由与 OpenAPI（knife4j）检查（复用 ensure_cloud_gateway_config 统一幂等处理）
    gw_res = ensure_cloud_gateway_config(project_root, service_name, title, work_dir=work_dir)
    reg["gatewayRoute"] = bool(gw_res["route"].get("existed") or gw_res["route"].get("changed"))
    reg["gatewayCheck"] = gw_res
    warnings.extend(gw_res.get("warnings") or [])
    route_prefix_used = gw_res.get("routePrefixUsed") or f"/{service_name}"

    return {
        "moduleDir": str(target.resolve()), "moduleDirName": dir_name, "artifactId": art_id,
        "serviceName": service_name, "basePackage": base_pkg,
        "port": ports["dev"]["server"], "dubboPort": ports["dev"]["dubbo"], "qosPort": ports["dev"]["qos"],
        "modulePath": route_prefix_used, "urlPrefix": route_prefix_used,
        "templateModule": str(template_dir), "copiedJava": copied_java, "registrations": reg, "warnings": warnings,
        "gatewayChanged": bool(gw_res.get("gatewayChanged")),
    }


def add_gateway_route(project_root: Path, service_name: str, title: str, template_short_name: str = "module-business", work_dir: Path | None = None) -> bool:
    """兼容旧调用：等价于 ensure_cloud_gateway_config 的路由检查并确保已配置。"""
    res = ensure_cloud_gateway_config(project_root, service_name, title, work_dir=work_dir)
    return bool(res.get("route", {}).get("existed") or res.get("route", {}).get("changed"))


def scaffold_single_module(project_root: Path, short_slug: str, title: str, template_dir: Path | None, work_dir: Path, dry_run: bool) -> dict:
    container = find_single_modules_container(project_root)
    run_dir = project_root / "run"
    run_app = find_run_application(project_root)
    if not run_app:
        raise RuntimeError(f"single 工程未找到 run 启动类 RunApplication（{project_root}/run）")
    run_pkg = java_package(read_text(run_app))
    run_base_parent = run_pkg[: -len(".single")] if run_pkg.endswith(".single") else run_pkg
    base_pkg = f"{run_base_parent}.module.{pkg_segment(short_slug)}"

    # 模板选择：优先 module-scheduling / module-lf（非启动 jar 模块）
    if template_dir is None:
        for pat in ("*module-scheduling", "*module-lf", "*module-system"):
            cands = [d for d in sorted(container.glob(pat)) if d.is_dir() and (d / "pom.xml").is_file()]
            if cands:
                template_dir = cands[0]
                break
    tpl_dir_name = template_dir.name if template_dir else (container.name + "-module-scheduling")
    tpl_pom_txt = read_text(template_dir / "pom.xml") if (template_dir and (template_dir / "pom.xml").is_file()) else ""
    tpl_art = pom_artifact_id(tpl_pom_txt) or tpl_dir_name

    # 目录命名与层级严格对齐同容器下的 module-system 兄弟目录（放在 modules 下与 module-system 同级）：
    # 例如 modules/module-system -> modules/module-<slug>；spring-taybct-modules/spring-taybct-module-system -> .../spring-taybct-module-<slug>
    sys_dirs = sorted(
        [d for d in container.iterdir() if d.is_dir() and (d.name == "module-system" or re.search(r"-module-system$", d.name))],
        key=lambda d: (0 if d.name == "module-system" else 1, d.name),
    ) if container.is_dir() else []
    if sys_dirs:
        sys_pom = sys_dirs[0] / "pom.xml"
        sys_art = pom_artifact_id(read_text(sys_pom)) if sys_pom.is_file() else ""
        dir_name, art_id = derive_artifact_and_dir(sys_dirs[0].name, sys_art or sys_dirs[0].name, short_slug)
    else:
        dir_name, art_id = derive_artifact_and_dir(tpl_dir_name, tpl_art, short_slug)
    target = container / dir_name
    # 硬约束：新建模块父目录必须就是 module-system 所在的模块容器目录（绝不落在 run 下或项目根目录）
    assert target.parent.resolve() == container.resolve(), f"single 新模块必须位于 {container} 下，实际计算为 {target}"

    # groupId：优先取模板模块自身 groupId，否则取 modules 父 pom groupId
    tpl_gid, tpl_ver = pom_group_version(tpl_pom_txt) if tpl_pom_txt else ("", "")
    parent_pom_path = container / "pom.xml"
    if parent_pom_path.is_file() and not tpl_gid:
        tpl_gid, tpl_ver = pom_group_version(read_text(parent_pom_path))
    if not tpl_gid:
        root_pom_txt = read_text(project_root / "pom.xml") if (project_root / "pom.xml").is_file() else ""
        tpl_gid, tpl_ver = pom_group_version(root_pom_txt)

    if dry_run:
        preview_ctx = default_single_context_path(short_slug)
        preview_ext = normalize_external_prefix(preview_ctx)
        return {
            "moduleDir": str(target.resolve()), "moduleDirName": dir_name, "artifactId": art_id,
            "serviceName": "", "basePackage": base_pkg, "port": None, "dubboPort": None, "qosPort": None,
            "templateModule": str(template_dir) if template_dir else "",
            "contextPath": preview_ctx, "modulePath": preview_ext, "urlPrefix": preview_ext,
            "modulesDir": str(container.resolve()),
        }

    (target / "src" / "main" / "java" / Path(*base_pkg.split("."))).mkdir(parents=True, exist_ok=True)
    (target / "src" / "main" / "resources" / "mapper").mkdir(parents=True, exist_ok=True)

    if tpl_pom_txt:
        pom_txt = pom_replace_module_identity(tpl_pom_txt, art_id, f"{title}业务模块")
        # 保证存在公共 common 依赖（提供 easyexcel/swagger/mybatis 传递依赖）；模板来自同仓库本身已带 common 依赖
        (target / "pom.xml").write_text(pom_txt, encoding="utf-8")
    else:
        pc = pom_parent_coords(read_text(parent_pom_path)) if parent_pom_path.is_file() else {}
        gid = pc.get("groupId") or tpl_gid or "io.github.taybct"
        ver = pc.get("version") or tpl_ver or "1.0.0"
        parent_art = container.name
        (target / "pom.xml").write_text(
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<project xmlns="http://maven.apache.org/POM/4.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            f'xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">\n'
            f'    <parent>\n        <groupId>{gid}</groupId>\n        <artifactId>{parent_art}</artifactId>\n        <version>{ver}</version>\n    </parent>\n'
            f'    <modelVersion>4.0.0</modelVersion>\n    <artifactId>{art_id}</artifactId>\n    <packaging>jar</packaging>\n'
            f'    <description>{xml_escape(title)}业务模块</description>\n</project>\n', encoding="utf-8")

    if template_dir and (template_dir / "build.gradle").is_file():
        bg = read_text(template_dir / "build.gradle")
        bg = re.sub(r"description\s*=\s*([\"']).*?\1", f'description = "{title}业务模块"', bg, count=1)
        (target / "build.gradle").write_text(bg, encoding="utf-8")

    # 绝不复制模板 bootstrap.yml（含 spring.application.name 会污染单体主服务名）；
    # 若模块资源目录已有其它 yml 模板文件一律不复制，避免端口/数据源冲突。

    reg: dict = {}
    # 父聚合 pom（modules/pom.xml 或 <prefix>-modules/pom.xml）
    if parent_pom_path.is_file():
        reg["modulesPom"] = pom_add_module(parent_pom_path, dir_name)
    else:
        parent_pom_path.parent.mkdir(parents=True, exist_ok=True)
        root_pom_txt = read_text(project_root / "pom.xml")
        rp_parent = pom_parent_coords(root_pom_txt)
        # 若根 pom 自身就是聚合 pom（无 parent 或 root 为 spring-taybct-single），以 root 坐标为 parent 时需 version 匹配
        rg, rv = pom_group_version(root_pom_txt)
        (parent_pom_path).write_text(
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<project xmlns="http://maven.apache.org/POM/4.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            f'xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">\n'
            f'    <modelVersion>4.0.0</modelVersion>\n'
            f'    <groupId>{rg}</groupId>\n    <artifactId>{container.name}</artifactId>\n    <version>{rv}</version>\n'
            f'    <packaging>pom</packaging>\n    <modules>\n        <module>{dir_name}</module>\n    </modules>\n</project>\n', encoding="utf-8")
        reg["modulesPomCreated"] = True
        # 新父模块也加入 run 同级父聚合：根 pom <modules> 或直接父聚合（single 根 pom 聚合了各子模块目录）
        pom_add_module(project_root / "pom.xml", container.name) if (project_root / "pom.xml").is_file() else None

    # 确保根 pom <modules> 聚合了 modules 容器目录（已存在则为幂等空操作）
    root_pom_path = project_root / "pom.xml"
    if root_pom_path.is_file() and pom_list_modules(read_text(root_pom_path)):
        reg["rootPomModulesContainer"] = pom_add_module(root_pom_path, container.name)

    run_pom_path = run_dir / "pom.xml"
    if run_pom_path.is_file():
        reg["runPomDependency"] = pom_add_run_dependency(run_pom_path, tpl_gid or pom_group_version(read_text(run_pom_path))[0], art_id)
    reg["settingsGradle"] = gradle_add_include(project_root / "settings.gradle", target, project_root)
    reg["runBuildGradle"] = gradle_add_project_dep(run_dir / "build.gradle", target, project_root)

    mapper_ok, mapper_updated, mapper_msg = ensure_mapper_scan_covers(run_app, f"{base_pkg}.mapper", work_dir)
    reg["mapperScanUpdated"] = mapper_updated

    # 检查 application-taybct.yml 中关于请求前缀的配置（taybct.serve.<key>.context-path），缺失则补齐
    serve_res = ensure_single_module_prefix(project_root, short_slug, target.name, art_id, work_dir=work_dir, create=True)
    ext_prefix = serve_res["externalPrefix"]

    return {
        "moduleDir": str(target.resolve()), "moduleDirName": dir_name, "artifactId": art_id,
        "serviceName": "", "basePackage": base_pkg, "port": None, "dubboPort": None, "qosPort": None,
        "templateModule": str(template_dir) if template_dir else "", "registrations": reg,
        "mapperScanMessage": mapper_msg, "warnings": list(serve_res.get("warnings") or []),
        "contextPath": serve_res["contextPath"], "serveKey": serve_res["serveKey"], "serveCheck": serve_res,
        "modulePath": ext_prefix, "urlPrefix": ext_prefix, "modulesDir": str(container.resolve()),
    }


def resolve_existing_target(project_root: Path, scaffold: str, explicit: str, inventory: dict) -> dict:
    """解析 --existing-module（绝对/相对路径、artifactId、目录名或 moduleKey）为模块信息。"""
    ep = Path(explicit)
    cand_paths: list[Path] = []
    if ep.is_absolute():
        cand_paths.append(ep)
    else:
        cand_paths.append(project_root / explicit)
    for cp in cand_paths:
        if (cp / "src" / "main" / "java").is_dir() or (cp / "pom.xml").is_file():
            resolved = cp.resolve()
            for m in inventory["modules"]:
                if Path(m["path"]).resolve() == resolved:
                    return m
            # 不在清单中的路径（如 single 指定 run 之外的自定义目录）
            app = module_application(resolved)
            base_pkg = detect_module_base_package(resolved, "")
            if not base_pkg and scaffold == "single":
                ra = find_run_application(project_root)
                rp = java_package(read_text(ra)) if ra else ""
                base_pkg = (rp[: -len(".single")] if rp.endswith(".single") else rp) + ".module." + pkg_segment(module_key_from_dir(resolved.name))
            svc = ""
            if scaffold == "cloud":
                ay = resolved / "src" / "main" / "resources" / "application.yml"
                svc = yaml_get(read_text(ay), ("spring", "application", "name"), "") if ay.is_file() else ""
                svc = svc or (resolved.name)
            sp, dp, qp = module_ports_from_yml(resolved)
            return {
                "moduleKey": module_key_from_dir(resolved.name), "dirName": resolved.name, "path": str(resolved),
                "artifactId": pom_artifact_id(read_text(resolved / "pom.xml")) if (resolved / "pom.xml").is_file() else resolved.name,
                "serviceName": svc if scaffold == "cloud" else "", "modulePath": ("/" + svc) if (scaffold == "cloud" and svc) else "",
                "title": resolved.name, "basePackage": base_pkg, "isBootApp": app is not None, "port": sp, "dubboPort": dp, "qosPort": qp,
            }
    # 按 artifactId / serviceName / moduleKey 匹配
    ex_low = explicit.strip().lower()
    for m in inventory["modules"]:
        if explicit in (m["artifactId"], m.get("serviceName"), m["moduleKey"]) or m["artifactId"].lower() == ex_low or m.get("serviceName", "").lower() == ex_low:
            return m
    raise RuntimeError(f"未找到 --existing-module 指定的已有模块: {explicit}")


def ensure_module(project_root: Path, scaffold: str, module_key: str, title: str = "",
                  existing_module: str = "", template_module: str = "", create: bool = True,
                  dry_run: bool = False, work_dir: Path | None = None) -> dict:
    res = _ensure_module_raw(
        project_root, scaffold, module_key, title=title, existing_module=existing_module,
        template_module=template_module, create=create, dry_run=dry_run, work_dir=work_dir,
    )
    if not res.get("ok"):
        return res
    # 无论新建还是复用（含 existingModule / 默认模块），每生成/定位一个模块都做一次对应配置检查：
    # cloud 检查网关路由与 knife4j OpenAPI 配置；single 检查 application-taybct.yml 请求前缀配置。
    project_root_r = Path(project_root).resolve()
    scaffold_r = scaffold or detect_scaffold(project_root_r) or "cloud"
    wd = Path(work_dir) if work_dir else (CACHE_ROOT / "work" / f"module-ensure-{project_root_r.name}")
    short_slug = normalize_short_slug(res.get("moduleKey") or module_key)
    check_title = title or res.get("title") or short_slug
    extra_warnings: list[str] = []
    if scaffold_r == "cloud":
        svc = res.get("serviceName") or f"module-{short_slug}"
        desired = res.get("modulePathOverrideDesired") or ""
        prior_gw_changed = bool((res.get("gatewayCheck") or {}).get("gatewayChanged")) or bool(res.get("gatewayChanged")) \
            or bool(((res.get("registrations") or {}).get("gatewayCheck") or {}).get("gatewayChanged"))
        gw_chk = ensure_cloud_gateway_config(project_root_r, svc, check_title, desired_route_prefix=desired, work_dir=wd, dry_run=dry_run)
        mp_used = gw_chk.get("routePrefixUsed") or res.get("modulePath") or f"/{svc}"
        res["modulePath"] = mp_used
        res["urlPrefix"] = mp_used
        res["gatewayCheck"] = {
            "gatewayChanged": prior_gw_changed or bool(gw_chk.get("gatewayChanged")),
            "route": gw_chk.get("route"), "openApi": gw_chk.get("openApi"),
            "warnings": gw_chk.get("warnings") or [],
        }
        extra_warnings.extend(gw_chk.get("warnings") or [])
        if (gw_chk.get("route") or {}).get("changed"):
            extra_warnings.append(f"已为网关补齐服务 {svc} 的路由配置（外部前缀 {mp_used}）；若运行环境开启了 Nacos 动态刷新以外的方式，重启网关后生效。")
    else:
        mod_dir_p = Path(res["moduleDir"])
        is_run_dir = mod_dir_p.name == "run" or mod_dir_p.resolve() == (project_root_r / "run").resolve()
        if is_run_dir and short_slug in ("run", "business", "default"):
            # run 启动模块直接承载通用业务：检查 application-taybct.yml 可解析并记录现有前缀，但不改变 /v1 直映射
            yml_p = find_single_application_taybct(project_root_r)
            serve_map = read_taybct_serve_entries(read_text(yml_p)) if yml_p else {}
            res["contextPath"] = "/"
            res["serveKey"] = ""
            res["serveCheck"] = {
                "checked": yml_p is not None, "changed": False, "ymlFile": str(yml_p) if yml_p else "",
                "servePrefixes": {k: v.get("context-path", "") for k, v in serve_map.items()},
            }
            res["modulePath"] = res.get("modulePath") if res.get("modulePathOverrideDesired") else ""
            res["urlPrefix"] = res["modulePath"]
            if not yml_p:
                extra_warnings.append("未找到 application-taybct.yml，请确认单体请求前缀配置文件位置。")
        else:
            sv = ensure_single_module_prefix(
                project_root_r, short_slug, mod_dir_p.name, res.get("artifactId") or "",
                work_dir=wd, create=not dry_run, dry_run=dry_run,
            )
            res["contextPath"] = sv["contextPath"]
            res["serveKey"] = sv["serveKey"]
            res["modulePath"] = sv["externalPrefix"]
            res["urlPrefix"] = sv["externalPrefix"]
            res["serveCheck"] = {
                "checked": sv["checked"], "changed": sv["changed"], "ymlFile": sv["ymlFile"],
                "serveKey": sv["serveKey"], "contextPath": sv["contextPath"],
            }
            extra_warnings.extend(sv.get("warnings") or [])
    res["warnings"] = list(dict.fromkeys(list(res.get("warnings") or []) + extra_warnings))
    return res


def _ensure_module_raw(project_root: Path, scaffold: str, module_key: str, title: str = "",
                       existing_module: str = "", template_module: str = "", create: bool = True,
                       dry_run: bool = False, work_dir: Path | None = None) -> dict:
    project_root = Path(project_root).resolve()
    scaffold = scaffold or detect_scaffold(project_root) or "cloud"
    work_dir = Path(work_dir) if work_dir else (CACHE_ROOT / "work" / f"module-ensure-{project_root.name}")

    if existing_module:
        m = resolve_existing_target(project_root, scaffold, existing_module, list_modules(project_root, scaffold))
        return build_info_from_existing(m, scaffold, title or m["title"], reused=True, note=f"按 --existing-module 指定复用已有模块 {m['dirName']}")

    # single 的 run 或显式 business 默认模块
    is_default_request = (scaffold == "single" and module_key.strip().lower() in ("run", "default")) or \
                         (module_key.strip().lower() == "business")
    short_slug = "business" if is_default_request and scaffold == "cloud" else ("run" if is_default_request else normalize_short_slug(module_key))
    if short_slug in FRAMEWORK_SHORT_SLUGS:
        # 框架内置模块只允许通过 existing_module 明确指定复用
        if short_slug in ("system", "scheduling", "lf", "online-doc"):
            m = resolve_existing_target(project_root, scaffold, f"module-{short_slug}" if scaffold == "cloud" else short_slug, list_modules(project_root, scaffold))
            return build_info_from_existing(m, scaffold, title or m["title"], reused=True, note=f"复用框架已有模块 {m['dirName']}（仅建议放与该模块强相关的能力）")
        raise ValueError(f"模块标识 {module_key!r} 与框架基础组件冲突，请换业务域英文名（如 erp/crm/wms/order）")

    title = (title or "").strip() or (f"{short_slug}业务" if not is_default_request else ("通用业务" if scaffold == "cloud" else "通用业务(run)"))
    inventory = list_modules(project_root, scaffold)
    matched = find_existing_module_match(inventory, short_slug)

    if is_default_request:
        if matched:
            return build_info_from_existing(matched, scaffold, title, reused=True)
        if scaffold == "single":
            raise RuntimeError("single 默认启动模块 run 不存在")
        # cloud 默认 module-business 不存在时，按模板新建（需有模板）
        tpl_dir = Path(template_module).resolve() if template_module else None
        if tpl_dir is None:
            raise RuntimeError(f"未找到默认 module-business 模块，且未提供 --template-module 供新建: {project_root}")
        info = scaffold_cloud_module(project_root, "business", title, tpl_dir, work_dir, dry_run)
        return finalize_module_result(info, scaffold, title, short_slug, created=not dry_run, reused=False, warnings=info.get("warnings", []))

    if matched:
        # 已有模块：直接复用（若是非启动 single 子模块但 basePackage 为空，补推导）
        return build_info_from_existing(matched, scaffold, title or matched["title"], reused=True)

    if not create:
        raise RuntimeError(f"未找到业务模块 {short_slug} 且未允许新建（create=false）")

    if scaffold == "cloud":
        tpl_dir = Path(template_module).resolve() if template_module else None
        if tpl_dir is None:
            tpl_dir = Path(inventory["defaultModule"]["path"]).resolve() if inventory.get("defaultModule") else None
        if tpl_dir is None or not (tpl_dir / "src" / "main" / "java").is_dir():
            raise RuntimeError("未找到 cloud module-business 模板模块；请确认项目中已有 module-business，或用 --template-module 指定业务模块模板路径")
        info = scaffold_cloud_module(project_root, short_slug, title, tpl_dir, work_dir, dry_run)
    else:
        tpl_dir = Path(template_module).resolve() if template_module else None
        info = scaffold_single_module(project_root, short_slug, title, tpl_dir, work_dir, dry_run)

    return finalize_module_result(info, scaffold, title, short_slug, created=not dry_run, reused=False, warnings=info.get("warnings", []))


def build_info_from_existing(m: dict, scaffold: str, title: str, reused: bool, note: str = "") -> dict:
    base_pkg = m.get("basePackage") or ""
    svc = m.get("serviceName") or ""
    module_path = (m.get("modulePath") or ("/" + svc if svc else "")) if scaffold == "cloud" else (m.get("modulePath") or "")
    return {
        "ok": True, "created": False, "reused": reused, "moduleKey": m["moduleKey"],
        "title": title, "moduleDir": m["path"], "moduleDirName": m["dirName"],
        "artifactId": m["artifactId"], "serviceName": svc, "basePackage": base_pkg,
        "port": m.get("port") or None, "dubboPort": m.get("dubboPort") or None, "qosPort": m.get("qosPort") or None,
        "modulePath": module_path, "urlPrefix": module_path,
        "contextPath": m.get("contextPath") or "", "serveKey": m.get("serveKey") or "",
        "registrations": {}, "warnings": [],
        "note": note or ("复用已存在的业务模块（未改动模块骨架配置）" if reused else "使用默认模块"),
    }


def finalize_module_result(info: dict, scaffold: str, title: str, short_slug: str, created: bool, reused: bool, warnings: list[str]) -> dict:
    svc = info.get("serviceName") or ""
    module_path = info.get("modulePath") or (("/" + svc) if (scaffold == "cloud" and svc) else "")
    url_prefix = info.get("urlPrefix", module_path)
    return {
        "ok": True, "created": created, "reused": reused, "moduleKey": short_slug,
        "title": title, "moduleDir": info["moduleDir"], "moduleDirName": info["moduleDirName"],
        "artifactId": info["artifactId"], "serviceName": svc, "basePackage": info["basePackage"],
        "port": info.get("port"), "dubboPort": info.get("dubboPort"), "qosPort": info.get("qosPort"),
        "modulePath": module_path, "urlPrefix": url_prefix,
        "contextPath": info.get("contextPath", ""), "serveKey": info.get("serveKey", ""),
        "serveCheck": info.get("serveCheck"),
        "gatewayChanged": bool(info.get("gatewayChanged") or (info.get("gatewayCheck") or {}).get("gatewayChanged")),
        "templateModule": info.get("templateModule", ""),
        "registrations": info.get("registrations", {}),
        "warnings": list(warnings or []),
        "note": "新建业务模块完成" if created else ("dry-run 预览：尚未写入磁盘" if not created and not reused else "复用已有模块"),
    }


# ---------------------------------------------------------------------------
# 大类分组拆分（module-plan.json + spec.json + seed.json）
# ---------------------------------------------------------------------------

def split_by_plan(project_root: Path, scaffold: str, spec_path: Path, plan_path: Path | None,
                  seed_path: Path | None, work_dir: Path, template_module: str = "",
                  apply_create: bool = True, default_module_key: str = "") -> dict:
    project_root = Path(project_root).resolve()
    scaffold = scaffold or detect_scaffold(project_root) or "cloud"
    spec = json.loads(read_text(spec_path))
    tables = spec.get("tables") or []
    if not tables:
        raise ValueError("spec.json 中 tables 为空，无法拆分模块")

    plan: dict = {}
    if plan_path:
        plan = json.loads(read_text(plan_path))
    plan_groups = plan.get("modules") or []
    default_key = (default_module_key or plan.get("unassignedModuleKey") or plan.get("defaultModuleKey")
                   or DEFAULT_UNASSIGNED[scaffold]).strip()

    # tableName -> group 索引
    table_map = {str(t["tableName"]): t for t in tables}
    assigned: dict[int, list[dict]] = {i: [] for i in range(len(plan_groups))}
    group_by_table: dict[str, int] = {}
    errors: list[str] = []
    for gi, g in enumerate(plan_groups):
        for tn in g.get("tableNames") or []:
            tn = str(tn).strip()
            if tn not in table_map:
                errors.append(f"module-plan.json 中分组 {g.get('moduleKey') or g.get('title')} 引用了 spec.json 不存在的表 {tn}")
                continue
            if tn in group_by_table:
                errors.append(f"表 {tn} 被重复分配到多个分组（{plan_groups[group_by_table[tn]].get('moduleKey')} 与 {g.get('moduleKey')}）")
            group_by_table[tn] = gi
            assigned[gi].append(table_map[tn])
    if errors:
        return {"ok": False, "stage": "plan_validate", "errors": errors}

    # 未显式列入 tableNames 的表：优先按表自身 module 字段归入已有/新建分组，否则进默认组
    unassigned_tables: list[dict] = []
    extra_groups: dict[str, dict] = {}
    for t in tables:
        tn = str(t["tableName"])
        if tn in group_by_table:
            continue
        t_mod = str(t.get("module") or "").strip()
        if t_mod and t_mod.lower() not in ("business", "run", "default"):
            key_norm = normalize_short_slug(t_mod)
            if key_norm not in extra_groups:
                extra_groups[key_norm] = {"moduleKey": key_norm, "title": key_norm, "tables": []}
            extra_groups[key_norm]["tables"].append(t)
        else:
            unassigned_tables.append(t)

    # 组装原始分组（显式 groups 中 tableNames 为空的组保留，除非未指定任何表也无 module 提示）
    raw_groups: list[dict] = []
    for gi, g in enumerate(plan_groups):
        g_tables = assigned[gi]
        if not g_tables:
            # 如果该组指定了 existingModule/moduleKey 但没列 tableNames，且是最后一个组，可不自动吞未分配表（避免歧义）
            continue
        raw_groups.append({
            "moduleKey": str(g.get("moduleKey") or ("business" if scaffold == "cloud" else "run")),
            "title": str(g.get("title") or ""),
            "existingModule": str(g.get("existingModule") or ""),
            "routePrefix": str(g.get("routePrefix") or ""),
            "modulePath": str(g.get("modulePath") or ""),
            "urlPrefix": str(g.get("urlPrefix") or ""),
            "tables": g_tables,
        })
    for kg in extra_groups.values():
        raw_groups.append({"moduleKey": kg["moduleKey"], "title": kg["title"], "existingModule": "", "routePrefix": "", "modulePath": "", "urlPrefix": "", "tables": kg["tables"]})
    if unassigned_tables:
        raw_groups.append({
            "moduleKey": default_key,
            "title": plan.get("defaultTitle") or ("通用业务" if default_key == "business" else ""),
            "existingModule": str(plan.get("defaultExistingModule") or ""),
            "routePrefix": str(plan.get("defaultRoutePrefix") or ""),
            "modulePath": "", "urlPrefix": "",
            "tables": unassigned_tables, "isUnassignedGroup": True,
        })

    warnings: list[str] = []
    # 大需求提示：未显式拆分的表很多且用户没有显式 plan，提醒 AI 是否应按大类拆
    if not plan_groups and len(unassigned_tables) >= 6:
        warnings.append(f"当前有 {len(unassigned_tables)} 张表未提供显式 module-plan.json 分组，已全部落入默认模块 {default_key}。若需求文档包含多个业务大类（章节/领域），建议先按文档标题或内容拆分为 module-plan.json 再执行 split。")

    # 解析每个分组目标模块，再按最终 moduleDir 合并（避免对同一模块重复跑 --overwrite）
    resolved_by_dir: dict[str, dict] = {}
    for rg in raw_groups:
        short_slug = normalize_short_slug(rg["moduleKey"])
        g_title = rg["title"] or f"{short_slug}业务"
        res = ensure_module(
            project_root, scaffold, short_slug, title=g_title,
            existing_module=rg["existingModule"], template_module=template_module,
            create=apply_create, dry_run=not apply_create, work_dir=work_dir,
        )
        if not res.get("ok"):
            raise RuntimeError(f"模块解析失败: {res}")
        mdir = str(Path(res["moduleDir"]).resolve())
        if mdir in resolved_by_dir:
            exist_g = resolved_by_dir[mdir]
            seen = {t["tableName"] for t in exist_g["tables"]}
            for t in rg["tables"]:
                if t["tableName"] not in seen:
                    exist_g["tables"].append(t)
            if rg.get("isUnassignedGroup"):
                exist_g["hasUnassignedMerged"] = True
            warnings.append(f"分组 {rg['moduleKey']} 与另一分组解析到同一模块 {res['moduleDirName']}，已合并为一次代码生成批次")
            continue
        resolved_by_dir[mdir] = {**res, "groupTitle": g_title, "tables": list(rg["tables"]),
                                 "routePrefix": rg["routePrefix"], "modulePathOverride": rg["modulePath"],
                                 "urlPrefixOverride": rg["urlPrefix"], "hasUnassignedMerged": bool(rg.get("isUnassignedGroup"))}

    master_seed = load_seed_map(str(seed_path)) if seed_path and Path(seed_path).is_file() else {}
    modules_out: list[dict] = []
    out_root = work_dir / "modules"
    out_root.mkdir(parents=True, exist_ok=True)

    for idx, m in enumerate(resolved_by_dir.values()):
        short_slug = normalize_short_slug(m["moduleKey"])
        sub_dir = out_root / short_slug
        sub_dir.mkdir(parents=True, exist_ok=True)
        g_spec = {"tables": m["tables"]}
        g_spec_path = sub_dir / "spec.json"
        g_spec_path.write_text(json.dumps(g_spec, ensure_ascii=False, indent=2), encoding="utf-8")
        g_seed = {t: rows for t, rows in master_seed.items() if t in {str(x["tableName"]) for x in m["tables"]}}
        g_seed_path = sub_dir / "seed.json"
        g_seed_path.write_text(json.dumps(g_seed, ensure_ascii=False, indent=2), encoding="utf-8")

        mp = m.get("modulePathOverride") or m["modulePath"]
        up = m.get("urlPrefixOverride") or mp
        route_prefix = m.get("routePrefix") or (f"/{short_slug}" if short_slug != "run" else "/business")
        sql_name = short_slug if short_slug != "run" else module_key_from_dir(Path(m["moduleDir"]).name) or "run"
        # 对 run 模块 sqlName 用语义化的模块 key 更直观
        if m["moduleDirName"] == "run":
            sql_name = "business" if short_slug in ("run", "business") else short_slug

        modules_out.append({
            "moduleKey": short_slug,
            "groupTitle": m["groupTitle"] or m["title"],
            "title": m["title"],
            "created": bool(m["created"]),
            "reused": bool(m["reused"]),
            "hasUnassignedMerged": m["hasUnassignedMerged"],
            "moduleDir": m["moduleDir"],
            "moduleDirName": m["moduleDirName"],
            "artifactId": m["artifactId"],
            "serviceName": m["serviceName"],
            "basePackage": m["basePackage"],
            "port": m.get("port"),
            "modulePath": mp,
            "urlPrefix": up,
            "contextPath": m.get("contextPath") or "",
            "serveKey": m.get("serveKey") or "",
            "routePrefix": route_prefix,
            "sqlName": sql_name,
            "workDir": str((work_dir / "gen" / short_slug).resolve()),
            "specFile": str(g_spec_path.resolve()),
            "seedFile": str(g_seed_path.resolve()),
            "tables": [str(t["tableName"]) for t in m["tables"]],
            "warnings": m.get("warnings") or [],
        })

    restart_module_dirs = [m["moduleDir"] for m in modules_out] if scaffold == "cloud" else []
    gw_changed_any = scaffold == "cloud" and any(bool((m.get("gatewayCheck") or {}).get("gatewayChanged")) for m in resolved_by_dir.values())
    restart_args = (["--module-dirs", ",".join(restart_module_dirs)] if scaffold == "cloud" else [])
    if scaffold == "cloud" and gw_changed_any:
        restart_args.append("--restart-gateway")
        warnings.append("本次检查已补齐/修改网关路由或 knife4j OpenAPI 配置，重启时需同时重启网关使新配置生效（restartCommandArgs 已包含 --restart-gateway）。")
    execution = {
        "ok": True, "scaffold": scaffold, "projectRoot": str(project_root),
        "workDir": str(work_dir.resolve()),
        "specFile": str(spec_path), "planFile": str(plan_path) if plan_path else "",
        "totalTables": len(tables), "moduleCount": len(modules_out),
        "modules": modules_out,
        "restartModuleDirs": restart_module_dirs,
        "gatewayChanged": gw_changed_any,
        "restartGateway": gw_changed_any,
        "restartCommandArgs": restart_args,
        "warnings": warnings,
    }
    plan_out_path = work_dir / "module-execution-plan.json"
    plan_out_path.write_text(json.dumps(execution, ensure_ascii=False, indent=2), encoding="utf-8")
    execution["executionPlanFile"] = str(plan_out_path.resolve())
    return execution


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="spring-taybct 业务模块盘点、模板新建与按大类拆分")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="盘点现有模块")
    p_list.add_argument("--project-root", required=True)
    p_list.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    p_list.add_argument("--json", action="store_true")

    p_ens = sub.add_parser("ensure", help="幂等确保业务模块存在（存在复用、不存在按 business/子模块模板新建）")
    p_ens.add_argument("--project-root", required=True)
    p_ens.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    p_ens.add_argument("--module-key", default="", help="业务模块短标识（如 erp、wms、order-mgmt，或默认 business）")
    p_ens.add_argument("--module", dest="module_key_alias", default="", help="--module-key 的别名")
    p_ens.add_argument("--title", default="", help="业务大类中文名（如 采购管理）")
    p_ens.add_argument("--existing-module", default="", help="显式复用已有模块路径/artifactId/模块标识（跳过新建判断）")
    p_ens.add_argument("--template-module", default="", help="自定义模板模块路径（cloud 默认取项目 module-business）")
    p_ens.add_argument("--no-create", action="store_true", help="不允许新建模块，仅复用已有模块")
    p_ens.add_argument("--dry-run", action="store_true", help="只预览将创建的模块与端口分配，不写磁盘")
    p_ens.add_argument("--work-dir", default="")
    p_ens.add_argument("--json", action="store_true")

    p_split = sub.add_parser("split", help="按 module-plan.json 或表 module 字段拆分 spec/seed 并解析/创建各组模块")
    p_split.add_argument("--project-root", required=True)
    p_split.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    p_split.add_argument("--spec", required=True, help="完整 spec.json 路径")
    p_split.add_argument("--plan", default="", help="module-plan.json 路径（可选；缺省时按表 module 字段或默认模块分组）")
    p_split.add_argument("--seed-file", default="", help="完整 seed.json 路径（自动按各组表名过滤）")
    p_split.add_argument("--work-dir", required=True, help="分组产物与 module-execution-plan.json 输出目录")
    p_split.add_argument("--template-module", default="", help="cloud 新建模块模板路径（默认项目 module-business）")
    p_split.add_argument("--no-create", action="store_true", help="只复用已有模块，不新建模块")
    p_split.add_argument("--default-module-key", default="", help="未分配表落入的模块标识（cloud 默认 business，single 默认 run）")
    p_split.add_argument("--json", action="store_true")

    args = ap.parse_args()
    try:
        if args.cmd == "list":
            res = list_modules(Path(args.project_root), args.scaffold)
        elif args.cmd == "ensure":
            mk = args.module_key or args.module_key_alias or "business"
            res = ensure_module(
                Path(args.project_root), args.scaffold, mk, args.title,
                existing_module=args.existing_module, template_module=args.template_module,
                create=not args.no_create, dry_run=args.dry_run,
                work_dir=Path(args.work_dir) if args.work_dir else None,
            )
        else:
            res = split_by_plan(
                Path(args.project_root), args.scaffold, Path(args.spec),
                Path(args.plan) if args.plan else None,
                Path(args.seed_file) if args.seed_file else None,
                Path(args.work_dir), template_module=args.template_module,
                apply_create=not args.no_create, default_module_key=args.default_module_key,
            )
        out = json.dumps(res, ensure_ascii=False, indent=2)
        print(out)
        return 0 if res.get("ok", True) else 1
    except Exception as e:  # noqa: BLE001
        err = {"ok": False, "error": str(e)}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
