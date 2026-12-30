#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把模板差异（A=旧版参照 → B=新版参照）以三方合并方式应用到用户项目。

三方语义（git merge-file）：
- A == B（框架未改）：不动用户文件（天然保留业务改动、轮换后的 ENC(...) 配置）。
- 用户 == A 且 A != B：直接更新为 B（用户未改过的模板文件自动升级）。
- 用户未改、B 删除该文件：删除（先备份）；用户改过而 B 删除：报 delete-conflict，不删。
- B 新增而用户无：直接添加；用户已有同名不同内容：报 add-conflict，B 内容写入报告目录 sidecar。
- 双方都改：文本走 git merge-file；冲突文件写入带 <<<<<<< 标记的内容（已备份）并列入 conflicts，退出码 2。
- 密钥文件（jwt.jks 等）永不覆盖；SQLite .db 永不覆盖（改走 SQL 迁移脚本）；二进制冲突只产出 sidecar 不覆盖。

安全门禁（--yes 写盘时）：
- 默认拒绝在主干分支（main/master/cloud/single/dev/develop）上直接写入（可用 --force-branch 覆盖）。
- 待修改文件若与当前 git 未提交改动重叠，默认拒绝写入（--force-branch 可覆盖，需用户明确同意）。
- 所有覆盖/删除前自动备份到 <项目>/.taybct/backup/upgrader-<时间戳>/。

用法:
  python three_way_apply.py --project-dir D:/proj --old-dir A --new-dir B            # dry-run 预演
  python three_way_apply.py --project-dir D:/proj --old-dir A --new-dir B --yes --json
