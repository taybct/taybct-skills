#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端底座 AGENT.md / AGENTS.md 规则发现与架构档案识别。

背景：
- 部分前端底座在仓库根目录（或 monorepo 子目录）维护面向 AI 编码助手的规范文件，
  常见命名为 AGENT.md 或 AGENTS.md（大小写不敏感兜底）。
- 当存在该文件时，其目录落点、分层职责、页面范式、字典/权限/请求约定优先于
  spring-taybct 默认前端 FreeMarker 模板（VUE3-TS-Template / vue-pure-admin-template）。

本模块只做只读探测，不修改前端仓库任何文件：
1. find_agent_rule_files：沿「git 根 → 前端根 → src 所在应用包」由外到内收集 AGENT.md / AGENTS.md。
2. collect_agent_context：读取全文、解析 AGENT.md 内引用且真实存在的本地文档、
   引用的 skill 名称（如 gx-conventions skill）、类型检查命令（如 pnpm web:ts-check）、
   端侧 request 实例 import 路径与真实样板文件路径，并判定架构档案 profile。
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

AGENT_MD_NAMES = ("AGENT.md", "AGENTS.md")


def find_git_root(start: Path) -> Path | None:
    cur = start.resolve()
    for _ in range(12):
        if (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return None


def _match_agent_md_in_dir(directory: Path) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for name in AGENT_MD_NAMES:
        p = directory / name
        if p.is_file():
            key = str(p.resolve()).lower()
            if key not in seen:
                out.append(p.resolve())
                seen.add(key)
    if not out and directory.is_dir():
        # 大小写兜底（如 agent.md / Agents.md）
        try:
            entries = sorted(directory.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            entries = []
        for e in entries:
            if e.is_file() and e.name.lower() in ("agent.md", "agents.md"):
                key = str(e.resolve()).lower()
                if key not in seen:
                    out.append(e.resolve())
                    seen.add(key)
    return out


def find_agent_rule_files(frontend_root: Path, src_dir: Path | None = None, explicit: str = "") -> list[Path]:
    """按「外层仓库 → 内层目录」顺序收集 AGENT.md / AGENTS.md，去重且保持顺序。"""
    explicit_files: list[Path] = []
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"--agent-md 指定的文件不存在: {p}")
        explicit_files.append(p)

    roots: list[Path] = []
    fr = frontend_root.resolve()
    git_root = find_git_root(fr)
    if git_root is not None:
        roots.append(git_root)
    # 若前端根在 monorepo 内（如 apps/web），把含 pnpm-workspace.yaml 的祖先也纳入
    cur = fr
    for _ in range(6):
        if (cur / "pnpm-workspace.yaml").is_file() or (cur / "packages" / "biz").is_dir():
            if cur not in roots:
                roots.append(cur)
            break
        if git_root and cur == git_root:
            break
        if cur.parent == cur:
            break
        cur = cur.parent
    if fr not in roots:
        roots.append(fr)

    # src_dir 到前端根之间的各级目录（由外到内）
    inner_chain: list[Path] = []
    if src_dir is not None:
        s = src_dir.resolve()
        inner_chain.append(s)
        cur_s = s.parent
        while cur_s != fr and cur_s.is_relative_to(fr):
            inner_chain.append(cur_s)
            cur_s = cur_s.parent

    candidates: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        k = str(p.resolve()).lower()
        if k not in seen:
            seen.add(k)
            candidates.append(p.resolve())

    for d in roots:
        for f in _match_agent_md_in_dir(d):
            add(f)
    for d in reversed(inner_chain):
        for f in _match_agent_md_in_dir(d):
            add(f)
    for f in explicit_files:
        add(f)
    return candidates


def _find_monorepo_root(frontend_root: Path) -> tuple[Path, Path | None]:
    """返回 (monorepoRoot, packages/biz/src 目录或 None)。"""
    fr = frontend_root.resolve()
    candidates: list[Path] = []
    git_root = find_git_root(fr)
    if git_root:
        candidates.append(git_root)
    candidates.append(fr)
    candidates.extend(fr.parents[:4])
    seen: set[Path] = set()
    for root in candidates:
        if root in seen:
            continue
        seen.add(root)
        biz_src = root / "packages" / "biz" / "src"
        if (root / "packages" / "biz" / "package.json").is_file() and biz_src.is_dir():
            return root, biz_src
    return fr, None


def _extract_backtick_paths(text: str, base_dir: Path, repo_root: Path) -> tuple[list[str], list[str]]:
    existing: list[str] = []
    mentioned: list[str] = []
    seen: set[str] = set()
    # 匹配 `docs/xxx.md`、`CONTEXT.md`、`packages/biz/` 这类反引号包裹的相对路径
    for m in re.finditer(r"`([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+/?)`", text):
        rel = m.group(1)
        if rel.startswith(("http", "node_modules")) or "*" in rel:
            continue
        if not rel.endswith((".md", ".ts", ".json", ".mjs", ".yml", ".yaml")) and not rel.endswith("/"):
            # 目录类引用（含 packages/... 或 docs/...）
            if not (rel.startswith(("docs/", "packages/"))):
                continue
        mentioned.append(rel)
        for base in (base_dir, repo_root):
            target = (base / rel).resolve()
            if target.exists():
                key = str(target)
                if key not in seen:
                    seen.add(key)
                    existing.append(key)
                break
    # 单独提及的根级 .md 文件（如 `CONTEXT.md`）
    for m in re.finditer(r"`([A-Z][A-Za-z0-9_-]{1,40}\.md)`", text):
        rel = m.group(1)
        mentioned.append(rel)
        for base in (base_dir, repo_root):
            target = (base / rel).resolve()
            if target.is_file():
                key = str(target)
                if key not in seen:
                    seen.add(key)
                    existing.append(key)
                break
    # 去重保持顺序
    mentioned = list(dict.fromkeys(mentioned))
    missing = [r for r in mentioned if not any(x.endswith(r.rstrip("/").replace("/", "\\")) or x.endswith(r.rstrip("/")) for x in existing)]
    # 更准确的 missing 判定：直接看是否存在同名结尾路径
    missing = []
    for r in mentioned:
        r_norm = r.rstrip("/")
        if not any(e.replace("\\", "/").endswith("/" + r_norm) or e.replace("\\", "/").endswith(r_norm) for e in existing):
            missing.append(r)
    return existing, missing


def _extract_skills(text: str) -> list[str]:
    skills: list[str] = []
    patterns = [
        r"`([a-z0-9][a-z0-9-]{1,60})`\s*skill",
        r"skill[：:\s]+`?([a-z0-9][a-z0-9-]{2,60})`?",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.I):
            s = m.group(1)
            if s.lower() in ("issue", "tracker", "the", "a"):
                continue
            if s not in skills:
                skills.append(s)
    return skills


def _extract_check_commands(text: str, monorepo_root: Path) -> list[str]:
    cmds: list[str] = []
    for m in re.finditer(r"((?:pnpm|npm|yarn|bun|npx)\s+(?:run\s+)?[A-Za-z0-9:_.-]*(?:ts-check|type-check|typecheck|tsc|lint)[A-Za-z0-9:_.-]*(?:\s+[^\n`#]+?)?)\s*(?=\n|$|`)",
                         text, flags=re.I):
        cmd = re.sub(r"\s+#.*$", "", m.group(1).strip()).strip()
        if cmd and cmd not in cmds:
            cmds.append(cmd)
    # 若 AGENT.md 没显式写但 package.json scripts 有 ts-check/type-check，兜底补充
    pkg = monorepo_root / "package.json"
    if pkg.is_file():
        import json
        try:
            scripts = (json.loads(pkg.read_text(encoding="utf-8", errors="replace")).get("scripts") or {})
        except Exception:
            scripts = {}
        for k, v in scripts.items():
            if any(t in k.lower() or t in str(v).lower() for t in ("ts-check", "type-check", "typecheck")):
                pm = "pnpm"
                lock = "pnpm-lock.yaml"
                if not (monorepo_root / lock).exists():
                    if (monorepo_root / "package-lock.json").exists():
                        pm = "npm"
                    elif (monorepo_root / "yarn.lock").exists():
                        pm = "yarn"
                cmd = f"{pm} {k}" if pm != "npm" else f"npm run {k}"
                if cmd not in cmds:
                    cmds.append(cmd)
    return cmds


def _detect_request_import(src_dir: Path) -> str:
    api_dir = src_dir / "api"
    if api_dir.is_dir():
        for p in sorted(api_dir.rglob("*.ts")):
            try:
                t = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            m = re.search(r"import\s+request\s+from\s+['\"]([^'\"]+)['\"]", t)
            if m:
                return m.group(1)
    for cand in ("@/plugins/axios", "@/utils/request", "@/utils/http"):
        return cand
    return "@/plugins/axios"


def _pick_samples(repo_root: Path, biz_src: Path | None, src_dir: Path) -> dict:
    samples: dict[str, str] = {}

    def first_file(directory: Path, pattern: str = "*.ts") -> str:
        if not directory.is_dir():
            return ""
        for p in sorted(directory.rglob(pattern)):
            if p.name != "index.ts" and p.name != "index.d.ts":
                return str(p)
        return ""

    if biz_src:
        samples["bizModel"] = first_file(biz_src / "model" / "system") or first_file(biz_src / "model")
        samples["bizApi"] = first_file(biz_src / "api" / "system") or first_file(biz_src / "api")
    thin_dir = src_dir / "api" / "system"
    samples["thinShell"] = first_file(thin_dir) or first_file(src_dir / "api")
    view_sys = src_dir / "views" / "system" / "role" / "index.vue"
    if view_sys.is_file():
        samples["viewPage"] = str(view_sys)
    else:
        samples["viewPage"] = first_file(src_dir / "views", "index.vue")
    add_form = src_dir / "views" / "system" / "role" / "components" / "add.vue"
    if add_form.is_file():
        samples["viewForm"] = str(add_form)
    else:
        for p in sorted((src_dir / "views").rglob("add.vue")):
            samples["viewForm"] = str(p)
            break
    return samples


def collect_agent_context(frontend_root: Path, src_dir: Path, explicit: str = "") -> dict:
    files = find_agent_rule_files(frontend_root, src_dir, explicit)
    repo_root = find_git_root(frontend_root.resolve()) or frontend_root.resolve()
    monorepo_root, biz_src = _find_monorepo_root(frontend_root)

    items = []
    for f in files:
        content = f.read_text(encoding="utf-8", errors="replace")
        items.append({
            "path": str(f),
            "content": content,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        })
    combined = "\n\n".join(it["content"] for it in items)

    referenced_docs: list[str] = []
    missing_docs: list[str] = []
    for it in items:
        ex, mi = _extract_backtick_paths(it["content"], Path(it["path"]).parent, repo_root)
        for e in ex:
            if e not in referenced_docs:
                referenced_docs.append(e)
        for m in mi:
            if m not in missing_docs:
                missing_docs.append(m)

    has_biz_signal = (
        "@gx-web/biz" in combined
        or "GxPaginationTable" in combined
        or "generateFormItems" in combined
        or ("api 工厂" in combined and "create" in combined)
    )
    if files and biz_src is not None and has_biz_signal:
        profile = "biz-contract"
    else:
        profile = "custom"

    primary = str(files[-1]) if files else ""
    if explicit:
        primary = str(Path(explicit).resolve())

    check_commands = _extract_check_commands(combined, monorepo_root) if files else []
    skills = _extract_skills(combined) if files else []

    return {
        "found": bool(files),
        "primaryPath": primary,
        "files": items,
        "fileCount": len(items),
        "profile": profile,
        "monorepoRoot": str(monorepo_root),
        "bizSrcDir": str(biz_src) if biz_src else "",
        "appSrcDir": str(src_dir),
        "hasTemplateOrigin": (monorepo_root / ".template-origin").exists(),
        "referencedDocs": referenced_docs,
        "mentionedOnlyDocs": missing_docs,
        "referencedSkills": skills,
        "checkCommands": check_commands,
        "requestImport": _detect_request_import(src_dir),
        "sampleFiles": _pick_samples(monorepo_root, biz_src, src_dir),
        "agentNamesRecognized": list(AGENT_MD_NAMES),
    }
