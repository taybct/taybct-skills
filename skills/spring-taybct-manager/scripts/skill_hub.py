#!/usr/bin/env python3
"""spring-taybct-manager 子技能检查与按需安装工具。

仅管理 spring-taybct-manager 整合的 6 个业务开发与生命周期技能（不含 release 等范围外技能）：
  - spring-taybct-init
  - spring-taybct-code-maker
  - spring-taybct-MybatisX-maker
  - spring-taybct-upgrader
  - spring-taybct-packaging-tool
  - spring-taybct-uninstaller

常用用法:
  python skill_hub.py --check
  python skill_hub.py --check --json
  python skill_hub.py --list
  python skill_hub.py --install missing
  python skill_hub.py --install spring-taybct-init spring-taybct-uninstaller
  python skill_hub.py --install spring-taybct-code-maker --force   # 需用户确认，自动备份旧目录
"""
import argparse
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_REPO_URL = "https://gitee.com/taybct/taybct-skills.git"
DEFAULT_REF = "main"

SKILLS = {
    "spring-taybct-init": "初始化 spring-taybct 项目与环境，跑通 init → run → verify",
    "spring-taybct-code-maker": "按需求/文档生成前后端代码、建表测试数据、菜单权限、需求变更并重启预览",
    "spring-taybct-MybatisX-maker": "按数据库已有表生成纯后端 12 个 CRUD 文件并做阿里排版与规则检查",
    "spring-taybct-upgrader": "升级已有 spring-taybct 项目的框架版本与可选前端底座",
    "spring-taybct-packaging-tool": "打包后端 jar 与前端 dist，按手动/Docker/包仓库交付并生成部署方案文档",
    "spring-taybct-uninstaller": "按 init 台账删除 init 安装的项目并清理 AI 安装的环境与配置，保留用户原有环境",
}


def default_user_skills_dir() -> Path:
    return Path.home() / ".workbuddy" / "skills"


def default_backup_root() -> Path:
    # 放在技能扫描目录之外，避免备份目录被当成重复技能加载
    return Path.home() / ".workbuddy" / "skill-backups" / "spring-taybct-manager"


def find_skill(name: str, target_dir: Path, project_dir: Path = None):
    """返回 (installed, scope, path)；优先返回项目级安装，其次返回 target_dir 中的安装。"""
    candidates = []
    if project_dir is not None:
        candidates.append(("project", Path(project_dir) / ".workbuddy" / "skills" / name))
    candidates.append(("user", Path(target_dir) / name))
    for scope, skill_dir in candidates:
        skill_md = skill_dir / "SKILL.md"
        if skill_md.is_file():
            try:
                head = skill_md.read_text(encoding="utf-8", errors="replace")[:600]
            except OSError:
                head = ""
            if "name:" in head:
                return True, scope, str(skill_dir.resolve())
            return True, scope, str(skill_dir.resolve())
    # 若项目级存在但 target_dir 不是默认用户目录，也检查默认用户目录，方便发现全局安装
    default_dir = default_user_skills_dir() / name
    if default_dir.resolve() != (Path(target_dir) / name).resolve():
        if (default_dir / "SKILL.md").is_file():
            return True, "user-default", str(default_dir.resolve())
    return False, None, str((Path(target_dir) / name).resolve())


def check_skills(target_dir: Path, project_dir: Path) -> dict:
    items = []
    for name, desc in SKILLS.items():
        installed, scope, path = find_skill(name, target_dir, project_dir)
        items.append({
            "name": name,
            "description": desc,
            "installed": installed,
            "scope": scope,
            "path": path,
        })
    missing = [i["name"] for i in items if not i["installed"]]
    return {
        "target_dir": str(Path(target_dir).resolve()),
        "project_dir": str(Path(project_dir).resolve()) if project_dir else None,
        "installed_count": len(items) - len(missing),
        "total": len(items),
        "missing": missing,
        "skills": items,
    }


def print_check(report: dict) -> None:
    print("spring-taybct-manager 业务开发与生命周期子技能检查（用户目录: {}）".format(report["target_dir"]))
    for item in report["skills"]:
        mark = "OK" if item["installed"] else "MISSING"
        loc = " [{}] {}".format(item["scope"], item["path"]) if item["installed"] else " 未安装 -> 期望位置 {}".format(item["path"])
        print("  [{}] {}{}".format(mark, item["name"], loc))
        print("        {}".format(item["description"]))
    if report["missing"]:
        print("\n缺失 {} 个：{}".format(len(report["missing"]), ", ".join(report["missing"])))
        print("经用户同意后安装缺失项：python skill_hub.py --install missing")
    else:
        print("\n{} 个整合内子技能均已安装。".format(len(SKILLS)))


def resolve_install_targets(raw_names, report: dict, force: bool):
    if not raw_names:
        raise ValueError("请指定要安装的技能名，或使用 --install missing / --install all")

    selected = []
    if len(raw_names) == 1 and raw_names[0].lower() in ("missing", "all"):
        if raw_names[0].lower() == "all":
            selected = list(SKILLS.keys())
        else:
            selected = list(report["missing"])
    else:
        unknown = [n for n in raw_names if n not in SKILLS]
        if unknown:
            raise ValueError(
                "不支持的技能名：{}。本聚合技能仅管理：{}（不含 release 等范围外技能）".format(
                    ", ".join(unknown), ", ".join(SKILLS.keys())
                )
            )
        # 去重并保持顺序
        for n in raw_names:
            if n not in selected:
                selected.append(n)

    installed_map = {i["name"]: i for i in report["skills"]}
    to_install = []
    skipped = []
    for name in selected:
        if installed_map[name]["installed"] and not force:
            skipped.append(installed_map[name])
        else:
            to_install.append(name)
    return to_install, skipped


