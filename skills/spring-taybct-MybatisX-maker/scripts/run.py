#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spring-taybct MyBatisX 代码生成总控：模板校验 → 读库 → 渲染 → 阿里规范排版 → 规则检查 → 可选编译验证。

示例（写入业务模块）：
    python run.py --module <模块绝对路径，如 .../spring-taybct-module-business> \
        --tables t_vue_template --db-type pg --host 127.0.0.1 --port 5432 --database <库名> \
        --user postgres --password <密码或走 DB_PASSWORD> --author xijieyin --verify

示例（仅预览，不写入项目）：
    python run.py ... --dry-run

说明：
- 不传 --templates 时从 module 向上查找 spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3
- 不传 --base-package 时从模块的 *Application.java 探测包名
- 中间产物（model.json / ModelData.java / Render 编译产物 / 报告）放在缓存目录，
  默认 ~/.workbuddy/.cache/spring-taybct-mybatisx-maker/work/<模块名>/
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

from check_template import check as check_templates  # noqa: E402

CACHE_DIR = Path.home() / ".workbuddy" / ".cache" / "spring-taybct-mybatisx-maker"
TEMPLATE_REL = Path(
    "spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3"
)


def find_templates(module: Path, explicit: str) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_dir() else None
    for parent in [module, *module.parents]:
        cand = parent / TEMPLATE_REL
        if cand.is_dir():
            return cand
    return None


def detect_base_package(module: Path) -> str | None:
    java_root = module / "src" / "main" / "java"
    if not java_root.is_dir():
        return None
    for app in sorted(java_root.rglob("*Application.java")):
        m = re.search(r"^package\s+([\w.]+)\s*;", app.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m:
            return m.group(1)
    return None


def run_step(cmd: list[str], cwd: Path | None = None, desc: str = "") -> subprocess.CompletedProcess:
    if desc:
        print(f"[run] {desc}")
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None)


def java_tool(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"未找到 {name}，请确认 JDK 已安装并在 PATH 中")
    return exe


