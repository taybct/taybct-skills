#!/usr/bin/env python3
"""按前端项目要求，通过 nvm 安装/切换 Node 版本并激活包管理器（pnpm/yarn/npm）。

默认只打印计划（dry-run），不执行安装；只有显式传入 --yes 才执行。
流程：
  1. 读取前端项目的 engines.node / packageManager（来自 frontend_info.inspect_frontend）；
  2. 当前 Node 缺失或版本不符时，用 nvm 安装并切换到满足要求的 Node 版本；
  3. 用 corepack 激活项目要求的 pnpm/yarn（无 corepack 时退回 npm install -g）。

用法:
  python setup_frontend_env.py --dir D:/dev/frontend/app --json
  python setup_frontend_env.py --dir D:/dev/frontend/app --yes --json
  python setup_frontend_env.py --dir D:/dev/frontend/app --node-version 20 --yes --json
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import frontend_info  # noqa: E402

LTS_MAJORS = (24, 22, 20, 18, 16)


def detect_os():
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def run_cmd(cmd, timeout=600):
    cmd = [str(x) for x in cmd]
    try:
        if os.name == "nt" and cmd:
            resolved = shutil.which(cmd[0]) or cmd[0]
            cmd[0] = resolved
            if resolved.lower().endswith((".cmd", ".bat")):
                cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", resolved] + cmd[1:]
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "")
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, "未找到命令: %s" % (cmd[0] if cmd else "")
    except Exception as exc:
        return -1, str(exc)


def tail_lines(text, count=20):
    return "\n".join((text or "").strip().splitlines()[-count:])


def windows_nvm_bin(name):
    """在 Windows 上优先返回 nvm 当前版本符号链接目录下的命令，避免命中 PATH 上其他 Node。"""
    symlink = os.environ.get("NVM_SYMLINK")
    if symlink:
        base = Path(symlink)
        for suffix in (".exe", ".cmd", ".bat", ""):
            cand = base / (name + suffix)
            if cand.is_file():
                return str(cand)
    return shutil.which(name) or ""


def nvm_source_snippet(nvm):
    script = (nvm.get("path") or "").replace('"', '\\"')
    return 'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"; [ -s "%s" ] && . "%s" >/dev/null 2>&1' % (script, script)


def choose_node_target(spec, override=""):
    """根据 engines.node 选择要安装的 Node 版本/主版本；override 优先。"""
    if override:
        return override, "用户指定 --node-version %s" % override
    spec = (spec or "").strip()
    if not spec:
        return "lts", "未声明 engines.node，安装最新 LTS"
    if re.match(r"^\d+\.\d+\.\d+$", spec):
        return spec, "engines.node 指定精确版本 %s" % spec
    m_major = re.match(r"^(?:\^|~|=|>=|<=|>|<)?\s*v?(\d+)", spec)
    if not m_major:
        return "lts", "无法解析 engines.node（%s），安装最新 LTS" % spec
    pinned = (
        re.match(r"^(?:\^|~|=)\s*v?\d+", spec)
        or re.match(r"^v?\d+(?:\.\d+){0,2}$", spec)
        or re.match(r"^v?\d+\.(?:x|\*)$", spec)
    )
    major = m_major.group(1)
    if pinned:
        return major, "engines.node 锁定 Node %s.x" % major
    for candidate in LTS_MAJORS:
        if frontend_info.satisfies("%d.0.0" % candidate, spec):
            return str(candidate), "选择满足 engines.node（%s）的 LTS 主版本 %s" % (spec, candidate)
    return major, "未匹配到 LTS，按 engines.node 起始主版本 %s" % major


def build_plan(info, nvm, os_kind, node_override, pm_override):
    warnings = []
    current = info.get("node") or ""
    required_spec = info.get("node_required") or ""
    if node_override:
        node_target, node_reason = choose_node_target(required_spec, node_override)
        node_action = "install"
    elif info.get("node_ok") and current:
        node_target, node_reason = "", "当前 Node %s 已满足要求%s" % (
            current, "（%s）" % required_spec if required_spec else "")
        node_action = "none"
    else:
        node_target, node_reason = choose_node_target(required_spec)
        node_action = "install"

    pm = pm_override if pm_override and pm_override != "auto" else info["package_manager"]
    spec = ""
    if pm == info["package_manager"]:
        spec = info.get("package_manager_required") or ""
    if pm == "npm":
        pm_action, pm_reason, spec = "none", "使用 Node 自带 npm", ""
    elif pm == "bun":
        if (info.get("tools") or {}).get("bun", {}).get("available"):
            pm_action, pm_reason = "none", "bun 已安装"
        else:
            pm_action, pm_reason = "manual", "bun 不由 corepack 管理，请按项目文档单独安装 bun"
    else:
        if not spec or not spec.startswith(pm + "@"):
            spec = "%s@latest" % pm
        if node_action == "install":
            pm_action, pm_reason = "activate", "切换 Node 后需为新版本激活 %s" % spec
        elif info.get("package_manager_ok") and (info.get("tools") or {}).get(pm, {}).get("available"):
            pm_action, pm_reason = "none", "%s %s 已满足项目要求" % (
                pm, info.get("package_manager_version") or "")
        else:
            pm_action, pm_reason = "activate", "安装/激活项目要求的包管理器 %s" % spec

    need_nvm = bool(node_action == "install" and not nvm.get("available"))
    steps = []
    if node_action == "install":
        if os_kind == "windows":
            exe = nvm.get("path") or "nvm.exe"
            steps.append("nvm install %s" % node_target)
            steps.append("nvm use %s" % node_target)
        else:
            install_expr = "nvm install --lts && nvm use --lts" if node_target == "lts" else \
                "nvm install %s && nvm use %s" % (node_target, node_target)
            steps.append("nvm install %s（经 %s 加载 nvm）" % (node_target, nvm.get("path") or "nvm.sh"))
            steps.append(install_expr + " && nvm alias default \"$(nvm current)\"")
    if pm_action == "activate":
        if pm == "pnpm" or pm == "yarn":
            if os_kind == "windows":
                steps.append("corepack enable")
                steps.append("corepack prepare %s --activate" % spec)
            else:
                steps.append("corepack enable && corepack prepare %s --activate（在已切换的 Node 环境下）" % spec)
            steps.append("%s --version" % pm)
    if not nvm.get("available"):
        warnings.append(
            "未安装 nvm（Node 版本管理器）：建议优先安装 nvm（python scripts/install_env.py --component nvm）再继续"
        )
    return {
        "node": {
            "current": current,
            "required": required_spec,
            "action": node_action,
            "target": node_target,
            "reason": node_reason,
        },
        "package_manager": {
            "name": pm,
            "spec": spec,
            "action": pm_action,
            "reason": pm_reason,
        },
        "need_nvm": need_nvm,
        "steps": steps,
        "warnings": warnings,
    }


def _fail(message, logs=None, detail="", **extra):
    data = {"ok": False, "error": message, "detail": detail, "logs": logs or []}
    data.update(extra)
    return data


def execute_node_install(plan, nvm, os_kind, logs):
    target = plan["node"]["target"]
    node_after = ""
    if os_kind == "windows":
        exe = nvm["path"]
        rc, out = run_cmd([exe, "install", target], timeout=900)
        logs.append({"cmd": "nvm install %s" % target, "rc": rc, "output": tail_lines(out)})
        if rc != 0:
            return _fail("nvm install %s 失败" % target, logs, tail_lines(out, 20))
        use_target = target
        if target == "lts":
            m = re.search(r"v?(\d+\.\d+\.\d+)", out or "")
            if m:
                use_target = m.group(1)
        rc, out = run_cmd([exe, "use", use_target], timeout=120)
        logs.append({"cmd": "nvm use %s" % use_target, "rc": rc, "output": tail_lines(out)})
        if rc != 0:
            lower = (out or "").lower()
            tip = ""
            if any(k in lower for k in ("privilege", "elevat", "administrator", "symbolic link", "access is denied")):
                tip = ("nvm-windows 切换版本需要管理员权限或开启 Windows 开发者模式（设置 → 开发者选项 → 开发人员模式）；"
                       "请以管理员身份打开终端后重试，或手动执行 nvm use %s" % use_target)
            return _fail("nvm use %s 失败：%s" % (use_target, tip or tail_lines(out, 20)), logs, tail_lines(out, 20))
        node_bin = windows_nvm_bin("node")
        node_after = ""
        if node_bin:
            rc, out = run_cmd([node_bin, "-v"], timeout=20)
            m = re.search(r"v?(\d+\.\d+\.\d+)", out or "")
            node_after = m.group(1) if m else ""
        if not node_after:
            rc_list, list_out = run_cmd([exe, "list"], timeout=30)
            m = re.search(r"\*\s*v?(\d+\.\d+\.\d+)", list_out or "")
            if rc_list == 0 and m:
                node_after = m.group(1)
        return {"ok": True, "node_after": node_after}

    script = "%s; " % nvm_source_snippet(nvm)
    if target == "lts":
        script += "nvm install --lts && nvm use --lts && nvm alias default \"$(nvm current)\" && node -v"
    else:
        script += "nvm install %s && nvm use %s && nvm alias default \"$(nvm current)\" && node -v" % (target, target)
    logs.append({"cmd": "bash -c \"%s\"" % script, "rc": None})
    rc, out = run_cmd(["bash", "-c", script], timeout=900)
    logs[-1]["rc"] = rc
    logs[-1]["output"] = tail_lines(out)
    if rc != 0:
        return _fail("nvm 安装/切换 Node %s 失败" % target, logs, tail_lines(out, 20))
    matches = re.findall(r"v?(\d+\.\d+\.\d+)", out or "")
    node_after = matches[-1] if matches else ""
    return {"ok": True, "node_after": node_after}


def execute_pm_activate(plan, info, nvm, os_kind, node_version, logs):
    pm = plan["package_manager"]["name"]
    spec = plan["package_manager"]["spec"]
    pm_after = ""

    if os_kind != "windows":
        parts = []
        if nvm.get("available") and node_version:
            parts.append(nvm_source_snippet(nvm))
            parts.append("nvm use %s >/dev/null 2>&1 || true" % node_version)
        parts.append(
            "if command -v corepack >/dev/null 2>&1; then corepack enable && corepack prepare %s --activate; "
            "else npm install -g %s; fi" % (spec, spec)
        )
        parts.append("%s --version" % pm)
        script = "; ".join(parts)
        logs.append({"cmd": "bash -c \"%s\"" % script, "rc": None})
        rc, out = run_cmd(["bash", "-c", script], timeout=600)
        logs[-1]["rc"] = rc
        logs[-1]["output"] = tail_lines(out)
        if rc != 0:
            return _fail("激活包管理器 %s 失败" % spec, logs, tail_lines(out, 20))
        matches = re.findall(r"(\d+\.\d+\.\d+)", out or "")
        pm_after = matches[-1] if matches else ""
        return {"ok": True, "pm_after": pm_after}

    corepack = windows_nvm_bin("corepack")
    if corepack:
        for label, cmd in (
            ("corepack enable", [corepack, "enable"]),
            ("corepack prepare %s --activate" % spec, [corepack, "prepare", spec, "--activate"]),
        ):
            rc, out = run_cmd(cmd, timeout=300)
            logs.append({"cmd": label, "rc": rc, "output": tail_lines(out)})
            if rc != 0:
                return _fail("%s 失败" % label, logs, tail_lines(out, 20))
    else:
        npm = windows_nvm_bin("npm")
        if not npm:
            return _fail("未找到 corepack 与 npm，无法激活 %s" % spec, logs)
        label = "npm install -g %s" % spec
        rc, out = run_cmd([npm, "install", "-g", spec], timeout=600)
        logs.append({"cmd": label, "rc": rc, "output": tail_lines(out)})
        if rc != 0:
            return _fail("%s 失败" % label, logs, tail_lines(out, 20))

    pm_bin = windows_nvm_bin(pm)
    if pm_bin:
        rc, out = run_cmd([pm_bin, "--version"], timeout=30)
        logs.append({"cmd": "%s --version" % pm, "rc": rc, "output": tail_lines(out)})
        if rc == 0 and out.strip():
            m = re.search(r"(\d+\.\d+\.\d+)", out)
            pm_after = m.group(1) if m else out.strip().splitlines()[0].strip()
    return {"ok": True, "pm_after": pm_after}


def main(argv=None):
    parser = argparse.ArgumentParser(description="通过 nvm 安装/切换前端所需 Node 版本并激活包管理器（默认只打印计划）")
    parser.add_argument("--dir", required=True, help="前端项目文件夹")
    parser.add_argument("--node-version", default="", help="覆盖目标 Node 版本/主版本（如 20、20.11.1、lts）")
    parser.add_argument("--package-manager", default="auto", choices=("auto", "pnpm", "yarn", "npm", "bun"),
                        help="覆盖包管理器（默认按项目 packageManager/lockfile 自动判断）")
    parser.add_argument("--yes", action="store_true", help="确认执行计划（执行 nvm 安装与包管理器激活）")
    parser.add_argument("--record", default="", help="AI 操作记录 id/路径（执行成功后自动写入留痕）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    os_kind = detect_os()

    def emit(payload, code=0):
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            if not payload.get("ok"):
                print("[ERROR] %s" % payload.get("error"))
                if payload.get("detail"):
                    print(payload["detail"])
            else:
                print("前端目录: %s" % payload.get("dir"))
                node = payload.get("node") or {}
                pm = payload.get("package_manager") or {}
                print("Node: 当前 %s，要求 %s，计划 %s（%s）" % (
                    node.get("current") or "未安装", node.get("required") or "未限定",
                    node.get("action"), node.get("reason")))
                print("包管理器: %s %s，计划 %s（%s）" % (
                    pm.get("name"), pm.get("spec") or "", pm.get("action"), pm.get("reason")))
                for step in payload.get("steps") or []:
                    print("  [计划] %s" % step)
                if payload.get("executed"):
                    after = payload.get("after") or {}
                    print("执行完成: Node %s，%s %s" % (
                        after.get("node") or "未知", pm.get("name"), after.get("package_manager") or "未知"))
                elif payload.get("next_steps"):
                    print("以上为计划；确认后加 --yes 执行。")
                for warning in payload.get("warnings") or []:
                    print("[WARN] %s" % warning)
                for step in payload.get("next_steps") or []:
                    print("下一步: %s" % step)
        return code

    try:
        info = frontend_info.inspect_frontend(args.dir)
    except Exception as exc:
        return emit({"ok": False, "dir": args.dir, "error": "前端目录探测失败：%s" % exc}, 1)

    nvm = frontend_info.detect_nvm()
    plan = build_plan(info, nvm, os_kind, args.node_version.strip(), args.package_manager)
    base = {
        "ok": True,
        "dir": info["dir"],
        "os": os_kind,
        "nvm": nvm,
        "node": plan["node"],
        "package_manager": plan["package_manager"],
        "steps": plan["steps"],
        "warnings": plan["warnings"],
        "executed": False,
        "logs": [],
        "after": {},
        "next_steps": [],
    }

    if plan["need_nvm"]:
        base.update({
            "ok": False,
            "need_nvm": True,
            "error": "未安装 nvm：先用 nvm 安装/切换 Node（当前 %s，要求 %s），请先安装 nvm 后重试" % (
                info.get("node") or "未安装", info.get("node_required") or "未限定"),
            "next_steps": [
                "先安装 nvm：python scripts/install_env.py --component nvm --dry-run",
                "征得同意后：python scripts/install_env.py --component nvm --yes",
                "重新打开终端/AI 会话后重跑本脚本：python scripts/setup_frontend_env.py --dir \"%s\" --json" % info["dir"],
            ],
        })
        return emit(base, 2)

    if not plan["steps"]:
        base["next_steps"] = ["当前 Node 与包管理器已满足项目要求，无需安装"]
        return emit(base, 0)

    if not args.yes:
        base["next_steps"] = [
            "确认后执行：python scripts/setup_frontend_env.py --dir \"%s\" --yes --json" % info["dir"]
        ]
        return emit(base, 0)

    if not nvm.get("available") and plan["node"]["action"] == "install":
        base.update({"ok": False, "need_nvm": True, "error": "未安装 nvm，无法安装/切换 Node 版本"})
        return emit(base, 2)

    logs = []
    node_after = info.get("node") or ""
    if plan["node"]["action"] == "install":
        res = execute_node_install(plan, nvm, os_kind, logs)
        if not res.get("ok"):
            base.update(res)
            base["executed"] = True
            base["logs"] = logs
            return emit(base, 1)
        node_after = res.get("node_after") or node_after

    pm_after = info.get("package_manager_version") or ""
    if plan["package_manager"]["action"] == "activate":
        res = execute_pm_activate(plan, info, nvm, os_kind, node_after, logs)
        if not res.get("ok"):
            base.update(res)
            base["executed"] = True
            base["logs"] = logs
            return emit(base, 1)
        pm_after = res.get("pm_after") or pm_after

    base["executed"] = True
    base["logs"] = logs
    base["after"] = {"node": node_after, "package_manager": pm_after}
    if args.record:
        try:
            import ai_record
            if plan["node"]["action"] == "install":
                node_target = plan["node"].get("target") or node_after
                ai_record.safe_append_event(
                    args.record, category="env", action="node-install",
                    target="node@%s" % node_target, by_ai=True, pre_existing=False,
                    detail={"frontend_dir": info["dir"], "requested": plan["node"].get("required", ""),
                            "target": node_target, "node_after": node_after,
                            "commands": ["nvm install %s" % node_target, "nvm use %s" % node_target]},
                    rollback={"type": "nvm-uninstall", "version": node_target,
                              "note": "如无其他项目使用该 Node 版本，可执行 nvm uninstall %s" % node_target},
                )
            if plan["package_manager"]["action"] == "activate":
                spec = plan["package_manager"].get("spec") or plan["package_manager"].get("name")
                ai_record.safe_append_event(
                    args.record, category="env", action="pm-activate", target=spec,
                    by_ai=True, pre_existing=False,
                    detail={"frontend_dir": info["dir"], "package_manager": plan["package_manager"].get("name"),
                            "spec": spec, "version_after": pm_after},
                    rollback={"type": "pm-deactivate", "spec": spec,
                              "note": "由 corepack 激活；如需撤销可执行 corepack disable（先确认无其他项目依赖）"},
                )
            base["recorded"] = True
        except Exception as exc:
            base["warnings"].append("写入 AI 操作记录失败（不影响前端环境安装）: %s" % exc)
            base["recorded"] = False
    base["next_steps"] = [
        "重新打开终端/AI 会话（使 nvm 默认版本与 PATH 生效），再运行：",
        "python scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend \"%s\" --json" % info["dir"],
        "python scripts/frontend_info.py --dir \"%s\" --json" % info["dir"],
    ]
    if plan["package_manager"]["action"] == "manual":
        base["warnings"].append(plan["package_manager"]["reason"])
    return emit(base, 0)


if __name__ == "__main__":
    sys.exit(main())