def run_cmd(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def sparse_fetch(skill_names, repo_url: str, ref: str, work_root: Path) -> Path:
    repo_dir = work_root / "repo"
    clone_cmd = [
        "git", "clone", "--depth", "1", "--branch", ref, "--no-tags",
        "--filter=blob:none", "--sparse", repo_url, str(repo_dir),
    ]
    res = run_cmd(clone_cmd)
    if res.returncode != 0:
        raise RuntimeError("git clone 失败（请检查网络/代理与分支名 {}）：\n{}".format(ref, (res.stderr or res.stdout).strip()))

    set_cmd = ["git", "-C", str(repo_dir), "sparse-checkout", "set"] + ["skills/" + n for n in skill_names]
    res = run_cmd(set_cmd)
    if res.returncode != 0:
        raise RuntimeError("git sparse-checkout 失败：\n{}".format((res.stderr or res.stdout).strip()))

    repo_skills = repo_dir / "skills"
    for name in skill_names:
        if not (repo_skills / name / "SKILL.md").is_file():
            raise RuntimeError("远端分支 {} 中未找到技能：skills/{}/SKILL.md".format(ref, name))
    return repo_skills


def install_skills(to_install, target_dir: Path, repo_url: str, ref: str, force: bool) -> dict:
    target_dir = Path(target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    installed_paths = {}
    backups = {}

    with tempfile.TemporaryDirectory(prefix="taybct-all-skill-") as tmp:
        repo_skills = sparse_fetch(to_install, repo_url, ref, Path(tmp))
        for name in to_install:
            src = repo_skills / name
            dst = target_dir / name
            if dst.exists():
                if not force:
                    raise RuntimeError("目标目录已存在（非 --force 模式不应走到这里）：{}".format(dst))
                ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
                backup_dir = default_backup_root() / ts / name
                backup_dir.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(str(dst), str(backup_dir))
                shutil.rmtree(str(dst))
                backups[name] = str(backup_dir)
            shutil.copytree(str(src), str(dst))
            if not (dst / "SKILL.md").is_file():
                raise RuntimeError("复制后校验失败，缺少 SKILL.md：{}".format(dst))
            installed_paths[name] = str(dst)

    return {"installed": installed_paths, "backups": backups}


def main() -> int:
    parser = argparse.ArgumentParser(description="spring-taybct-manager 子技能检查与按需安装工具（仅含 6 个整合内子技能）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="只读检查子技能安装状态（默认动作）")
    group.add_argument("--list", action="store_true", help="列出本聚合技能管理的 6 个子技能")
    group.add_argument("--install", nargs="+", metavar="NAME", help="安装指定技能名，或填 missing / all")
    parser.add_argument("--target-dir", default=str(default_user_skills_dir()),
                        help="用户级技能目录，默认 ~/.workbuddy/skills；项目级可传 <项目>/.workbuddy/skills")
    parser.add_argument("--project-dir", default=None,
                        help="同时检查该项目下的 .workbuddy/skills（默认取当前工作目录）")
    parser.add_argument("--force", action="store_true",
                        help="允许覆盖已安装技能（执行前须获用户确认；旧目录自动备份到 ~/.workbuddy/skill-backups/）")
    parser.add_argument("--repo-url", default=DEFAULT_REPO_URL, help="技能仓库地址，默认 Gitee taybct-skills")
    parser.add_argument("--ref", default=DEFAULT_REF, help="拉取分支，默认 main")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args()

    if args.list:
        data = [{"name": k, "description": v} for k, v in SKILLS.items()]
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print("spring-taybct-manager 管理的 6 个业务开发与生命周期子技能：")
            for item in data:
                print("  - {}: {}".format(item["name"], item["description"]))
        return 0

    project_dir = Path(args.project_dir) if args.project_dir else Path.cwd()
    target_dir = Path(args.target_dir)
    report = check_skills(target_dir, project_dir)

    if args.install:
        try:
            to_install, skipped = resolve_install_targets(args.install, report, args.force)
        except ValueError as exc:
            print("参数错误：{}".format(exc), file=sys.stderr)
            return 2

        result = {"requested_install": to_install, "skipped_installed": [s["name"] for s in skipped]}
        if to_install:
            try:
                res = install_skills(to_install, target_dir, args.repo_url, args.ref, args.force)
            except Exception as exc:
                print("安装失败：{}".format(exc), file=sys.stderr)
                return 1
            result.update(res)
        else:
            result.update({"installed": {}, "backups": {}})

        result["note"] = (
            "新安装/更新的技能在新开对话后可由 Skill 工具直接调用；当前会话若找不到该技能，"
            "可读取已安装目录下的 SKILL.md 并按其内容执行。"
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            if result["installed"]:
                print("已安装到 {}：".format(str(target_dir.resolve())))
                for name, p in result["installed"].items():
                    print("  + {} -> {}".format(name, p))
            if skipped:
                print("已安装而跳过（如需覆盖更新请用户确认后加 --force）：{}".format(
                    ", ".join(s["name"] for s in skipped)))
            for name, b in result["backups"].items():
                print("旧版本备份：{} -> {}".format(name, b))
            if not result["installed"]:
                print("没有需要新安装的技能。")
            print(result["note"])
        return 0

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_check(report)
    # 只读检查即使存在缺失也返回 0，缺失信息通过 missing 字段/文本表达
    return 0


if __name__ == "__main__":
    sys.exit(main())
