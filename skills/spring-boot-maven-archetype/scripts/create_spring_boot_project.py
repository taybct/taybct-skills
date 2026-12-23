#!/usr/bin/env python3
"""Create a Spring Boot project through Maven Archetype (mvn archetype:generate).

Bundled archetype: com.workbuddy.archetype:spring-boot-starter-archetype:1.0.0
Installs the bundled archetype into the local Maven repository on demand, then
runs `mvn archetype:generate` in non-interactive mode.

Only Python standard library is required.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ARCHETYPE_GROUP_ID = "com.workbuddy.archetype"
ARCHETYPE_ARTIFACT_ID = "spring-boot-starter-archetype"
ARCHETYPE_VERSION = "1.0.0"

DEFAULT_BOOT_VERSION = "4.2.0"
DEFAULT_JAVA_VERSION = "21"

JAVA_KEYWORDS = {
    "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char",
    "class", "const", "continue", "default", "do", "double", "else", "enum",
    "extends", "final", "finally", "float", "for", "goto", "if", "implements",
    "import", "instanceof", "int", "interface", "long", "native", "new",
    "package", "private", "protected", "public", "return", "short", "static",
    "strictfp", "super", "switch", "synchronized", "this", "throw", "throws",
    "transient", "try", "void", "volatile", "while", "true", "false", "null",
    "_", "var", "record", "sealed", "permits", "yield",
}

GITIGNORE = """target/
.idea/
*.iml
.vscode/
.DS_Store
*.log
"""


class CliError(Exception):
    """Raised for invalid arguments or missing external tools."""


def skill_root() -> Path:
    return Path(__file__).resolve().parent.parent


def configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def find_mvn() -> str:
    exe = shutil.which("mvn")
    if exe:
        return exe
    if os.name == "nt":
        candidate = shutil.which("mvn.cmd")
        if candidate:
            return candidate
    raise CliError(
        "未找到 Maven（mvn）命令。请先安装 Maven 3.8+ 并将其 bin 目录加入 PATH，然后重试。"
    )


def run(cmd: list[str], cwd: Path, mvn_label: str) -> subprocess.CompletedProcess:
    """Run a command, returning the completed process with merged text output."""
    try:
        return subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise CliError(f"无法执行 {mvn_label}：{exc}") from exc


def tail(text: str, lines: int = 40) -> str:
    rows = [r for r in (text or "").splitlines() if r.strip()]
    return "\n".join(rows[-lines:])


def validate_coordinates(args: argparse.Namespace) -> dict:
    artifact_id = args.artifact_id.strip()
    group_id = args.group_id.strip()
    version = args.version.strip()
    package = (args.package or "").strip()

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", artifact_id):
        raise CliError("artifactId 只能包含字母、数字、点、下划线和连字符，且以字母开头。")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)*", group_id):
        raise CliError("groupId 需为合法的点分标识，例如 com.example 或 com.acme.order。")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", version):
        raise CliError("version 格式不合法，例如 0.0.1-SNAPSHOT 或 1.0.0。")

    if not package:
        slug = re.sub(r"[^A-Za-z0-9]", "", artifact_id).lower()
        if not slug or slug[0].isdigit():
            slug = "app" + slug
        package = f"{group_id}.{slug}"

    parts = package.split(".")
    for part in parts:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part):
            raise CliError(f"package 不合法：{package}。每个包段需为合法 Java 标识符。")
        if part in JAVA_KEYWORDS:
            raise CliError(f"package 不合法：{package} 中包含 Java 关键字 '{part}'。")

    if not args.boot_version.strip():
        raise CliError("springBootVersion 不能为空。")
    if not re.fullmatch(r"\d+\.\d+\.\d+([.-][A-Za-z0-9]+)*", args.boot_version.strip()):
        raise CliError("--boot-version 应形如 4.2.0、3.5.6 或 4.2.0-M1。")
    if args.java_version < 17:
        raise CliError("Spring Boot 4.x 需要 Java 17 及以上，请将 --java-version 设为 17/21/25。")

    if args.archetype and not re.fullmatch(r"[^:\s]+:[^:\s]+:[^:\s]+", args.archetype.strip()):
        raise CliError("--archetype 需为 groupId:artifactId:version 三段式坐标。")

    extra_props: dict[str, str] = {}
    for item in args.define or []:
        if "=" not in item:
            raise CliError(f"--define 需为 KEY=VALUE，收到：{item}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise CliError(f"--define 需为 KEY=VALUE，收到：{item}")
        extra_props[key] = value

    return {
        "groupId": group_id,
        "artifactId": artifact_id,
        "version": version,
        "package": package,
        "javaVersion": str(args.java_version),
        "springBootVersion": args.boot_version.strip(),
        "extra": extra_props,
    }


def install_bundled_archetype(mvn: str, dry_run: bool) -> None:
    """Install the bundled archetype from a temporary copy to keep the skill dir clean."""
    src = skill_root() / "assets" / "spring-boot-starter-archetype"
    if not (src / "pom.xml").is_file():
        raise CliError(f"内置 archetype 资源缺失：{src}")

    tmp_dir = Path(tempfile.mkdtemp(prefix="sb-archetype-"))
    try:
        work = tmp_dir / "archetype"
        shutil.copytree(src, work, ignore=shutil.ignore_patterns("target"))
        cmd = [mvn, "-B", "-q", "install"]
        if dry_run:
            print(f"[dry-run] (cwd={work}) {' '.join(cmd)}")
            return
        result = run(cmd, cwd=work, mvn_label="mvn install（安装内置 archetype）")
        if result.returncode != 0:
            raise CliError(
                "安装内置 archetype 失败（mvn install）。Maven 输出：\n" + tail(result.stdout)
            )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def build_generate_command(
    mvn: str,
    coords: dict,
    archetype_coords: tuple[str, str, str],
    offline: bool,
    bundled: bool,
) -> list[str]:
    ag, aa, av = archetype_coords
    props = {
        "archetypeGroupId": ag,
        "archetypeArtifactId": aa,
        "archetypeVersion": av,
        "groupId": coords["groupId"],
        "artifactId": coords["artifactId"],
        "version": coords["version"],
        "package": coords["package"],
        "interactiveMode": "false",
    }
    if bundled:
        props["javaVersion"] = coords["javaVersion"]
        props["springBootVersion"] = coords["springBootVersion"]
    props.update(coords["extra"])

    cmd = [mvn, "-B"]
    if offline:
        cmd.append("-o")
    cmd.append("archetype:generate")
    for key, value in props.items():
        cmd.append(f"-D{key}={value}")
    return cmd


def list_tree(root: Path, max_entries: int = 40) -> list[str]:
    entries: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if "target" in rel.parts:
            continue
        if len(entries) >= max_entries:
            entries.append("...")
            break
        suffix = "/" if path.is_dir() else ""
        entries.append(f"{rel.as_posix()}{suffix}")
    return entries


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="create_spring_boot_project.py",
        description="通过 Maven Archetype 生成 Spring Boot 项目骨架。",
    )
    parser.add_argument("--artifact-id", required=True, help="项目名 / Maven artifactId，例如 order-service")
    parser.add_argument("--group-id", default="com.example", help="Maven groupId（默认 com.example）")
    parser.add_argument("--version", default="0.0.1-SNAPSHOT", help="项目版本（默认 0.0.1-SNAPSHOT）")
    parser.add_argument("--package", default="", help="根包名（默认 groupId + artifactId 去符号）")
    parser.add_argument("--java-version", type=int, default=int(DEFAULT_JAVA_VERSION), help="Java 版本（默认 21，最低 17）")
    parser.add_argument("--boot-version", default=DEFAULT_BOOT_VERSION, help=f"Spring Boot 版本（默认 {DEFAULT_BOOT_VERSION}）")
    parser.add_argument("--output-dir", default=".", help="项目父目录，项目生成在 <output-dir>/<artifactId>（默认当前目录）")
    parser.add_argument(
        "--archetype",
        default="",
        help="改用外部 archetype，格式 groupId:artifactId:version（默认使用内置 Spring Boot archetype）",
    )
    parser.add_argument("--define", action="append", default=[], metavar="KEY=VALUE", help="追加自定义 archetype 属性，可重复使用")
    parser.add_argument("--verify", action="store_true", help="生成后执行 mvn package 验证可编译、测试通过")
    parser.add_argument("--offline", action="store_true", help="以 Maven 离线模式运行")
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的 Maven 命令，不实际生成")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    configure_stdout()
    args = parse_args(argv)

    coords = validate_coordinates(args)
    mvn = find_mvn()

    output_dir = Path(args.output_dir).expanduser().resolve()
    project_dir = output_dir / coords["artifactId"]

    if project_dir.exists() and any(project_dir.iterdir()):
        raise CliError(
            f"目标目录已存在且非空：{project_dir}\n请更换 --artifact-id 或 --output-dir，或手动清理该目录后重试。"
        )

    if args.archetype:
        archetype_coords = tuple(args.archetype.split(":"))
        bundled = False
    else:
        archetype_coords = (ARCHETYPE_GROUP_ID, ARCHETYPE_ARTIFACT_ID, ARCHETYPE_VERSION)
        bundled = True
        install_bundled_archetype(mvn, args.dry_run)

    generate_cmd = build_generate_command(mvn, coords, archetype_coords, args.offline, bundled)
    if args.dry_run:
        print(f"[dry-run] (cwd={output_dir}) {' '.join(generate_cmd)}")
        if args.verify:
            print(f"[dry-run] (cwd={project_dir}) {mvn} -B package")
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)
    result = run(generate_cmd, cwd=output_dir, mvn_label="mvn archetype:generate")
    if result.returncode != 0:
        raise CliError("mvn archetype:generate 失败。Maven 输出：\n" + tail(result.stdout))

    if not project_dir.is_dir() or not (project_dir / "pom.xml").is_file():
        raise CliError(
            f"archetype 执行结束但未找到生成结果：{project_dir / 'pom.xml'}\nMaven 输出：\n{tail(result.stdout, 20)}"
        )

    gitignore = project_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(GITIGNORE, encoding="utf-8")

    summary = {
        "projectDir": str(project_dir),
        "groupId": coords["groupId"],
        "artifactId": coords["artifactId"],
        "version": coords["version"],
        "package": coords["package"],
        "javaVersion": coords["javaVersion"],
        "springBootVersion": coords["springBootVersion"],
        "archetype": ":".join(archetype_coords),
        "files": list_tree(project_dir),
    }

    if args.verify:
        verify = run([mvn, "-B", "package"], cwd=project_dir, mvn_label="mvn package")
        if verify.returncode != 0:
            summary["verify"] = "FAILED"
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            raise CliError("生成成功，但 mvn package 验证失败。Maven 输出：\n" + tail(verify.stdout))
        summary["verify"] = "PASSED"

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except CliError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