def main() -> int:
    ap = argparse.ArgumentParser(description="MyBatisX 生成 + 检查 + 阿里规范排版")
    ap.add_argument("--module", required=True, help="目标业务模块绝对路径，如 .../spring-taybct-module-business")
    ap.add_argument("--tables", required=True, help="表名，逗号分隔")
    ap.add_argument("--templates", default="", help="Controller-Service-Mapper-MP3 模板目录（默认自动查找）")
    ap.add_argument("--base-package", default="", help="业务模块基础包名（默认自动探测）")
    ap.add_argument("--author", default="xijieyin")
    ap.add_argument("--base-service", default="", help="可选：Service 额外继承基类的全限定名")
    ap.add_argument("--strip-prefix", default="t_", help="类名去掉的表名前缀，默认 t_")
    ap.add_argument("--db-type", choices=["pg", "mysql"], default="pg")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--database", required=True)
    ap.add_argument("--schema", default="public")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default=os.environ.get("DB_PASSWORD", ""))
    ap.add_argument("--work-dir", default="", help="中间产物目录（默认缓存目录/<模块名>）")
    ap.add_argument("--dry-run", action="store_true", help="只渲染并排版到预览目录，不写入项目模块")
    ap.add_argument("--verify", action="store_true", help="生成后执行 Gradle compileJava 编译验证")
    ap.add_argument("--no-jdt", action="store_true", help="跳过 JDT 格式化（不建议）")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖目标模块中已存在的同名生成文件")
    args = ap.parse_args()

    module = Path(args.module).resolve()
    if not (module / "src" / "main" / "java").is_dir():
        print(f"[run] 模块路径异常（缺少 src/main/java）: {module}", file=sys.stderr)
        return 2

    templates = find_templates(module, args.templates)
    if templates is None:
        print(f"[run] 未找到模板目录，请用 --templates 指定（期望相对路径: {TEMPLATE_REL}）", file=sys.stderr)
        return 2
    problems = check_templates(templates)
    if problems:
        print("[run] 模板未固化规则 1-12，已中止生成：", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print("[run] 请按 references/template-rules.md 修复模板后重试", file=sys.stderr)
        return 2

    base_package = args.base_package or detect_base_package(module)
    if not base_package:
        print("[run] 无法自动探测基础包名，请用 --base-package 指定（可从 *Application.java 的 package 得到）", file=sys.stderr)
        return 2
    print(f"[run] 模块: {module}")
    print(f"[run] 模板: {templates}")
    print(f"[run] 基础包: {base_package}")

    work_dir = Path(args.work_dir) if args.work_dir else CACHE_DIR / "work" / module.name
    work_dir.mkdir(parents=True, exist_ok=True)
    model_json = work_dir / "model.json"
    report_md = work_dir / "check-report.md"

    # 1. 读库
    rc = run_step(
        [
            sys.executable, str(SCRIPT_DIR / "dump_model.py"),
            "--db-type", args.db_type,
            "--host", args.host,
            "--port", str(args.port or (5432 if args.db_type == "pg" else 3306)),
            "--database", args.database,
            "--schema", args.schema,
            "--user", args.user,
            "--password", args.password,
            "--tables", args.tables,
            "--base-package", base_package,
            "--author", args.author,
            "--strip-prefix", args.strip_prefix,
            "--base-service", args.base_service,
            "--output", str(model_json),
        ],
        desc="读取数据库元数据...",
    ).returncode
    if rc != 0:
        print("[run] dump_model 失败", file=sys.stderr)
        return 2

    # 2. 生成 ModelData.java
    build_src = work_dir / "src"
    build_classes = work_dir / "classes"
    build_classes.mkdir(parents=True, exist_ok=True)
    rc = run_step(
        [sys.executable, str(SCRIPT_DIR / "emit_model.py"), str(model_json), "--out", str(build_src / "ModelData.java")]
    ).returncode
    if rc != 0:
        print("[run] emit_model 失败", file=sys.stderr)
        return 2

    # 3. 编译 Render.java
    deps_cp_file = CACHE_DIR / "classpath.txt"
    if not deps_cp_file.exists():
        run_step([sys.executable, str(SCRIPT_DIR / "prepare_deps.py")], desc="准备 FreeMarker/JDT 依赖...")
    deps_cp = [p for p in deps_cp_file.read_text(encoding="utf-8").split(os.pathsep) if p]
    render_src = SCRIPT_DIR / "java" / "Render.java"
    javac = java_tool("javac")
    rc = run_step(
        [
            javac, "-encoding", "UTF-8", "-cp", os.pathsep.join(deps_cp),
            "-d", str(build_classes), str(render_src), str(build_src / "ModelData.java"),
        ]
    ).returncode
    if rc != 0:
        print("[run] Render.java 编译失败", file=sys.stderr)
        return 2

    # 4. 渲染
    if args.dry_run:
        java_out = work_dir / "preview" / "java"
        xml_out = work_dir / "preview" / "resources"
    else:
        java_out = module / "src" / "main" / "java"
        xml_out = module / "src" / "main" / "resources"
        # 覆盖保护：已存在的同名文件必须先确认（--overwrite）
        model = json.loads(model_json.read_text(encoding="utf-8"))
        base_dir = java_out / Path(*base_package.split("."))
        conflicts: list[Path] = []
        for t in model["tables"]:
            cls = t["className"]
            cands = [
                base_dir / "domain" / f"{cls}.java",
                base_dir / "controller" / f"{cls}Controller.java",
                base_dir / "service" / f"I{cls}Service.java",
                base_dir / "service" / "impl" / f"{cls}ServiceImpl.java",
                base_dir / "mapper" / f"{cls}Mapper.java",
                base_dir / "dto" / "add" / f"{cls}AddDTO.java",
                base_dir / "dto" / "update" / f"{cls}UpdateDTO.java",
                base_dir / "dto" / "query" / "dto" / f"{cls}QueryDTO.java",
                base_dir / "dto" / "query" / "body" / f"{cls}QueryBody.java",
                base_dir / "poi" / "imp" / f"{cls}ImpDTO.java",
                base_dir / "poi" / "exp" / f"{cls}ExpVO.java",
                xml_out / "mapper" / f"{cls}Mapper.xml",
            ]
            conflicts.extend([c for c in cands if c.exists()])
        if conflicts and not args.overwrite:
            print("[run] 目标模块已存在以下同名文件，已中止（如确认覆盖请加 --overwrite）：", file=sys.stderr)
            for c in conflicts:
                print(f"  - {c}", file=sys.stderr)
            return 3
        if conflicts:
            print(f"[run] 将覆盖 {len(conflicts)} 个已存在的同名文件（--overwrite 已确认）")
    render_cp = os.pathsep.join(deps_cp + [str(build_classes)])
    proc = subprocess.run(
        [
            java_tool("java"), "-cp", render_cp, "Render",
            "--templates", str(templates),
            "--java-out", str(java_out),
            "--xml-out", str(xml_out),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        print("[run] Render 渲染失败", file=sys.stderr)
        return 2
    files = []
    for line in proc.stdout.splitlines():
        if line.startswith("[render] OK\t"):
            files.append(line.split("\t", 1)[1].strip())
    if not files:
        print(proc.stdout)
        print("[run] 渲染未产出任何文件", file=sys.stderr)
        return 2
    for f in files:
        print(f"[run] 生成 {f}")

    files_txt = work_dir / "files.txt"
    files_txt.write_text("\n".join(files) + "\n", encoding="utf-8")

    # 5. 阿里规范排版
    fmt_cmd = [sys.executable, str(SCRIPT_DIR / "format.py"), "--files", str(files_txt)]
    if args.no_jdt:
        fmt_cmd.append("--no-jdt")
    rc = run_step(fmt_cmd, desc="阿里规范排版（Javadoc / import / JDT / XML）...").returncode
    if rc != 0:
        print("[run] format 排版失败（生成文件已保留，可手动修复后重跑 format.py）", file=sys.stderr)
        return 2

    # 6. 规则检查
    check_cmd = [
        sys.executable, str(SCRIPT_DIR / "check_rules.py"),
        "--model", str(model_json),
        "--java-root", str(java_out),
        "--xml-root", str(xml_out),
        "--report", str(report_md),
    ]
    check_rc = run_step(check_cmd, desc="规则与排版检查...").returncode

    # 7. 可选编译验证
    compile_rc = 0
    if args.verify and not args.dry_run:
        gradle_root = None
        for parent in [module, *module.parents]:
            if (parent / "gradlew").exists() or (parent / "gradlew.bat").exists():
                gradle_root = parent
                break
        if gradle_root is None:
            print("[run] 未找到 gradlew，跳过编译验证；请手动执行模块编译", file=sys.stderr)
            compile_rc = 3
        else:
            rel = module.relative_to(gradle_root).as_posix()
            task = ":" + rel.replace("/", ":") + ":compileJava"
            if os.name == "nt":
                cmd = ["cmd", "/c", str(gradle_root / "gradlew.bat"), task, "--offline"]
            else:
                cmd = [str(gradle_root / "gradlew"), task, "--offline"]
            print(f"[run] 编译验证: gradle {task}")
            compile_rc = subprocess.run(cmd, cwd=str(gradle_root)).returncode
            print(f"[run] 编译结果: {'成功' if compile_rc == 0 else '失败'}")

    print("")
    print("========== 执行结果 ==========")
    print(f"生成文件数: {len(files)}")
    print(f"排版: 完成")
    print(f"规则检查: {'通过' if check_rc == 0 else '存在 FAIL，需按报告修复'}（报告: {report_md}）")
    if args.dry_run:
        print(f"预览目录: {java_out.parent}")
    if args.verify and not args.dry_run:
        print(f"编译验证: {'成功' if compile_rc == 0 else '失败（exit ' + str(compile_rc) + '）'}")
    print("下一步: AI 按 references/ai-review.md 复核检查报告并修复任何 FAIL/WARN，再交付。")
    if check_rc != 0:
        return 1
    if compile_rc not in (0, 3):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
