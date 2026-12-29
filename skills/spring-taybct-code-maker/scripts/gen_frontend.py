#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端基础增删改查生成：按前端底座渲染 MyBatisX 前端 ftl 模板并修复已知上游模板缺陷。

底座与模板对应：
- gx-web-monorepo-template -> VUE3-TS-Template（5 个前端文件/表：types、api、selectionExport、edit、index）
- vue-pure-admin          -> vue-pure-admin-template（7 个前端文件/表：types.d.ts、api、form、index、hook.tsx、rule.ts、types.ts）

注意：两套模板的 domain.ftl 均为 Java domain（MyBatisX 插件要求），前端生成已跳过。
已确定性修复的模板缺陷：
1. VUE3 index.ftl 断行 import（`import Xxx\n\n Api\n from\n '@/api/'`）→ `import XxxApi from '@/api/<camel>/<camel>'`
2. PURE index.ftl 未插值 import（`use$ {...}`）→ `import { useXxx } from "./utils/hook";`，以及 `name: "permission"` → `name: "XxxList"`
3. PURE hook.ftl 引用 `@/api/<camel>` 与实际落盘 `src/api/<camel>/<camel>.ts` 不一致 → 统一改为后者
4. `api.ftl` 中的 `modulePath` 占位替换为 --module-path（cloud 默认 /module-business，single 默认空字符串）

调用示例：
  python gen_frontend.py --base gx-web-monorepo-template --frontend-root D:/web \
    --model <model.json> --scaffold cloud --overwrite --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    CACHE_ROOT,
    cmd,
    find_backend_maker_skill,
    find_freemarker_classpath,
    java_bin,
)
from resolve_templates import resolve_frontend_templates  # noqa: E402
from spec_to_model import build_model  # noqa: E402


def find_src_dir(frontend_root: Path, explicit: str = "") -> tuple[Path | None, list[str]]:
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            return None, [str(p)]
        # 允许传 src 目录或其上一级目录
        if p.name == "src":
            return p, []
        return p / "src" if (p / "src").is_dir() else p, []

    root = frontend_root.resolve()
    candidates: list[Path] = []
    # 强候选：已含 api 或 views 目录的 src
    strong: list[Path] = []
    for cand in [root / "src", *root.glob("apps/*/src"), *root.glob("packages/*/src")]:
        if cand.is_dir():
            candidates.append(cand)
            if (cand / "api").is_dir() or (cand / "views").is_dir():
                strong.append(cand)
    if len(strong) == 1:
        return strong[0], []
    if len(strong) > 1:
        return None, [str(p) for p in strong]
    if len(candidates) == 1:
        return candidates[0], []
    return None, [str(p) for p in candidates]


