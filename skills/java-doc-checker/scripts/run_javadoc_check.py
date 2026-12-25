#!/usr/bin/env python3
"""Run JavaDoc generation and produce a structured diagnostic report.

Uses only the Python standard library. Detects Maven / Gradle / plain javadoc,
executes the generation command (or parses an existing log via --log), and
writes Markdown + JSON reports with categorized problems and fix hints.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

# (category, regex, hint)
CATEGORIES = [
    ("annotation", r"@deprecated|@override|@see|@inheritdoc|annotation|lombok|deprecated item",
     "检查 @Deprecated 与 @deprecated 是否同步、注解处理器生成代码的文档，见 diagnostics §2"),
    ("encoding", r"unmappable character|illegal character|invalid character|encoding|malformed input|\\u[0-9a-fA-F]{4}",
     "统一源码/Javadoc 编码为 UTF-8，见 diagnostics §3.1"),
    ("html", r"bad use of|malformed html|unclosed|self-closing|html|&[a-z]+;|<[a-z]+>|tag not allowed|entity",
     "用 {@code ...} / {@literal ...} 包裹或转义 < > &，避免自闭合标签，见 diagnostics §1"),
    ("link", r"reference not found|cannot find|@link|@see|broken link|not found in|does not exist",
     "核对 @link/@see/@throws 引用目标与可见性，见 diagnostics §1"),
    ("tag-mismatch", r"@param .* (is not found|does not exist|not found)|unknown tag|tag .* not|expecting @param",
     "核对标签名与方法签名/标准标签，见 diagnostics §1"),
    ("missing-tag", r"no @param|no @return|no @throws|no @deprecated|no comment|missing",
     "补全缺失的描述与 @param/@return/@throws 标签，见 diagnostics §1"),
    ("syntax", r"malformed|illegal|expected|unexpected|syntax",
     "检查注释语法与标签格式，见 diagnostics §1"),
    ("build-config", r"package .* does not exist|error reading|failed to execute|classpath|plugin",
     "检查 javadoc 插件配置与 classpath，见 diagnostics §3"),
    ("doclint", r"doclint",
     "按 doclint 提示修复具体注释问题，禁止用 -Xdoclint:none 掩盖，见 diagnostics §1"),
]

LOCATION_RE = re.compile(
    r"^\s*(?:\[(?P<tag>ERROR|WARNING)\]\s*)?"
    r"(?P<path>(?:[A-Za-z]:)?[^\s]*\.java):(?P<line>\d+)(?:,\d+)?\]?:?\s*"
    r"(?P<level>error|warning):\s*(?P<msg>.*)$",
    re.IGNORECASE,
)
GENERIC_RE = re.compile(
    r"^\s*(?:\[(?P<tag>ERROR|WARNING)\]\s*|>\s*Task\s+\S+\s+FAILED\s*[: ]?|"
    r"(?P<level>error|warning):\s*)(?P<msg>.+)$",
    re.IGNORECASE,
)
NOISE_RE = re.compile(
    r"^(?:BUILD (SUCCESS|FAILURE)|Total time:|Finished at:|\[INFO\]|\[ERROR\] Failed to execute goal|"
    r"\[ERROR\] To see the full stack trace|\[ERROR\] Re-run Maven|\[ERROR\] Command line options:|"
    r"\* Try:|DONE|FAILURE:|Execution failed|What went wrong:|A problem occurred)",
    re.IGNORECASE,
)


def decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def classify(message: str) -> tuple[str, str]:
    low = message.lower()
    for name, pattern, hint in CATEGORIES:
        if re.search(pattern, low):
            return name, hint
    return "other", "查看 diagnostics 手册定位具体问题"


def parse_lines(text: str) -> list[dict]:
    issues: list[dict] = []
    seen: set[tuple] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or NOISE_RE.match(line):
            continue
        m = LOCATION_RE.match(line)
        if m:
            level = (m.group("level") or m.group("tag") or "error").lower()
            path = m.group("path")
            lineno = int(m.group("line"))
            msg = m.group("msg").strip()
        else:
            g = GENERIC_RE.match(line)
            if not g:
                continue
            level = (g.group("level") or g.group("tag") or "error").lower()
            path, lineno = "", None
            msg = g.group("msg").strip()
        if level not in ("error", "warning"):
            continue
        key = (path, lineno, level, msg)
        if key in seen:
            continue
        seen.add(key)
        category, hint = classify(msg)
        issues.append({
            "level": level,
            "category": category,
            "file": path,
            "line": lineno,
            "message": msg,
            "hint": hint,
        })
    return issues


def executable(repo: Path, wrapper: str | None = None) -> list[str] | None:
    """Return a runnable command prefix, preferring the project wrapper."""
    if os.name == "nt":
        candidates = [f"{wrapper}.cmd", f"{wrapper}.bat", wrapper] if wrapper else []
        candidates += ["mvn.cmd", "mvn.bat", "mvn"]
        for c in candidates:
            local = repo / c
            if local.is_file():
                return ["cmd", "/c", str(local)] if c.lower().endswith((".cmd", ".bat")) else [str(local)]
            if shutil.which(c):
                return ["cmd", "/c", c] if c.lower().endswith((".cmd", ".bat")) else [c]
    else:
        candidates = [wrapper, f"{wrapper}.cmd"] if wrapper else []
        candidates += ["mvn", "mvn.cmd"]
        for c in candidates:
            local = repo / c
            if local.is_file():
                return [str(local)]
            if shutil.which(c):
                return [c]
    return None


def gradle_executable(repo: Path) -> list[str] | None:
    if os.name == "nt":
        candidates = ["gradlew.cmd", "gradlew.bat", "gradle.cmd", "gradle"]
    else:
        candidates = ["gradlew", "gradlew.cmd", "gradle"]
    for c in candidates:
        local = repo / c
        if local.is_file():
            return ["cmd", "/c", str(local)] if c.lower().endswith((".cmd", ".bat")) else [str(local)]
        if shutil.which(c):
            return ["cmd", "/c", c] if c.lower().endswith((".cmd", ".bat")) else [c]
    return None


def detect_tool(repo: Path) -> str:
    if (repo / "pom.xml").exists():
        return "maven"
    if (repo / "build.gradle").exists() or (repo / "build.gradle.kts").exists():
        return "gradle"
    if any((repo / "src" / "main" / "java").rglob("*.java")):
        return "javadoc"
    return "unknown"


def build_command(repo: Path, tool: str, args: argparse.Namespace) -> list[str] | None:
    if tool == "maven":
        prefix = executable(repo, "mvnw" if (repo / ("mvnw.cmd" if os.name == "nt" else "mvnw")).exists() else None)
        if not prefix:
            return None
        goal = "javadoc:aggregate" if args.aggregate else "javadoc:javadoc"
        cmd = list(prefix) + ["-B", goal,
                              f"-Ddoclint=all",
                              f"-Dcharset={args.encoding}",
                              f"-Ddocencoding={args.encoding}",
                              f"-Dencoding={args.encoding}"]
        if args.offline:
            cmd.insert(2, "-o")
        return cmd
    if tool == "gradle":
        prefix = gradle_executable(repo)
        if not prefix:
            return None
        cmd = list(prefix) + ["javadoc", "--console=plain"]
        if args.offline:
            cmd.append("--offline")
        return cmd
    if tool == "javadoc":
        prefix = executable(repo)
        if not prefix:
            return None
        sources = [str(p) for p in sorted((repo / "src" / "main" / "java").rglob("*.java"))]
        if not sources:
            return None
        cmd = list(prefix) + ["-Xdoclint:all", "-encoding", args.encoding,
                              "-docencoding", args.encoding, "-charset", args.encoding,
                              "-d", str(repo / "target" / "site" / "apidocs")]
        out = repo / "target" / "javadoc-sources.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(sources), encoding="utf-8")
        return cmd + [f"@{out}"]
    return None


def write_reports(report: dict, out_md: Path | None, out_json: Path | None) -> None:
    issues = report["issues"]
    errors = [i for i in issues if i["level"] == "error"]
    warnings = [i for i in issues if i["level"] == "warning"]
    by_cat = Counter(i["category"] for i in issues)

    lines = [
        "# JavaDoc 生成检查报告",
        "",
        f"- 生成时间：{report['timestamp']}",
        f"- 仓库：`{report['repo']}`",
        f"- 构建工具：`{report['tool']}`",
        f"- 执行命令：`{report['command']}`",
        f"- 耗时：{report['duration_seconds']}s；退出码：`{report['exit_code']}`",
        f"- 结果：**{len(errors)} error / {len(warnings)} warning**",
        "",
        "## 分类统计",
        "",
        "| 分类 | 数量 |",
        "|---|---:|",
    ]
    for cat, count in by_cat.most_common():
        lines.append(f"| {cat} | {count} |")
    if not by_cat:
        lines.append("| 无 | 0 |")

    lines += ["", "## 问题明细", ""]
    if not issues:
        lines.append("未发现 JavaDoc 报错或警告。")
    else:
        lines.append("| 级别 | 分类 | 文件 | 行 | 消息 | 修复建议 |")
        lines.append("|---|---|---|---:|---|---|")
        for item in issues[:200]:
            loc = f"{item['file']}:{item['line']}" if item["line"] else item["file"]
            msg = item["message"].replace("|", "\\|")
            hint = item["hint"].replace("|", "\\|")
            lines.append(f"| {item['level']} | {item['category']} | {loc} | {item['line'] or '-'} | {msg} | {hint} |")
        if len(issues) > 200:
            lines.append(f"\n> 仅展示前 200 条，完整清单见 JSON 报告（共 {len(issues)} 条）。")

    lines += [
        "",
        "## 后续处理",
        "",
        "1. 若存在 error 或需修复的 warning：先从基线分支新建本地修复分支（`fix/javadoc-docs`），禁止在基线分支直接改文件。",
        "2. 在修复分支上按 `references/javadoc-diagnostics.md` 逐项修复并重跑本脚本，直到 error 清零。",
        "3. 合并远端基线分支最新代码，确认无冲突后再合并回基线分支并验证。",
        "",
    ]
    if out_md:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text("\n".join(lines), encoding="utf-8")

    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check JavaDoc generation and report diagnostics.")
    parser.add_argument("--repo", default=".", help="Repository root (default: current directory)")
    parser.add_argument("--tool", choices=["auto", "maven", "gradle", "javadoc"], default="auto")
    parser.add_argument("--aggregate", action="store_true", help="Use Maven javadoc:aggregate")
    parser.add_argument("--offline", action="store_true", help="Run Maven/Gradle offline")
    parser.add_argument("--encoding", default="UTF-8", help="Source/doc encoding (default: UTF-8)")
    parser.add_argument("--timeout", type=int, default=900, help="Command timeout in seconds")
    parser.add_argument("--log", help="Parse an existing log file instead of executing JavaDoc")
    parser.add_argument("--out", help="Markdown report path")
    parser.add_argument("--json-out", help="JSON report path")
    parser.add_argument("--fail-on-warning", action="store_true", help="Exit non-zero on warnings too")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    tool = detect_tool(repo) if args.tool == "auto" else args.tool
    cmd_str = ""
    exit_code = 0
    duration = 0.0
    log_text = ""

    if args.log:
        log_path = Path(args.log).resolve()
        if not log_path.is_file():
            print(f"Log file not found: {log_path}", file=sys.stderr)
            return 2
        log_text = decode(log_path.read_bytes())
        cmd_str = f"(parse existing log: {log_path})"
    else:
        if tool == "unknown":
            print("Cannot detect Maven/Gradle/Java sources in repository.", file=sys.stderr)
            return 2
        cmd = build_command(repo, tool, args)
        if not cmd:
            print(f"Build tool '{tool}' is not available on PATH.", file=sys.stderr)
            return 2
        cmd_str = subprocess.list2cmdline(cmd)
        started = time.time()
        try:
            proc = subprocess.run(
                cmd, cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=args.timeout, check=False,
            )
            log_text = decode(proc.stdout)
            exit_code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            log_text = decode(exc.output or b"") + f"\n[ERROR] JavaDoc generation timed out after {args.timeout}s"
            exit_code = 124
        duration = round(time.time() - started, 2)

    issues = parse_lines(log_text)
    errors = sum(1 for i in issues if i["level"] == "error")
    warnings = sum(1 for i in issues if i["level"] == "warning")
    report = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "repo": str(repo),
        "tool": tool,
        "command": cmd_str,
        "duration_seconds": duration,
        "exit_code": exit_code,
        "error_count": errors,
        "warning_count": warnings,
        "category_counts": dict(Counter(i["category"] for i in issues)),
        "issues": issues,
    }
    write_reports(report, Path(args.out) if args.out else None,
                  Path(args.json_out) if args.json_out else None)

    print(f"JavaDoc check: {errors} error / {warnings} warning (exit={exit_code}, tool={tool})")
    for item in issues[:30]:
        loc = f"{item['file']}:{item['line']}" if item["line"] else item["file"]
        print(f"  [{item['level']}] {item['category']} {loc}: {item['message']}")
    if len(issues) > 30:
        print(f"  ... {len(issues) - 30} more; see report.")
    if args.out:
        print(f"Report: {args.out}")
    if args.json_out:
        print(f"JSON:   {args.json_out}")

    if errors or exit_code not in (0,):
        return 1
    if warnings and args.fail_on_warning:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
