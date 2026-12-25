#!/usr/bin/env python3
"""探测本地前端项目文件夹：包管理器、安装/启动命令、端口、代理目标与 Node 版本要求。

只读探测，不安装依赖、不修改前端文件。

用法:
  python frontend_info.py --dir D:/path/to/frontend [--json]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


class FrontendError(Exception):
    def __init__(self, message, candidates=None):
        super().__init__(message)
        self.candidates = candidates or []


def run(cmd, timeout=15):
    cmd = [str(x) for x in cmd]
    try:
        # Windows 下 npm/pnpm/yarn 是 .cmd 脚本，直接 CreateProcess 会失败，需要经 cmd.exe 执行
        if os.name == "nt" and cmd and cmd[0].lower().endswith((".cmd", ".bat")):
            cmd = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", cmd[0]] + cmd[1:]
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        return -1, "not found"
    except Exception as exc:
        return -1, str(exc)


def parse_version(text):
    nums = re.findall(r"\d+", str(text or ""))
    if not nums:
        return (0, 0, 0)
    parts = [int(x) for x in nums[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def cmp_version(a, b):
    a = tuple(a) + (0, 0, 0)
    b = tuple(b) + (0, 0, 0)
    return (a[:3] > b[:3]) - (a[:3] < b[:3])


def satisfies(version, spec):
    """粗粒度校验 node / pnpm 版本范围，支持 >= <= > < = ^ ~ 与 ||。"""
    if not spec:
        return True
    ver = parse_version(version)
    for alt in str(spec).split("||"):
        alt = alt.strip()
        if not alt:
            continue
        ok = True
        for token in alt.split():
            m = re.match(r"^(>=|<=|>|<|=|\^|~)?\s*v?(\d+(?:\.\d+){0,2})", token)
            if not m:
                continue
            op = m.group(1) or "="
            target = parse_version(m.group(2))
            c = cmp_version(ver, target)
            if op == "^":
                if c < 0:
                    ok = False
                if target[0] > 0:
                    upper = (target[0] + 1, 0, 0)
                elif target[1] > 0:
                    upper = (0, target[1] + 1, 0)
                else:
                    upper = (0, 0, target[2] + 1)
                if cmp_version(ver, upper) >= 0:
                    ok = False
            elif op == "~":
                if c < 0 or cmp_version(ver, (target[0], target[1] + 1, 0)) >= 0:
                    ok = False
            elif op == ">=" and c < 0:
                ok = False
            elif op == ">" and c <= 0:
                ok = False
            elif op == "<=" and c > 0:
                ok = False
            elif op == "<" and c >= 0:
                ok = False
            elif op == "=" and c != 0:
                ok = False
        if ok:
            return True
    return False


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _dev_script(pkg):
    scripts = pkg.get("scripts") or {}
    for name in ("dev", "serve", "start"):
        if isinstance(scripts.get(name), str) and scripts.get(name).strip():
            return name
    return None


def _find_workspace_candidates(root):
    candidates = []
    patterns = ("apps/*", "packages/*", "web/*", "frontend/*", "projects/*")
    for pat in patterns:
        for child in sorted(root.glob(pat)):
            if not child.is_dir():
                continue
            pkg_file = child / "package.json"
            if not pkg_file.is_file():
                continue
            try:
                pkg = _read_json(pkg_file)
            except Exception:
                continue
            if _dev_script(pkg):
                candidates.append(str(child))
    return candidates


def _detect_package_manager(pkg, root):
    pm_field = pkg.get("packageManager")
    if isinstance(pm_field, str):
        m = re.match(r"(pnpm|yarn|npm|bun)@", pm_field.strip())
        if m:
            return m.group(1), "package.json packageManager", pm_field.strip()
    for filename, pm in (
        ("pnpm-lock.yaml", "pnpm"),
        ("pnpm-workspace.yaml", "pnpm"),
        ("yarn.lock", "yarn"),
        ("package-lock.json", "npm"),
        ("bun.lockb", "bun"),
        ("bun.lock", "bun"),
    ):
        if (root / filename).is_file():
            return pm, filename, pm_field if isinstance(pm_field, str) else ""
    return "npm", "默认", pm_field if isinstance(pm_field, str) else ""


def _detect_port(root, scripts):
    for env_name in (".env.development", ".env.local", ".env"):
        p = root / env_name
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^\s*(?:VITE_PORT|PORT)\s*=\s*['\"]?(\d+)", text, re.M)
            if m:
                return int(m.group(1)), env_name
    for cfg_name in ("vite.config.ts", "vite.config.js", "vite.config.mjs", "vite.config.cjs", "vue.config.js"):
        p = root / cfg_name
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"\bport\s*:\s*(?:process\.env\.\w+\s*\|\|\s*)?(\d+)", text)
            if m:
                return int(m.group(1)), cfg_name
    for value in scripts.values():
        m = re.search(r"--port(?:\s+|=)(\d+)", str(value))
        if m:
            return int(m.group(1)), "package.json scripts"
    if any((root / f).is_file() for f in ("vite.config.ts", "vite.config.js", "vite.config.mjs")):
        return 5173, "Vite 默认端口"
    return 5173, "未检测到端口（按 5173 处理）"


def _detect_proxy_targets(root):
    targets = []

    def add(value):
        value = (value or "").strip().strip("'\"")
        if value and value not in targets:
            targets.append(value)

    for env_name in (".env", ".env.development", ".env.local", ".env.production"):
        p = root / env_name
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for key in ("VITE_SERVER_HOST", "VITE_API_BASE", "VITE_API_URL", "VITE_PROXY_TARGET", "VUE_APP_BASE_API"):
            m = re.search(r"^\s*%s\s*=\s*['\"]?(https?://[^\s'\"#]+)" % key, text, re.M)
            if m:
                add(m.group(1))
    for cfg_name in ("vite.config.ts", "vite.config.js", "vite.config.mjs", "vite.config.cjs", "vue.config.js"):
        p = root / cfg_name
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"target\s*:\s*['\"](https?://[^'\"]+)['\"]", text):
            add(m.group(1))
        for m in re.finditer(r"target\s*:\s*env\.(\w+)", text):
            env_key = m.group(1)
            for env_name in (".env", ".env.development", ".env.local"):
                ep = root / env_name
                if ep.is_file():
                    em = re.search(r"^\s*%s\s*=\s*['\"]?(https?://[^\s'\"#]+)" % re.escape(env_key),
                                   ep.read_text(encoding="utf-8", errors="ignore"), re.M)
                    if em:
                        add(em.group(1))
    try:
        pkg = _read_json(root / "package.json")
        proxy = pkg.get("proxy")
        if isinstance(proxy, str):
            add(proxy)
        elif isinstance(proxy, dict):
            for value in proxy.values():
                if isinstance(value, str):
                    add(value)
                elif isinstance(value, dict):
                    add(value.get("target"))
    except Exception:
        pass
    return targets


__all__ = ["FrontendError", "inspect_frontend", "detect_nvm", "satisfies"]


def detect_nvm():
    """探测是否安装 nvm（Windows 为 nvm-windows 可执行文件；macOS/Linux 为 nvm.sh 脚本）。只读。"""
    info = {"available": False, "path": "", "version": "", "kind": "", "detail": ""}
    if os.name == "nt":
        candidates = []
        found = shutil.which("nvm")
        if found:
            candidates.append(Path(found))
        nvm_home = os.environ.get("NVM_HOME")
        if nvm_home:
            candidates.append(Path(nvm_home) / "nvm.exe")
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "nvm" / "nvm.exe")
        candidates.append(Path("C:/nvm4w/nvm.exe"))
        seen = set()
        for cand in candidates:
            key = str(cand).lower()
            if key in seen:
                continue
            seen.add(key)
            if not cand.is_file():
                continue
            rc, out = run([cand, "version"], timeout=10)
            if rc != 0:
                rc, out = run([cand, "--version"], timeout=10)
            m = re.search(r"(\d+\.\d+\.\d+)", out or "")
            info.update({
                "available": True,
                "path": str(cand),
                "version": m.group(1) if m else (out.strip().splitlines()[0].strip() if out.strip() else ""),
                "kind": "nvm-windows",
            })
            return info
        return info

    scripts = []
    nvm_dir = os.environ.get("NVM_DIR")
    if nvm_dir:
        scripts.append(Path(nvm_dir).expanduser() / "nvm.sh")
    scripts.extend([
        Path.home() / ".nvm" / "nvm.sh",
        Path("/opt/homebrew/opt/nvm/nvm.sh"),
        Path("/usr/local/opt/nvm/nvm.sh"),
        Path("/usr/share/nvm/nvm.sh"),
    ])
    seen = set()
    for script in scripts:
        key = str(script)
        if key in seen:
            continue
        seen.add(key)
        if not script.is_file():
            continue
        version = ""
        cmd = 'export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"; . "%s" >/dev/null 2>&1; nvm --version' % script
        rc, out = run(["bash", "-c", cmd], timeout=12)
        if rc == 0 and out:
            m = re.search(r"(\d+\.\d+\.\d+)", out)
            version = m.group(1) if m else out.strip().splitlines()[0].strip()
        info.update({
            "available": True,
            "path": str(script),
            "version": version,
            "kind": "nvm-sh",
        })
        return info
    return info


TOOL_SPECS = (
    ("node", "node", ["-v"]),
    ("npm", "npm", ["--version"]),
    ("pnpm", "pnpm", ["--version"]),
    ("yarn", "yarn", ["--version"]),
    ("bun", "bun", ["--version"]),
)


def _detect_tools():
    """探测前端可能用到的工具链（nvm/node/npm/pnpm/yarn/bun）是否可用及版本。"""
    tools = {}
    nvm = detect_nvm()
    tools["nvm"] = {
        "name": "nvm",
        "available": nvm["available"],
        "path": nvm["path"],
        "version": nvm["version"],
        "detail": nvm.get("kind", ""),
        "required": False,
    }
    for name, exe, version_args in TOOL_SPECS:
        path = shutil.which(exe)
        version = ""
        detail = ""
        if path:
            rc, out = run([path] + version_args)
            if rc == 0 and out:
                first = out.strip().splitlines()[0].strip()
                m = re.search(r"(\d+\.\d+\.\d+)", first)
                version = m.group(1) if m else first
            else:
                detail = out or "版本探测失败（exit=%s）" % rc
        tools[name] = {
            "name": name,
            "available": bool(path),
            "path": path or "",
            "version": version,
            "detail": detail,
            "required": False,
        }
    return tools


def inspect_frontend(directory):
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise FrontendError("前端文件夹不存在: %s" % root)
    pkg_file = root / "package.json"
    if not pkg_file.is_file():
        candidates = _find_workspace_candidates(root)
        if candidates:
            raise FrontendError(
                "根目录没有 package.json，但发现以下可启动的前端子项目，请让用户选择其中一个目录后重试：\n  "
                + "\n  ".join(candidates),
                candidates,
            )
        raise FrontendError("不是前端项目（缺少 package.json）: %s" % root)
    try:
        pkg = _read_json(pkg_file)
    except Exception as exc:
        raise FrontendError("解析 package.json 失败: %s" % exc)
    script = _dev_script(pkg)
    if not script:
        candidates = _find_workspace_candidates(root)
        if candidates:
            raise FrontendError(
                "当前 package.json 没有 dev/serve/start 脚本，发现以下可启动的子项目，请让用户选择目录：\n  "
                + "\n  ".join(candidates),
                candidates,
            )
        raise FrontendError("package.json 中没有可用的 dev/serve/start 脚本: %s" % pkg_file)

    scripts = pkg.get("scripts") or {}
    pm, pm_source, pm_field = _detect_package_manager(pkg, root)
    if pm == "pnpm":
        dev_command = ["pnpm", script] if script in ("dev", "serve", "start") else ["pnpm", "run", script]
        install_command = ["pnpm", "install"]
    elif pm == "yarn":
        dev_command = ["yarn", script]
        install_command = ["yarn", "install"]
    elif pm == "bun":
        dev_command = ["bun", "run", script]
        install_command = ["bun", "install"]
    else:
        dev_command = ["npm", "run", script]
        install_command = ["npm", "install"]

    port, port_source = _detect_port(root, scripts)
    proxy_targets = _detect_proxy_targets(root)
    matches = None
    if proxy_targets:
        matches = any(re.search(r":9102(?:\b|/)", t) for t in proxy_targets)

    engines = pkg.get("engines") or {}
    node_required = engines.get("node") if isinstance(engines, dict) else None
    pnpm_required = engines.get("pnpm") if isinstance(engines, dict) else None

    tools = _detect_tools()
    required_tools = ["node"]
    if pm not in required_tools:
        required_tools.append(pm)
    for name, tool in tools.items():
        tool["required"] = name in required_tools

    if not tools["nvm"]["available"]:
        # nvm 放在 warnings 最前面，提示优先安装
        warnings.insert(
            0,
            "未安装 nvm（Node 版本管理器）：建议先安装 nvm，再用 nvm 安装/切换项目要求的 Node 版本与包管理器"
            "（python scripts/install_env.py --component nvm；python scripts/setup_frontend_env.py --dir <前端目录>）",
        )

    warnings = []
    node_tool = tools["node"]
    node_path = node_tool["path"]
    node_version = node_tool["version"]
    node_ok = True
    if not node_path:
        node_ok = False
        warnings.append("未找到 node，请安装 Node.js（或按项目 engines.node 用 nvm 切换版本）")
    else:
        node_tool["available"] = True
        if node_required and not satisfies(node_version, node_required):
            node_ok = False
            warnings.append("Node 版本不满足要求：当前 %s，项目要求 %s；请用 nvm 切换到匹配版本" % (node_version, node_required))

    pm_tool = tools.get(pm) or {"path": "", "version": "", "available": False}
    pm_path = pm_tool.get("path", "")
    pm_version = pm_tool.get("version", "")
    pm_ok = True
    pm_required_major = None
    if pm_field:
        pm_required_major = parse_version(pm_field.split("@", 1)[-1])[0]
    if not pm_path:
        pm_ok = False
        hint = "corepack enable" if pm == "pnpm" else "npm install -g %s" % pm
        warnings.append("未找到 %s（项目使用 %s，依据 %s）；可执行 %s" % (pm, pm, pm_source, hint))
    else:
        if pnpm_required and pm == "pnpm" and not satisfies(pm_version, pnpm_required):
            pm_ok = False
            warnings.append("pnpm 版本不满足 engines.pnpm：当前 %s，要求 %s" % (pm_version, pnpm_required))
        elif pm_required_major and pm_version:
            installed_major = parse_version(pm_version)[0]
            if installed_major != pm_required_major:
                warnings.append(
                    "packageManager 指定 %s，当前 %s 为 %s；建议执行 corepack enable 并 corepack prepare %s --activate"
                    % (pm_field, pm, pm_version, pm_field)
                )

    missing_required_tools = [name for name in required_tools if not (tools.get(name) or {}).get("available")]

    if proxy_targets and not matches:
        warnings.append(
            "前端代理/后端地址未指向 9102（检测到 %s）；若后端网关端口为 9102，请确认前端代理配置（不要擅自修改用户前端配置）"
            % ", ".join(proxy_targets)
        )
    elif not proxy_targets:
        warnings.append("未检测到前端代理配置；请确认前端如何访问后端网关 9102")

    return {
        "ok": bool(node_ok and pm_ok and not missing_required_tools),
        "dir": str(root),
        "name": pkg.get("name", ""),
        "package_manager": pm,
        "package_manager_source": pm_source,
        "package_manager_version": pm_version,
        "package_manager_required": pm_field or pnpm_required or "",
        "package_manager_ok": pm_ok,
        "install_command": install_command,
        "dev_script": script,
        "dev_command": dev_command,
        "needs_install": not (root / "node_modules").is_dir(),
        "port": port,
        "port_source": port_source,
        "proxy_targets": proxy_targets,
        "proxy_matches_backend": matches,
        "node": node_version,
        "node_required": node_required or "",
        "node_ok": node_ok,
        "nvm": tools["nvm"],
        "tools": tools,
        "required_tools": required_tools,
        "missing_required_tools": missing_required_tools,
        "warnings": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="探测前端项目文件夹（只读）")
    parser.add_argument("--dir", required=True, help="前端项目文件夹")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    try:
        info = inspect_frontend(args.dir)
    except FrontendError as exc:
        payload = {"ok": False, "error": str(exc), "candidates": exc.candidates}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("[ERROR] %s" % exc)
        return 2
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print("前端项目: %s (%s)" % (info["dir"], info["name"] or "未命名"))
        print("  包管理器: %s（依据 %s，当前版本 %s）" % (
            info["package_manager"], info["package_manager_source"], info["package_manager_version"] or "未安装"))
        print("  安装命令: %s%s" % (" ".join(info["install_command"]), "（需要先安装依赖）" if info["needs_install"] else "（node_modules 已存在）"))
        print("  启动命令: %s" % " ".join(info["dev_command"]))
        print("  开发端口: %d（%s）" % (info["port"], info["port_source"]))
        print("  代理/后端地址: %s" % (", ".join(info["proxy_targets"]) or "未检测到"))
        print("  Node: %s%s" % (info["node"] or "未安装", "（要求 %s）" % info["node_required"] if info["node_required"] else ""))
        print("  前端工具链:")
        for name in ("nvm", "node", "npm", "pnpm", "yarn", "bun"):
            tool = info["tools"].get(name)
            if not tool:
                continue
            if name == "nvm":
                flag = "推荐"
            else:
                flag = "必需" if tool.get("required") else "可选"
            if tool["available"]:
                print("    [OK]   %s %s（%s）" % (name, tool["version"] or "版本未知", flag))
            else:
                print("    [MISS] %s 未安装（%s）" % (name, flag))
        for warning in info["warnings"]:
            print("  [WARN] %s" % warning)
    return 0 if info["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
