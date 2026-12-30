#!/usr/bin/env python3
"""拉取 spring-taybct 前端模板仓库（私有仓库，需要用户提供可拉取代码的访问 token）。

安全约定：
  - token 只用于本次 git clone 的临时 URL，不写入任何项目文件，也不在输出中回显；
  - 禁用交互式凭据提示（GIT_TERMINAL_PROMPT=0），避免卡住等待输入；
  - 克隆成功后把 origin 改回不含 token 的仓库地址，避免 token 落盘到 .git/config；
  - 错误输出中的 token 会被替换为 ***。

用法:
  python clone_frontend.py --dir D:/dev/frontend/app --token <token> --json
  TAYBCT_FRONTEND_TOKEN=<token> python clone_frontend.py --dir D:/dev/frontend/app --json
  # Gitee 私人令牌可额外指定 --username <gitee用户名>，或 token 用 "用户名:令牌" 形式
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REGISTRY_PATH = SKILL_DIR / "references" / "projects.json"

AUTH_ERROR_MARKERS = (
    "authentication failed",
    "could not read username",
    "could not read password",
    "terminal prompts disabled",
    "permission denied",
    "access denied",
    "invalid username or password",
    "repository not found",
    "returned error: 401",
    "returned error: 403",
    "the requested url returned error: 401",
    "the requested url returned error: 403",
    "fatal: unable to access",
    "http basic: access denied",
)


class CloneError(Exception):
    def __init__(self, message, need_token=False, token_rejected=False, detail=""):
        super().__init__(message)
        self.need_token = need_token
        self.token_rejected = token_rejected
        self.detail = detail


def load_frontend_cfg():
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        return data.get("frontend", {}) if isinstance(data, dict) else {}
    except Exception:
        return {}


def redact(text, secrets):
    result = str(text or "")
    for secret in secrets:
        if not secret:
            continue
        for variant in {secret, urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret)}:
            if variant:
                result = result.replace(variant, "***")
    return result


def tail_lines(text, count=30):
    return "\n".join((text or "").strip().splitlines()[-count:])


def normalize_repo_url(url):
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CloneError("仅支持 http/https 前端 git 地址: %s" % url)
    # 去掉用户可能误带的凭据，返回干净的仓库地址
    host = parsed.netloc.rsplit("@", 1)[-1]
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, parsed.query, parsed.fragment))


def build_auth_url(clean_url, token, username=None):
    parsed = urllib.parse.urlsplit(clean_url)
    token = token.strip()
    if ":" in token and username is None:
        user, secret = token.split(":", 1)
    else:
        user = username or "oauth2"
        secret = token
    cred = "%s:%s" % (urllib.parse.quote(user, safe=""), urllib.parse.quote(secret, safe=""))
    return urllib.parse.urlunsplit((parsed.scheme, cred + "@" + parsed.netloc, parsed.path, parsed.query, parsed.fragment))


def run_capture(cmd, timeout=900, env=None):
    try:
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, encoding="utf-8", errors="replace",
            env=env,
        )
        return p.returncode, (p.stdout or "")
    except subprocess.TimeoutExpired:
        return -1, "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -1, "未找到命令: %s" % cmd[0]
    except Exception as exc:
        return -1, str(exc)


def clone_repo(repo_url, target, branch, token, username, timeout):
    git = shutil.which("git")
    if not git:
        raise CloneError("未找到 git：请先安装 Git（python scripts/install_env.py --component git --yes）")
    target = Path(target)
    if target.exists():
        if not (target.is_dir() and not any(target.iterdir())):
            raise CloneError("目标目录已存在且非空: %s（请换一个不存在或为空的目录）" % target)
    target.parent.mkdir(parents=True, exist_ok=True)

    clean_url = normalize_repo_url(repo_url)
    auth_url = build_auth_url(clean_url, token, username)
    cmd = [
        git, "-c", "credential.helper=", "-c", "core.askPass=",
        "clone",
    ]
    if branch:
        cmd += ["--branch", branch]
    cmd += [auth_url, str(target)]

    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env.pop("GIT_ASKPASS", None)
    env.pop("SSH_ASKPASS", None)

    rc, out = run_capture(cmd, timeout=timeout, env=env)
    safe_out = redact(out, [token])
    if rc != 0:
        lower = out.lower()
        looks_auth = any(marker in lower for marker in AUTH_ERROR_MARKERS)
        detail = tail_lines(safe_out, 20)
        if looks_auth:
            raise CloneError(
                "前端仓库拉取失败：token 无效/已过期/无该私有仓库访问权限，或仓库地址不可访问。"
                "请让用户确认 token（可向框架维护者重新申请，只读权限即可），"
                "Gitee 私人令牌可尝试 --username <Gitee 用户名> 或 token 使用 \"用户名:令牌\" 形式；"
                "也可以改选本地前端文件夹或暂不启用前端。",
                need_token=False,
                token_rejected=True,
                detail=detail,
            )
        raise CloneError(
            "git clone 前端仓库失败（exit=%s）：%s" % (rc, detail),
            detail=detail,
        )

    # 清掉 remote URL 中的 token，避免落盘到 .git/config
    clean_rc, clean_out = run_capture([git, "-C", str(target), "remote", "set-url", "origin", clean_url], timeout=30)
    if clean_rc != 0:
        raise CloneError(
            "前端仓库已克隆，但重置 origin 地址失败（token 可能残留在 .git/config）：%s"
            % tail_lines(redact(clean_out, [token]), 10)
        )
    # 防御性检查：确认 .git/config 不含 token
    config_file = target / ".git" / "config"
    if config_file.is_file():
        try:
            if token and token in config_file.read_text(encoding="utf-8", errors="ignore"):
                run_capture([git, "-C", str(target), "config", "--local", "--unset-all", "remote.origin.url"], timeout=15)
                run_capture([git, "-C", str(target), "remote", "add", "origin", clean_url], timeout=15)
        except OSError:
            pass
    return clean_url


def main(argv=None):
    cfg = load_frontend_cfg()
    default_repo = cfg.get("templateRepo") or "https://gitee.com/taybct/gx-web-monorepo-template.git"

    parser = argparse.ArgumentParser(description="拉取 spring-taybct 前端模板仓库（私有仓库需 token）")
    parser.add_argument("--dir", required=True, help="前端克隆目标目录（必须不存在或为空）")
    parser.add_argument("--repo", default=default_repo, help="前端仓库地址（默认取注册表 frontend.templateRepo）")
    parser.add_argument("--branch", default="", help="分支或 tag（默认仓库默认分支）")
    parser.add_argument("--token", default="", help="可拉取代码的访问 token（或用环境变量 TAYBCT_FRONTEND_TOKEN；可向框架维护者申请）")
    parser.add_argument("--username", default="", help="token 鉴权用户名（默认 oauth2；Gitee 私人令牌可用 Gitee 用户名）")
    parser.add_argument("--timeout", type=int, default=900, help="git clone 超时秒数（默认 900）")
    parser.add_argument("--record", default="", help="AI 操作记录 id/路径（拉取成功后自动写入留痕）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    token = (args.token or os.environ.get("TAYBCT_FRONTEND_TOKEN") or "").strip()
    target = Path(args.dir).expanduser().resolve()
    target_existed = target.exists()
    try:
        target_was_empty = bool(target_existed and target.is_dir() and not any(target.iterdir()))
    except OSError:
        target_was_empty = False

    def emit(payload, code):
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            if payload.get("ok"):
                print("前端仓库已拉取: %s" % payload.get("dir"))
                print("  仓库: %s" % payload.get("repo_url"))
                print("  分支: %s" % payload.get("branch"))
                print("  token 已用于本次克隆，未写入项目文件或 origin 地址")
                print("下一步: python scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend \"%s\" --json" % payload.get("dir"))
            else:
                print("[ERROR] %s" % payload.get("error"))
                if payload.get("detail"):
                    print(payload["detail"])
        return code

    try:
        clean_url = normalize_repo_url(args.repo)
    except CloneError as exc:
        return emit({"ok": False, "error": str(exc)}, 1)

    if not token:
        return emit({
            "ok": False,
            "need_token": True,
            "repo_url": clean_url,
            "token_hint": "前端模板仓库为私有库，需要访问 token（可向框架维护者申请，只读权限即可）。"
                          "请让用户提供 token 后重试，或改选本地前端文件夹/暂不启用前端。",
            "error": "缺少前端仓库访问 token：私有仓库无法匿名拉取",
        }, 2)

    try:
        final_url = clone_repo(clean_url, target, args.branch, token, args.username or None, args.timeout)
    except CloneError as exc:
        payload = {
            "ok": False,
            "error": str(exc),
            "detail": exc.detail,
            "need_token": exc.need_token,
            "token_rejected": exc.token_rejected,
            "repo_url": clean_url,
            "dir": str(target),
        }
        return emit(payload, 2 if exc.token_rejected or exc.need_token else 1)

    branch_label = args.branch or "默认分支"
    payload = {
        "ok": True,
        "dir": str(target),
        "repo_url": final_url,
        "branch": branch_label,
        "source": "frontend-git",
        "token_used": True,
        "token_persisted": False,
        "next": "python scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend \"%s\" --json" % target,
        "note": "已拉取前端模板仓库并移除 origin 中的 token；后续可按需在该目录 git pull 更新（私有库更新需重新提供 token），"
                "然后运行 check_env.py / frontend_info.py 检查 Node、npm、pnpm、yarn 等前端环境。",
    }
    if args.record:
        try:
            import ai_record
            ev = ai_record.safe_append_event(
                args.record, category="frontend", action="clone", target=str(target),
                by_ai=True, pre_existing=target_existed,
                detail={
                    "dir": str(target),
                    "repo_url": clean_url,
                    "branch": branch_label,
                    "token_persisted": False,
                    "dir_existed_before": target_existed,
                    "dir_was_empty_before": target_was_empty,
                },
                rollback={
                    "type": "remove-dir",
                    "path": str(target),
                    "safe": (not target_existed) or target_was_empty,
                    "note": "目录由 AI 克隆（克隆前不存在或为空），可整体移除",
                },
            )
            payload["recorded"] = ev is not None
        except Exception as exc:
            payload["warnings"] = ["写入 AI 操作记录失败（不影响前端拉取）: %s" % exc]
            payload["recorded"] = False
    return emit(payload, 0)


if __name__ == "__main__":
    sys.exit(main())