"""
import argparse
import shutil
import tempfile
import time
from pathlib import Path

from upg_common import (
    emit, git_cmd, is_binary_bytes, is_db_file, is_key_file,
    protected_cfg, run_capture, setup_stdio, walk_rel_files,
)


LOCKFILE_NAMES = {"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lock", "bun.lockb"}
FE_SKIP_DIR_NAMES = {"node_modules", "dist", ".git", ".turbo", ".cache", ".vite", "coverage", ".taybct", "logs"}


def is_lockfile(rel_posix):
    return rel_posix.replace("\\", "/").rsplit("/", 1)[-1] in LOCKFILE_NAMES


def is_env_local(rel_posix):
    name = rel_posix.replace("\\", "/").rsplit("/", 1)[-1]
    return name.startswith(".env") and name.endswith(".local")


def walk_frontend_files(root):
    """前端模板遍历：跳过 node_modules/dist/.turbo 等产物，但保留源码 build/ 与 assets/ 目录。"""
    import os
    result = {}
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = [
            d for d in dirnames
            if d not in FE_SKIP_DIR_NAMES and not (rel_dir in (".", "") and d == ".idea")
        ]
        for fn in filenames:
            rel = fn if rel_dir in (".", "") else rel_dir + "/" + fn
            if fn in (".DS_Store", "Thumbs.db") or fn.endswith((".pyc", ".log")):
                continue
            result[rel] = Path(dirpath) / fn
    return result


def read_bytes(p):
    return Path(p).read_bytes() if p and Path(p).is_file() else None


def merge_text(user_bytes, base_bytes, new_bytes):
    with tempfile.TemporaryDirectory(prefix="taybct-mf-") as td:
        up = Path(td) / "project.txt"
        ap = Path(td) / "base.txt"
        bp = Path(td) / "template.txt"
        up.write_bytes(user_bytes)
        ap.write_bytes(base_bytes)
        bp.write_bytes(new_bytes)
        import subprocess
        proc = subprocess.run(
            ["git", "merge-file", "-p", "-L", "project", "-L", "base", "-L", "template", str(up), str(ap), str(bp)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
        )
        raw = proc.stdout or b""
        return proc.returncode, raw


def write_backup_and_file(project_root, backup_root, rel, content_bytes):
    target = project_root / rel
    if target.is_file():
        dest = backup_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content_bytes)


def remove_with_backup(project_root, backup_root, rel):
    target = project_root / rel
    if target.is_file():
        dest = backup_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest)
        target.unlink()


def main():
    setup_stdio()
    ap = argparse.ArgumentParser(description="模板三方合并（默认 dry-run）")
    ap.add_argument("--project-dir", required=True, help="用户项目根目录")
    ap.add_argument("--old-dir", required=True, help="旧版参照工程 A 根目录（base）")
    ap.add_argument("--new-dir", required=True, help="新版参照工程 B 根目录（theirs）")
    ap.add_argument("--backup-dir", help="自定义备份目录（默认 <项目>/.taybct/backup/upgrader-<时间戳>）")
    ap.add_argument("--report-dir", help="冲突 sidecar 报告目录（默认 <项目>/.taybct/upgrade-report）")
    ap.add_argument("--force-branch", action="store_true", help="允许在主干分支或存在重叠未提交改动时强行写入（须用户明确同意）")
    ap.add_argument("--preset", choices=["backend", "frontend"], default="backend",
                    help="预设模式：backend（默认，后端模板）或 frontend（前端底座：保留 build/ 目录、特殊处理 lockfile 与 .env.local）")
    ap.add_argument("--yes", action="store_true", help="真正写入项目（默认只预演）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        project_root = Path(args.project_dir).expanduser().resolve()
        old_root = Path(args.old_dir).expanduser().resolve()
        new_root = Path(args.new_dir).expanduser().resolve()
        for label, p in (("project-dir", project_root), ("old-dir", old_root), ("new-dir", new_root)):
            if not p.is_dir():
                raise RuntimeError("--%s 目录不存在: %s" % (label, p))
        if project_root == old_root or project_root == new_root or old_root == new_root:
            raise RuntimeError("project-dir / old-dir / new-dir 必须是三个互不相同的目录")

        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_root = Path(args.backup_dir).resolve() if args.backup_dir else project_root / ".taybct" / "backup" / ("upgrader-" + stamp)
        report_root = Path(args.report_dir).resolve() if args.report_dir else project_root / ".taybct" / "upgrade-report"
        sidecar_root = report_root / "sidecar"

        is_fe = args.preset == "frontend"
        walker = walk_frontend_files if is_fe else walk_rel_files
        files_a = walker(old_root)
        files_b = walker(new_root)
        files_u = walker(project_root)
        all_rels = sorted(set(files_a.keys()) | set(files_b.keys()))

        branch = ""
        if (project_root / ".git").exists():
            rc, b = git_cmd(project_root, "rev-parse", "--abbrev-ref", "HEAD")
            branch = b.strip() if rc == 0 else ""

        items = []
        planned_write_rels = set()
        for rel in all_rels:
            in_a = rel in files_a
            in_b = rel in files_b
            u_path = project_root / rel
            u_exists = u_path.is_file()
            ua = read_bytes(files_a.get(rel)) if in_a else None
            ub = read_bytes(files_b.get(rel)) if in_b else None
            uu = read_bytes(u_path) if u_exists else None

            status = ""
            content_to_write = None
            do_delete = False
            conflict_kind = None
            note = ""

            if is_key_file(rel):
                items.append({"file": rel, "status": "protected-key", "note": "密钥/证书文件受保护，永不覆盖"})
                continue
            if is_fe and is_env_local(rel):
                items.append({"file": rel, "status": "protected-env-local", "note": "本地环境变量覆盖文件（.env.*.local）受保护，永不覆盖"})
                continue
            if is_fe and is_lockfile(rel):
                # lockfile 绝不走文本冲突合并，避免 <<<<<<< 破坏 YAML/JSON；采用上游版本，后续 pnpm install 重新校准
                if not in_b:
                    status = "delete" if (u_exists and uu == ua) else ("already-absent" if not u_exists else "delete-conflict")
                    if status == "delete":
                        do_delete = True
                    elif status == "delete-conflict":
                        conflict_kind = "delete-conflict"
                        note = "上游移除了 lockfile，但本地有修改：保留不删，请确认包管理器策略"
                elif uu == ub:
                    status = "same"
                else:
                    status = "lockfile-update" if in_a else "add"
                    content_to_write = ub
                    note = "lockfile 直接采用上游版本（已备份本地旧版），合并后需执行包管理器 install 按 package.json 重新生成校准"
                item = {"file": rel, "status": status}
                if note:
                    item["note"] = note
                items.append(item)
                if do_delete or content_to_write is not None:
                    planned_write_rels.add(rel)
                continue
            if is_db_file(rel):
                if (ua != ub):
                    items.append({"file": rel, "status": "protected-db", "note": "SQLite/数据库文件不直接覆盖；结构变更请通过 migration_diff.py 的 SQL diff 走 SQL 迁移"})
                else:
                    items.append({"file": rel, "status": "same", "note": "数据库文件未变动"})
                continue

            if in_a and not in_b:
                if not u_exists:
                    status = "already-absent"
                elif uu == ua:
                    status = "delete"
                    do_delete = True
                else:
                    status = "delete-conflict"
                    conflict_kind = "delete-conflict"
                    note = "新版模板删除了该文件，但用户在本地修改过它：保留不删，请确认是否随新版移除"
            elif not in_a and in_b:
                if not u_exists:
                    status = "add"
                    content_to_write = ub
                elif uu == ub:
                    status = "same"
                else:
                    status = "add-conflict"
                    conflict_kind = "add-conflict"
                    note = "框架新增了同名文件，但用户本地已有不同内容：未覆盖，新版内容已存到 sidecar 供对比合并"
                    content_to_write = ub  # 仅用于 sidecar
            else:
                # in_a and in_b
                if ua == ub:
                    status = "same"
                elif not u_exists:
                    status = "user-deleted-skip"
                    note = "用户本地已删除该模板文件（新版有更新），尊重本地删除未恢复"
                elif uu == ub:
                    status = "same"
                    note = "用户文件已与新版一致"
                elif uu == ua:
                    status = "update"
                    content_to_write = ub
                else:
                    if is_binary_bytes(ua) or is_binary_bytes(ub) or is_binary_bytes(uu):
                        status = "binary-conflict"
                        conflict_kind = "binary-conflict"
                        note = "用户与框架都改动了同一二进制/压缩包文件：未覆盖，新版文件已存到 sidecar 供人工处理"
                        content_to_write = ub
                    else:
                        rc, merged = merge_text(uu, ua, ub)
                        if rc == 0:
                            status = "merge-clean"
                            content_to_write = merged
                        elif rc > 0:
                            status = "merge-conflict"
                            conflict_kind = "merge-conflict"
                            content_to_write = merged
                            note = "三方合并出现 %d 处冲突标记（<<<<<<<），已写入文件待解决（原文件已备份）" % rc
                        else:
                            status = "binary-conflict"
                            conflict_kind = "binary-conflict"
                            note = "git merge-file 执行失败：未覆盖原文件，新版已存到 sidecar"

            item = {"file": rel, "status": status}
            if note:
                item["note"] = note
            items.append(item)

            if status in ("add", "update", "merge-clean") or (content_to_write is not None and status == "merge-conflict"):
                planned_write_rels.add(rel)
            elif status == "delete":
                planned_write_rels.add(rel)

        summary = {}
        for it in items:
            summary[it["status"]] = summary.get(it["status"], 0) + 1
        conflicts = [it["file"] for it in items if "conflict" in it["status"]]

        out = {
            "ok": True,
            "dryRun": not args.yes,
            "applied": False,
            "projectDir": str(project_root),
            "oldDir": str(old_root),
            "newDir": str(new_root),
            "branch": branch,
            "summary": summary,
            "conflicts": conflicts,
            "conflictCount": len(conflicts),
            "backupDir": str(backup_root) if args.yes else "",
            "sidecarRoot": str(sidecar_root),
            "items": [it for it in items if it["status"] != "same"],
            "warnings": [],
        }

        # 分支与脏文件重叠门禁
        base_branches = set(protected_cfg().get("baseBranches", []))
        if branch and branch in base_branches and not args.force_branch:
            msg = "当前处于基线分支 %s：按规约请先用 prepare_branch.py 新建升级分支再写代码。" % branch
            if args.yes:
                raise RuntimeError(msg)
            out["warnings"].append(msg + "（dry-run 仅提示）")
        elif not branch:
            out["warnings"].append("项目没有 .git，修改前将依赖备份目录回滚；强烈建议先 git init + 基线 commit（prepare_branch.py --init-git）。")

        overlapping = []
        if (project_root / ".git").exists() and planned_write_rels:
            _, porcelain = git_cmd(project_root, "status", "--porcelain")
            dirty_paths = set()
            for ln in porcelain.splitlines():
                if len(ln) > 3:
                    pth = ln[3:].strip().strip('"')
                    if " -> " in pth:
                        pth = pth.split(" -> ")[-1]
                    dirty_paths.add(pth.replace("\\", "/"))
            overlapping = sorted(dirty_paths & planned_write_rels)
        if overlapping and not args.force_branch:
            if args.yes:
                raise RuntimeError("以下待修改文件存在未提交的本地改动，已拒绝写入（请先提交/stash 或确认后加 --force-branch）: %s" % overlapping[:15])
            out["warnings"].append("有 %d 个待修改文件与未提交改动重叠（--yes 时会被拦截）: %s" % (len(overlapping), overlapping[:10]))

        if not args.yes:
            emit(out, as_json=True)
            return 0

        # 执行写盘
        sidecar_count = 0
        for rel in sorted(planned_write_rels):
            item = next(i for i in items if i["file"] == rel)
            st = item["status"]
            if st == "delete":
                remove_with_backup(project_root, backup_root, rel)
            elif st == "merge-conflict":
                # 重新计算一次 merged 字节（不重复存内存大对象）
                _, merged = merge_text((project_root / rel).read_bytes(), (old_root / rel).read_bytes(), (new_root / rel).read_bytes())
                write_backup_and_file(project_root, backup_root, rel, merged)
            else:
                # 从 B 读取最终内容（add/update/merge-clean 中 merge-clean 需重算）
                if st == "merge-clean":
                    _, content = merge_text((project_root / rel).read_bytes(), (old_root / rel).read_bytes(), (new_root / rel).read_bytes())
                else:
                    content = (new_root / rel).read_bytes()
                write_backup_and_file(project_root, backup_root, rel, content)

        for it in items:
            if it["status"] in ("add-conflict", "binary-conflict"):
                rel = it["file"]
                b_file = new_root / rel
                if b_file.is_file():
                    dest = sidecar_root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(b_file, dest)
                    sidecar_count += 1

        out["applied"] = True
        out["sidecarFilesWritten"] = sidecar_count
        if conflicts:
            out["ok"] = False
            out["needsConflictResolution"] = True
            if is_fe:
                out["nextSteps"] = [
                    "在项目根搜索冲突标记（排除 node_modules 与 .taybct），逐个解决并删除 <<<<<<< 标记",
                    "重点核对 .env* 的后端接口地址/端口、.npmrc 私有 registry token 不被模板默认值覆盖；业务页面冲突优先保留业务逻辑",
                    "add-conflict / binary-conflict 对照 sidecarRoot 下的新版文件合并",
                    "冲突全部解决后执行包管理器 install（如 pnpm install）刷新 lockfile，再执行类型检查与 build 验证",
                ]
            else:
                out["nextSteps"] = [
                    "在项目根搜索冲突标记：grep -rn '<<<<<<<' --include='*'（排除 .taybct）",
                    "逐个解决冲突后删除标记；add-conflict / binary-conflict 对照 sidecarRoot 下的新版文件合并",
                    "处理完所有冲突后，再执行 python taybct.py upgrade --to <目标> 与后续验证",
                ]
            emit(out, as_json=True)
            return 2

        out["nextSteps"] = (
            [
                "执行包管理器 install（如 pnpm install）安装新依赖并校准 lockfile",
                "执行类型检查（如 pnpm web:ts-check / pnpm typecheck）与生产构建（如 pnpm web:build / pnpm build）验证",
                "对照上游 AGENTS.md/AGENT.md 与基线到新目标的 git log（尤其 BREAKING CHANGE）检查业务页面是否需要适配新范式",
            ] if is_fe else [
                "执行 python check-version-sync.py 与 python taybct.py upgrade --to <目标版本>（校准 spec 与 BOM 版本元数据）",
                "执行 python taybct.py doctor 与构建验证",
            ]
        )
        emit(out, as_json=True)
        return 0
    except Exception as exc:
        emit({"ok": False, "error": str(exc)}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