def postprocess_files(staging_src: Path, kind: str, module_path: str, warnings: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in sorted(staging_src.rglob("*")):
        if p.is_file():
            files.append(p)

    for f in files:
        text = f.read_text(encoding="utf-8")
        rel = f.relative_to(staging_src).as_posix()
        orig = text

        # 提取类名：views/<camel>/... 或 types/<camel>-types.d.ts 或 api/<camel>/<camel>.ts
        cls_m = re.search(r"(?:^|/)(?:views|api)/([^/]+)/", rel)
        if cls_m:
            camel = cls_m.group(1)
            cls = camel[:1].upper() + camel[1:]
        else:
            tm = re.search(r"types/([^/-]+)-types\.d\.ts", rel)
            camel = tm.group(1) if tm else ""
            cls = (camel[:1].upper() + camel[1:]) if camel else ""

        # 修复 modulePath
        if rel.endswith(".ts") and "/api/" in f"/{rel}":
            text = re.sub(
                r"const\s+modulePath\s*=\s*['\"][^'\"]*['\"]\s*;",
                f'const modulePath = "{module_path}";',
                text,
            )

        if kind == "gx" and rel == f"views/{camel}/index.vue":
            pattern = r"import\s+" + re.escape(cls) + r"\s+Api\s+from\s+['\"]@/api/['\"]"
            text, n = re.subn(pattern, f"import {cls}Api from '@/api/{camel}/{camel}'", text)
            if n == 0 and "@/api/'" in text:
                warnings.append(f"{rel}: 未匹配到预期的断行 API import，已保留原样，请 AI 复核修复")
            if "useToggle(" in text and "useToggle" not in text.split("\n\n")[0]:
                warnings.append(f"{rel}: 使用了 useToggle（如项目未开启 unplugin-auto-import，需手动补 import）")

        if kind == "pure":
            if rel.endswith("/index.vue"):
                # 修复 `import {use$ { tableClass.shortClassName } } from "./utils/hook";`
                text, n = re.subn(
                    r'import\s*\{.*?\}\s*from\s*["\']\./utils/hook["\'];?',
                    f'import {{ use{cls} }} from "./utils/hook";',
                    text,
                    count=1,
                    flags=re.S,
                )
                if n == 0:
                    warnings.append(f"{rel}: 未找到 ./utils/hook 的 import 语句，请人工检查")
                text = text.replace('name: "permission"', f'name: "{cls}List"')
            if rel.endswith("/utils/hook.tsx"):
                text = text.replace(f'from "@/api/{camel}"', f'from "@/api/{camel}/{camel}"')
                text = text.replace(f"from '@/api/{camel}'", f"from '@/api/{camel}/{camel}'")

        # 残留未插值检测
        for bad in ("tableClass.", "use$", "${domain."):
            if bad in text:
                warnings.append(f"{rel}: 检测到未插值残留 {bad}，需 AI 检查修复")

        if text != orig:
            f.write_text(text, encoding="utf-8", newline="\n")
    return files


def run_prettier(frontend_root: Path, src_dir: Path, files: list[Path], warnings: list[str]) -> bool:
    """在前端包目录或其上层查找本地 prettier 格式化本次生成的文件（不改动其他文件）。"""
    search_roots = [src_dir.parent]
    cur = src_dir.parent
    for _ in range(4):
        cur = cur.parent
        search_roots.append(cur)
    search_roots.append(frontend_root)
    prettier = None
    for r in search_roots:
        for rel in ("node_modules/.bin/prettier.cmd", "node_modules/.bin/prettier"):
            cand = r / rel
            if cand.is_file():
                prettier = str(cand)
                break
        if prettier:
            break
    if not prettier:
        warnings.append("未找到本地 prettier（node_modules/.bin/prettier），保留模板原始缩进；建议安装依赖后执行 prettier --write")
        return False
    args = [prettier, "--write"] + [str(f) for f in files]
    p = cmd(args, cwd=frontend_root, capture=True, timeout=180)
    if p.returncode != 0:
        warnings.append(f"prettier 格式化返回非 0（exit={p.returncode}）: {((p.stderr or '')[-300:])}，请人工检查格式")
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="spring-taybct 前端 CRUD 生成")
    ap.add_argument("--frontend-root", required=True, help="前端项目根目录（monorepo 根或应用包根）")
    ap.add_argument("--src-dir", default="", help="前端 src 目录（monorepo 多应用时指定，避免歧义）")
    ap.add_argument("--base", choices=["gx-web-monorepo-template", "vue-pure-admin"], default="gx-web-monorepo-template")
    ap.add_argument("--model", default="", help="gen_backend 生成的 model.json（推荐，字段/类型与后端完全一致）")
    ap.add_argument("--spec", default="", help="不传 --model 时按表结构 JSON 规格生成前端模型")
    ap.add_argument("--base-package", default="io.github.taybct.module.business", help="仅 --spec 模式用于模型命名")
    ap.add_argument("--scaffold", choices=["cloud", "single", ""], default="")
    ap.add_argument("--module-path", default=None, help="接口前缀 modulePath（cloud 默认 /module-business，single 默认空；网关另有配置时按实际传）")
    ap.add_argument("--templates", default="", help="显式前端 ftl 模板目录")
    ap.add_argument("--tpl-ref", default="main", help="模板 Gitee 分支/tag，默认 main")
    ap.add_argument("--work-dir", default="", help="暂存与报告目录")
    ap.add_argument("--dry-run", action="store_true", help="只渲染+修复到暂存目录，不写入前端 src")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖前端同名文件（须先经用户确认）")
    ap.add_argument("--no-prettier", action="store_true", help="跳过 prettier 格式化")
    ap.add_argument("--maker-skill", default="", help="spring-taybct-MybatisX-maker 技能目录")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    frontend_root = Path(args.frontend_root).resolve()
    if not frontend_root.is_dir():
        print(json.dumps({"ok": False, "stage": "frontend_root", "error": f"前端目录不存在: {frontend_root}"}, ensure_ascii=False))
        return 2
    src_dir, candidates = find_src_dir(frontend_root, args.src_dir)
    if src_dir is None:
        payload = {
            "ok": False, "stage": "src_dir",
            "error": "无法唯一确定前端 src 目录，请向用户确认具体应用包后用 --src-dir 指定",
            "candidates": candidates,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 4

    module_path = args.module_path
    if module_path is None:
        module_path = "" if args.scaffold == "single" else "/module-business"
    if re.match(r"^[A-Za-z]:[\\/]", module_path):
        print(json.dumps({
            "ok": False, "stage": "module_path",
            "error": f"modulePath 被 Git Bash/MSYS 转成了本地盘符路径: {module_path}；请在命令前加 MSYS_NO_PATHCONV=1 后重试",
        }, ensure_ascii=False))
        return 2

    kind = "gx" if args.base == "gx-web-monorepo-template" else "pure"
    templates, tpl_src = resolve_frontend_templates(args.base, args.tpl_ref, args.templates)
    print(f"[frontend] 模板目录: {templates}（{tpl_src}）")

    work_dir = Path(args.work_dir).resolve() if args.work_dir else (CACHE_ROOT / "work" / f"frontend-{src_dir.parent.name or 'app'}")
    staging_src = work_dir / "staging" / "src"
    if staging_src.exists():
        shutil.rmtree(staging_src)
    staging_src.mkdir(parents=True, exist_ok=True)

    if args.model:
        model = json.loads(Path(args.model).read_text(encoding="utf-8"))
        model_json = work_dir / "model.json"
        model_json.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    elif args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        model = build_model(spec, args.base_package)
        model_json = work_dir / "model.json"
        model_json.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        print(json.dumps({"ok": False, "stage": "model", "error": "必须传 --model 或 --spec 之一"}, ensure_ascii=False))
        return 2

    maker_skill = find_backend_maker_skill(args.maker_skill)
    deps_cp = find_freemarker_classpath(maker_skill)
    build_src = work_dir / "src"
    build_classes = work_dir / "classes"
    build_classes.mkdir(parents=True, exist_ok=True)
    cmd([sys.executable, str(maker_skill / "scripts" / "emit_model.py"), str(model_json), "--out", str(build_src / "ModelData.java")], check=True)
    cmd([
        java_bin("javac"), "-encoding", "UTF-8", "-cp", deps_cp,
        "-d", str(build_classes), str(SCRIPT_DIR / "java" / "RenderFrontend.java"), str(build_src / "ModelData.java"),
    ], check=True, capture=True)

    proc = subprocess.run([
        java_bin("java"), "-cp", os.pathsep.join([deps_cp, str(build_classes)]), "RenderFrontend",
        "--templates", str(templates), "--staging", str(staging_src), "--kind", kind,
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        print(json.dumps({"ok": False, "stage": "render_frontend", "error": "前端模板渲染失败"}, ensure_ascii=False))
        return 2

    warnings: list[str] = []
    staged_files = postprocess_files(staging_src, kind, module_path, warnings)
    rel_files = [f.relative_to(staging_src) for f in staged_files]

    # 覆盖保护：先全部检查，再统一落盘
    conflicts = [src_dir / rel for rel in rel_files if (src_dir / rel).exists()]
    if conflicts and not args.overwrite and not args.dry_run:
        print(json.dumps({
            "ok": False, "exitCode": 3, "stage": "conflict",
            "error": f"前端已存在 {len(conflicts)} 个同名文件，未加 --overwrite 已中止（须用户确认覆盖）",
            "conflicts": [str(p) for p in conflicts],
        }, ensure_ascii=False))
        return 3

    backup_dir = None
    if conflicts and args.overwrite and not args.dry_run:
        from datetime import datetime
        backup_dir = work_dir / "backup" / datetime.now().strftime("%Y%m%d%H%M%S")
        for c in conflicts:
            rel_c = c.relative_to(src_dir) if c.is_relative_to(src_dir) else Path(c.name)
            dest = backup_dir / rel_c
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(c, dest)
        warnings.append(f"--overwrite 前已自动备份 {len(conflicts)} 个原有前端文件到 {backup_dir}，请按需 diff 合并手工业务逻辑")

    target_files: list[Path] = []
    if args.dry_run:
        target_files = staged_files
    else:
        for f, rel in zip(staged_files, rel_files):
            dest = src_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
            target_files.append(dest)

    prettier_ok: bool | None = None
    if not args.no_prettier and not args.dry_run:
        prettier_ok = run_prettier(frontend_root, src_dir, target_files, warnings)

    summary = {
        "ok": True,
        "base": args.base,
        "kind": kind,
        "srcDir": str(src_dir),
        "modulePath": module_path,
        "templates": str(templates),
        "files": [str(f) for f in target_files],
        "fileCount": len(target_files),
        "dryRun": args.dry_run,
        "backupDir": str(backup_dir) if backup_dir else "",
        "prettierApplied": prettier_ok,
        "warnings": warnings,
        "classes": [t["className"] for t in model["tables"]],
        "viewHints": [f"views/{t['className'][:1].lower() + t['className'][1:]}/index.vue" for t in model["tables"]],
    }
    out_file = work_dir / "frontend-result.json"
    out_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n========== 前端生成汇总 ==========")
    print(f"底座: {args.base} | src: {src_dir} | modulePath: '{module_path}'")
    print(f"生成文件: {len(target_files)} | prettier: {prettier_ok}")
    for w in warnings:
        print(f"  [WARN] {w}")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
