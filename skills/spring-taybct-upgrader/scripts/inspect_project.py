#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读识别 spring-taybct 项目类型、来源（git / archetype）、当前框架版本、坐标与 git 状态。

用法:
  python inspect_project.py --dir D:/path/to/project --json
"""
import argparse
import collections
import re
from pathlib import Path

from upg_common import (
    FRAMEWORK_URL_HINTS, emit, git_cmd, parse_pom_info, parse_semver,
    read_gradle_tools_version, read_spec, setup_stdio,
)


def detect_scaffold(root, pom_path, spec):
    fw = (spec.get("framework") or {}).get("scaffold")
    if fw in ("cloud", "single"):
        return fw, "spec/framework-spec.json"
    pom_text = pom_path.read_text(encoding="utf-8", errors="replace")
    modules = re.findall(r"<module>([^<]+)</module>", pom_text)
    if "gateway" in modules or (root / "gateway").is_dir() or (root / "_ini" / "nacos").is_dir():
        return "cloud", "目录/pom 模块推断（存在 gateway 或 _ini/nacos）"
    if "run" in modules or (root / "run").is_dir():
        return "single", "目录/pom 模块推断（存在 run 模块）"
    return "", "无法判定"


def is_framework_remote(url):
    low = (url or "").lower()
    if "spring-taybct-cloud" in low or "spring-taybct-single" in low:
        return True
    # 主共享仓 taybct/spring-taybct.git（需配合分支或 groupId 判断，单独标记）
    return bool(re.search(r"[/:]taybct/spring-taybct(\.git)?$", low))


def detect_package_hint(root, group_id):
    counter = collections.Counter()
    main_pkgs = []
    java_dirs = [p for p in root.glob("*/src/main/java") if p.is_dir()]
    for jd in java_dirs:
        for jf in list(jd.rglob("*.java"))[:300]:
            try:
                head = jf.read_text(encoding="utf-8", errors="ignore")[:4000]
            except OSError:
                continue
            m = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", head)
            if not m:
                continue
            pkg = m.group(1)
            if pkg.startswith("io.github.taybct"):
                continue
            if group_id and group_id != "io.github.taybct" and not pkg.startswith(group_id):
                continue
            parts = pkg.split(".")
            if len(parts) >= 3:
                counter[".".join(parts[:3])] += 1
            elif len(parts) >= 2:
                counter[".".join(parts[:2])] += 1
            if re.search(r"(?m)^\s*@SpringBootApplication\b", head):
                main_pkgs.append(pkg)
    candidates = []
    if group_id and group_id != "io.github.taybct":
        candidates.append(group_id)
    for pkg, _ in counter.most_common(5):
        if pkg not in candidates:
            candidates.append(pkg)
    for pkg in main_pkgs:
        if pkg not in candidates:
            candidates.append(pkg)
    return group_id or (candidates[0] if candidates else "com.example"), candidates[:6]


def inspect(root):
    root = Path(root).expanduser().resolve()
    warnings = []
    pom_path = root / "pom.xml"
    if not root.is_dir():
        raise RuntimeError("目录不存在: %s" % root)
    if not pom_path.is_file():
        raise RuntimeError("目录下缺少 pom.xml，不是有效的 Maven 工程根目录: %s" % root)

    pom = parse_pom_info(pom_path)
    gradle_tools_ver = read_gradle_tools_version(root)
    spec = read_spec(root)
    fw_spec = spec.get("framework") or {}
    scaffold, scaffold_source = detect_scaffold(root, pom_path, spec)

    tools_ver = pom["springTaybctToolsVersion"] or fw_spec.get("version") or ""
    current_version = tools_ver or gradle_tools_ver or pom["version"]

    # Git 状态
    has_git = (root / ".git").exists()
    git_info = {
        "hasGit": has_git, "branch": "", "detached": False, "commit": "",
        "currentTag": "", "localTags": [], "dirtyCount": 0, "dirtyFilesSample": [],
        "remotes": {}, "frameworkRemotes": [], "upstreamRemoteUrl": "",
    }
    if has_git:
        rc, out = git_cmd(root, "rev-parse", "--abbrev-ref", "HEAD")
        if rc == 0:
            git_info["branch"] = out.strip().splitlines()[-1].strip()
            git_info["detached"] = git_info["branch"] == "HEAD"
        _, sha = git_cmd(root, "rev-parse", "--short", "HEAD")
        git_info["commit"] = sha.strip() if rc == 0 else ""
        rc, tag_out = git_cmd(root, "describe", "--tags", "--exact-match", "HEAD")
        if rc == 0:
            git_info["currentTag"] = tag_out.strip()
        _, tags_out = git_cmd(root, "tag", "--list")
        tags = [t.strip() for t in tags_out.splitlines() if parse_semver(t.strip())]
        git_info["localTags"] = sorted(tags, key=parse_semver, reverse=True)[:15]
        _, st = git_cmd(root, "status", "--porcelain")
        dirty = [ln for ln in st.splitlines() if ln.strip()]
        git_info["dirtyCount"] = len(dirty)
        git_info["dirtyFilesSample"] = dirty[:30]
        _, rv = git_cmd(root, "remote", "-v")
        remotes = {}
        for ln in rv.splitlines():
            parts = ln.split()
            if len(parts) >= 2:
                remotes.setdefault(parts[0], parts[1])
        git_info["remotes"] = remotes
        git_info["frameworkRemotes"] = sorted({n for n, u in remotes.items() if is_framework_remote(u)})
        _, u = git_cmd(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if u.strip() and "fatal" not in u.lower():
            git_info["upstreamRemoteUrl"] = u.strip()

    has_fw_remote = bool(git_info["frameworkRemotes"])
    group_is_fw = pom["groupId"] == "io.github.taybct"

    # originMode 判定：
    # - git-framework：git 仓库且（有框架远端，或 groupId 仍是 io.github.taybct 且有本地框架 tag）→ 适合 git tag 合并
    # - archetype：无 .git，或 .git 为生成后自行 init 的（自定义 groupId 且无框架远端）→ 适合双版本 archetype 三方合并
    # - 用户把克隆项目改了 groupId 且改了 origin 的情况：提示 AI 与用户确认
    if has_git and (has_fw_remote or (group_is_fw and bool(git_info["localTags"]))):
        origin_mode = "git"
        if not has_fw_remote:
            warnings.append("有框架 git 历史但未找到框架远端 remote（origin 可能已改为业务仓库）；升级时将添加 upstream 指向官方仓库。")
    elif has_git:
        origin_mode = "archetype"
        git_info["customGitRepo"] = True
        if group_is_fw and not has_fw_remote:
            warnings.append("根 groupId 为 io.github.taybct 且无框架远端：可能是 origin 被替换的克隆项目，也可能是改过 groupId 的 archetype 项目；请与用户确认来源（决定走 git tag 合并还是 archetype 三方合并）。")
            origin_mode = "ambiguous-git"
    else:
        origin_mode = "archetype"

    default_pkg, pkg_candidates = detect_package_hint(root, pom["groupId"])

    taybct_py = root / "taybct.py"
    has_upgrade_cmd = False
    if taybct_py.is_file():
        has_upgrade_cmd = "cmd_upgrade" in taybct_py.read_text(encoding="utf-8", errors="ignore")

    missing_cli = [rel for rel in ("taybct.py", "spec/framework-spec.json") if not (root / rel).is_file()]
    if missing_cli:
        warnings.append("缺少 %s：当前项目尚未包含新版本地开发 CLI，升级到含 CLI 的版本后需重点验证 init/run/verify。" % "、".join(missing_cli))
    if git_info["dirtyCount"]:
        warnings.append("git 工作区有 %d 个未提交变更：新建升级分支或合并前请先让用户提交 / stash（或明确确认携带未提交变更）。" % git_info["dirtyCount"])
    if git_info["detached"]:
        warnings.append("当前处于 detached HEAD（%s），升级前会新建本地分支承接。" % (git_info["currentTag"] or git_info["commit"]))
    if tools_ver and gradle_tools_ver and tools_ver != gradle_tools_ver:
        warnings.append("pom.xml 与 gradle.properties 的框架版本不一致（%s vs %s），升级后必须运行 check-version-sync.py 核对。" % (tools_ver, gradle_tools_ver))
    if current_version and not parse_semver(current_version):
        warnings.append("当前框架版本格式非标准 x.y.z: %r" % current_version)

    return {
        "ok": True,
        "dir": str(root),
        "scaffold": scaffold,
        "scaffoldSource": scaffold_source,
        "originMode": origin_mode,
        "recommendedFlow": "git-tag-merge" if origin_mode == "git" else "archetype-pair-3way",
        "currentVersion": current_version,
        "currentVersionLine": ".".join(current_version.split(".")[:2]) if parse_semver(current_version) else "",
        "pom": pom,
        "gradleToolsVersion": gradle_tools_ver,
        "coords": {
            "groupId": pom["groupId"],
            "artifactId": pom["artifactId"],
            "projectVersion": pom["version"],
            "package": default_pkg,
            "packageCandidates": pkg_candidates,
        },
        "hasTaybctPy": taybct_py.is_file(),
        "hasUpgradeCommand": has_upgrade_cmd,
        "hasChangelog": (root / "spec" / "changelog.json").is_file(),
        "git": git_info,
        "warnings": warnings,
    }


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="只读探测 spring-taybct 项目升级上下文")
    ap.add_argument("--dir", default=".", help="项目根目录（默认当前目录）")
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认即输出 JSON，兼容保留）")
    args = ap.parse_args()
    try:
        emit(inspect(args.dir), as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
