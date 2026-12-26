#!/usr/bin/env python3
"""根据项目探测结果与产物清单生成完整部署方案 Markdown 文档。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KEYWORDS = re.compile(
    r"(jdk|java|maven|gradle|nacos|redis|mysql|postgres|oracle|rabbitmq|minio|rustfs|elasticsearch|"
    r"端口|port|profiles|启动|deploy|部署|docker|config|数据库|中间件|版本|3\.5\.x|3\.2\.x|2\.7\.x)",
    re.I,
)


def load_json(path: str | None) -> dict:
    if not path:
        return {}
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def extract_highlights(repo: Path, docs: dict, limit: int = 40) -> list[str]:
    candidates = docs.get("readmes", []) + docs.get("docs", [])
    lines: list[str] = []
    seen = set()
    for rel in candidates:
        p = repo / rel
        if not p.is_file() or p.suffix.lower() not in {".md", ".txt"}:
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for raw in content:
            line = raw.strip()
            if not line or len(line) > 220 or line in seen:
                continue
            if line.startswith("#") or KEYWORDS.search(line):
                if line.startswith("|") or line.startswith("!["):
                    continue
                seen.add(line)
                lines.append(f"- `{rel}`：{line}")
                if len(lines) >= limit:
                    return lines
    return lines


def jdk_hint(inspect: dict) -> str:
    hints = " ".join(inspect.get("build", {}).get("java_version_hints", []))
    if re.search(r"\b21\b", hints):
        return "21"
    if re.search(r"\b17\b", hints):
        return "17"
    if re.search(r"\b8\b|1\.8", hints):
        return "8"
    return "21（Spring TayBct 3.5.x 推荐；3.2.x 用 17，2.7.x 用 8）"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--inspect")
    ap.add_argument("--artifacts")
    ap.add_argument("--mode", choices=["manual", "docker", "registry", "custom"], default="manual")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: 项目目录不存在: {repo}", file=sys.stderr)
        return 2

    inspect = load_json(args.inspect)
    artifacts = load_json(args.artifacts)
    docs = inspect.get("docs", {})
    build = inspect.get("build", {})
    resources = inspect.get("resources", {})
    repo_name = inspect.get("repo_name", repo.name)
    is_cloud = "cloud" in repo_name.lower()
    jdk = jdk_hint(inspect)
    jdk_num = jdk.split("（")[0].split(" ")[0]
    linux_params = ['params="--spring.profiles.active=prod \\']
    win_params = ['set params=--spring.profiles.active=prod ^']
    if is_cloud:
        linux_params += [
            '--spring.cloud.nacos.discovery.server-addr=<NACOS_ADDR>:8848 \\',
            '--spring.cloud.nacos.config.server-addr=<NACOS_ADDR>:8848 \\',
            '--spring.cloud.nacos.username=<NACOS_USER> \\',
            '--spring.cloud.nacos.password=<NACOS_PASSWORD>"',
        ]
        win_params += [
            '--spring.cloud.nacos.discovery.server-addr=<NACOS_ADDR>:8848 ^',
            '--spring.cloud.nacos.config.server-addr=<NACOS_ADDR>:8848 ^',
            '--spring.cloud.nacos.username=<NACOS_USER> ^',
            '--spring.cloud.nacos.password=<NACOS_PASSWORD>',
        ]
    else:
        linux_params = ['params="--spring.profiles.active=prod"']
        win_params = ['set params=--spring.profiles.active=prod']
    mains = [a for a in artifacts.get("artifacts", []) if a.get("kind") == "main"]
    sources = [a for a in artifacts.get("artifacts", []) if a.get("kind") == "sources"]
    if not mains:
        mains = [{"name": "<待填入可执行 jar 名称>", "module": "<模块名>", "delivered_path": "<jar 路径>"}]

    mode_titles = {
        "manual": "手动部署",
        "docker": "Docker 部署",
        "registry": "自定义包仓库交付",
        "custom": "自定义交付",
    }
    lines: list[str] = [
        f"# {repo_name} 部署方案（{mode_titles[args.mode]}）",
        "",
        f"> 项目路径：`{repo}`  ",
        "> 参考文档：https://mangocrisp.github.io/code/taybct/3.5.x/get-started/deploy.html  ",
        "> 环境准备：https://mangocrisp.github.io/code/taybct/3.5.x/get-started/environments.html  ",
        "> Docker 镜像：https://mangocrisp.github.io/reference/dockerJarCR.html",
        "",
        "## 1. 架构与交付产物",
        "",
        f"- 架构类型：**{'微服务（Cloud）' if is_cloud else '单体（Single）'}**",
        f"- 构建工具：**{build.get('tool', '未探测')}**"
        + ("（同时存在 Maven 与 Gradle，默认使用 Gradle）" if build.get("has_maven") and build.get("has_gradle") else ""),
        f"- 可执行 jar 数量：{len(mains)}",
        "",
        "| 模块 | 产物文件 | 交付路径 | 大小 |",
        "|---|---|---|---|",
    ]
    for a in mains:
        size = f"{a['size_bytes'] / 1024 / 1024:.2f} MB" if a.get("size_bytes") else "-"
        lines.append(f"| {a.get('module', '-')} | `{a.get('name', '-')}` | `{a.get('delivered_path', '-')}` | {size} |")
    lines.append("")
    if sources:
        lines.append("源码包：" + "、".join(f"`{a.get('name')}`" for a in sources))
        lines.append("")
    lines += [
        "## 2. 运行环境",
        "",
        "| 项 | 要求 |",
        "|---|---|",
        f"| JDK | **{jdk}**（Spring Boot 3.x 最低 JDK 17；3.5.x 推荐 21，3.2.x 推荐 17，2.7.x 支持 8） |",
        "| 构建工具 | Maven 3.9.x 或 Gradle（以项目 wrapper 为准，仅构建阶段需要） |",
        "| 磁盘 | 按 jar 数量与日志/上传文件量预留，建议独立数据盘 |",
        "| 客户端 | Windows 服务器建议安装 Git（Git Bash 提供 `tail`，便于查日志与后续接 Jenkins） |",
        "",
        "## 3. 中间件与环境依赖",
        "",
        "| 中间件 | 是否必须 | 默认端口 | 用途 |",
        "|---|---|---|---|",
        "| 数据库（PostgreSQL / MySQL / Oracle） | 必须 | 5432 / 3306 / 1521 | 业务数据存储，支持多数据源；生产使用 `ENC(...)` SM4 加密敏感配置 |",
        "| Redis | 必须 | 6379 | 权限过滤、系统参数与字典、分布式锁、缓存 |",
        f"| Nacos | {'**必须（Cloud）**' if is_cloud else '单体不需要'} | 8848（3.x 控制台 8080） | 注册中心与配置中心；3.5.x 通过 `spring.config.import` 导入配置 |",
        "| RabbitMQ | 可选 | 5672 / 15672 | 延迟消息、分布式日志、第三方对接 |",
        "| MinIO / RustFS | 可选 | 19000 / 19001 | 对象存储；3.5.x 推荐 RustFS |",
        "| Elasticsearch / Logstash | 可选 | 9200 | 接口日志同步 |",
        "",
        "中间件安装参考：https://mangocrisp.github.io/ware/soft/ 。部署前逐一确认中间件进程、端口、账号与网络可达。",
        "",
        "## 4. 目录与配置规划",
        "",
        "1. 将 jar 上传至服务器目标目录（如 `/data/taybct/app/`）。",
        "2. 在 jar 同级目录创建 `config/`，将项目 resources 下的配置文件（如 `application.yml`、`datasource.yml`、`redis.yml`、`taybct-*.yml`）放入其中，用于外置覆盖 jar 内配置。",
        "3. 创建 `logs/` 目录存放应用日志，建议按模块分子目录。",
        "",
        "```text",
        "/data/taybct/",
        "├── app/                 # 各服务 jar",
        "├── config/              # 外置配置文件（优先级高于 jar 内同名文件）",
        "├── logs/                # 应用日志",
        "├── run.sh               # 通用启动脚本",
        "└── run-all.sh           # 批量启动（微服务）",
        "```",
        "",
    ]
    if resources.get("resource_dirs"):
        lines.append("探测到的资源目录：" + "、".join(f"`{d}`" for d in resources["resource_dirs"]))
        lines.append("")
    if resources.get("extension_counts"):
        exts = ", ".join(f"`{k}`({v})" for k, v in list(resources["extension_counts"].items())[:20])
        lines.append(f"resources 文件类型分布：{exts}（默认全部打进 jar，除非用户指定排除）")
        lines.append("")

    lines += [
        "## 5. 启动脚本",
        "",
        "### 5.1 Linux（`run.sh`）",
        "",
        "```bash",
        "#!/bin/bash",
        f"java=env/linux/jdk-{jdk_num}/bin/java   # 或写绝对路径，如 /usr/local/jdk/bin/java",
        'jar=$1',
        'echo "" > "$jar.out"',
        'echo "*****************start begin*****************"',
        "oldpid=$(ps -ef | grep java | grep \"$jar\" | grep -v grep | awk '{print $2}')",
        'if [ x"$oldpid" != x"" ]; then',
        '    echo "$jar was running, try restart"; kill -9 $oldpid',
        'fi',
        'vm="-Dfile.encoding=utf-8 \\',
        '-Dmaven.wagon.http.ssl.insecure=true \\',
        '-Dmaven.wagon.http.ssl.allowall=true \\',
        '--add-opens java.base/java.util=ALL-UNNAMED \\',
        '--add-opens java.base/java.lang=ALL-UNNAMED \\',
        '--add-opens java.base/java.lang.reflect=ALL-UNNAMED \\',
        '--add-opens java.base/java.lang.invoke=ALL-UNNAMED \\',
        '--add-opens java.base/java.lang.io=ALL-UNNAMED"',
        *linux_params,
        'nohup $java $vm -jar "$jar" $params >"$jar.out" 2>&1 &',
        "nowpid=$(ps -ef | grep java | grep \"$jar\" | grep -v grep | awk '{print $2}')",
        'echo "*****************start success,new PID is $nowpid*****************"',
        "```",
        "",
        "单体运行：`./run.sh <唯一 jar 名>`；微服务为每个 jar 建一个 `run-<模块>.sh`（内容为 `./run.sh <模块>.jar`），并用 `run-all.sh` 批量启动：",
        "",
        "```bash",
        "#!/bin/bash",
        "./run-gateway.sh &",
        "./run-auth.sh &",
        "./run-module-system.sh &",
        "```",
        "",
        "### 5.2 Windows（`run.bat`）",
        "",
        "```bat",
        "@echo off",
        "chcp 65001",
        "TITLE=%~dp0%1",
        f"set java=env\\win\\jdk-{jdk_num}\\bin\\java.exe",
        "set jar=%1",
        f'for /f "tokens=1-5" %%i in (\'env\\win\\jdk-{jdk_num}\\bin\\jps ^|findstr "%jar%"\') do (',
        "    taskkill /pid %%i -t -f",
        "    goto start",
        ")",
        ":start",
        "set vm=-Dfile.encoding=utf-8 ^",
        "-Dmaven.wagon.http.ssl.insecure=true ^",
        "-Dmaven.wagon.http.ssl.allowall=true ^",
        "--add-opens java.base/java.util=ALL-UNNAMED ^",
        "--add-opens java.base/java.lang=ALL-UNNAMED ^",
        "--add-opens java.base/java.lang.reflect=ALL-UNNAMED ^",
        "--add-opens java.base/java.lang.invoke=ALL-UNNAMED ^",
        "--add-opens java.base/java.lang.io=ALL-UNNAMED",
        *win_params,
        "%java% %vm% -jar %jar% %params%",
        "exit",
        "```",
        "",
        "## 6. 启动参数与配置优先级",
        "",
        "- VM 参数：`-Dfile.encoding=utf-8` 保证 UTF-8；`--add-opens java.base/**=ALL-UNNAMED` 为 JDK 17/21 模块化必须（JDK 8 可省略），遇到 `java.base 模块不向未命名模块 opens java.*` 时按报错追加对应模块。",
        "- Jar 参数：`--spring.profiles.active=test|prod`；微服务需 `--spring.cloud.nacos.*` 连接信息；`--server.port=<PORT>` 覆盖端口。",
        "- 优先级（微服务 / 使用 Nacos）：`Nacos > 启动参数 > application.yml > @Value(${key=value})`；外置 `config/` 高于 jar 内同名配置。",
        "",
        "## 7. 运维命令与日志清理",
        "",
        "```bash",
        "ps -ef | grep run.jar                 # 查看进程 PID",
        "netstat -lnp | grep <PORT>            # 查看端口占用（需 root）",
        "kill -9 <PID>                         # 停止服务",
        "tail -f run.jar.out                   # 查看控制台日志",
        "tail -f ./logs/<模块>/info.log        # 查看应用日志（debug/info/warning/error）",
        'echo "" > run.jar.out                 # 清空日志（勿直接删除运行中的日志文件）',
        "```",
        "",
        "定时清理示例（crontab）：`0 0 * * 0 /data/taybct/clearlog.sh`，脚本内容 `cat /dev/null > /data/taybct/run.jar.out`。",
        "",
        "## 8. Docker 部署方案",
        "",
        "如需容器化，使用 `openjdk:21` 基础镜像，`ENV TZ=Asia/Shanghai`、`ARG JAR_FILE`、`JVM_OPTS`/`JAR_OPTS`/`JAR_PORT`，`ENTRYPOINT` 调用 `run.sh`；运行时挂载 `config/` 与 `logs/`，通过 `-e JAR_OPTS=...` 传入 Nacos 与 profile 参数，访问 `/actuator/health` 验证。完整 Dockerfile、run.sh 与命令见：https://mangocrisp.github.io/reference/dockerJarCR.html 。",
        "",
        "## 9. 本次交付方式",
        "",
    ]

    if args.mode == "manual":
        lines += [
            "**手动部署**：不执行任何远程操作。按以上步骤上传 jar → 放置 `config/` → 赋予 `run.sh` 执行权限 → 启动并验证 `/actuator/health` 或业务接口。",
            "",
        ]
    elif args.mode == "docker":
        lines += [
            "**Docker 部署**：需用户提供 Docker 地址、用户名、密码（仅用于认证，不写入项目文件与本文档）、镜像命名空间/标签、目标端口与运行参数。",
            "",
            "```bash",
            'printf "%s" "$DOCKER_PASSWORD" | docker login --username "$DOCKER_USERNAME" --password-stdin <REGISTRY>',
            "docker build -f ./Dockerfile -t <REGISTRY>/<NAMESPACE>/<模块名>:<版本> --build-arg JAR_FILE=<jar相对路径> .",
            "docker run -e JAR_OPTS='--spring.profiles.active=prod' -e JAR_PORT=<端口> -p <端口>:<端口> \\",
            "    -v <宿主机>/config:/taybct/jar/config -v <宿主机>/logs:/taybct/jar/logs \\",
            "    --name <模块名> -d <镜像名>:<版本>",
            "curl -fsS http://localhost:<端口>/actuator/health",
            "docker push <REGISTRY>/<NAMESPACE>/<模块名>:<版本>",
            "```",
            "",
        ]
    elif args.mode == "registry":
        lines += [
            "**自定义包仓库**：需用户提供仓库地址、用户名、密码/token、仓库类型与坐标/目录。凭据仅通过环境变量或临时 settings.xml 使用，用完即删。",
            "",
            "```bash",
            "mvn -B deploy -DskipTests -s <临时settings.xml> -DaltDeploymentRepository=<repoId>::default::<仓库地址>",
            "# 或 HTTP 文件仓：curl -fsS -u \"$REPO_USER:$REPO_TOKEN\" --upload-file <jar> <仓库地址>/<模块>/<版本>/<文件名>.jar",
            "```",
            "",
        ]
    else:
        lines += ["**自定义方式**：按用户说明执行；涉及项目文件修改先新建本地分支，涉及凭据不落盘、不回显。", ""]

    lines += [
        "## 10. 项目内已有说明文档与要点",
        "",
    ]
    if docs.get("readmes") or docs.get("docs"):
        lines.append("项目内含以下说明文档，部署前请一并核对：")
        for rel in docs.get("readmes", []) + docs.get("docs", [])[:20]:
            lines.append(f"- `{rel}`")
        lines.append("")
    highlights = extract_highlights(repo, docs)
    if highlights:
        lines.append("关键内容摘录：")
        lines += highlights
        lines.append("")
    if docs.get("docker_compose") or docs.get("dockerfiles") or docs.get("run_scripts") or docs.get("ini_configs"):
        lines.append("相关配置与脚本：")
        for key, label in (("dockerfiles", "Dockerfile"), ("docker_compose", "docker-compose"),
                           ("run_scripts", "启动脚本"), ("ini_configs", "初始化配置")):
            for rel in docs.get(key, [])[:15]:
                lines.append(f"- {label}：`{rel}`")
        lines.append("")

    lines += [
        "## 11. 注意事项与回滚",
        "",
        "1. Linux 无图形界面，务必记录部署时间、版本号、jar 路径、启动参数、PID 与端口。",
        "2. 启动前确认数据库、Redis、Nacos（Cloud）等中间件就绪；核对 Nacos 命名空间/分组与账号密码。",
        "3. 生产环境更换默认密码与加密密钥，`config/` 外置配置勿提交到公共仓库。",
        "4. 日志勿直接删除运行中的 `*.out`，用 `echo \"\" >` 清空并配置轮转/定时清理。",
        "5. 回滚：保留上一版本 jar，停止当前进程后以旧 jar + 同一份 `config/` 重启；容器方式切回上一版本镜像 tag。",
        "6. 端口冲突先 `netstat -lnp | grep <PORT>` 定位；镜像/产物标签使用版本号而非全部 `latest`。",
        "",
    ]

    out = Path(args.out).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"GENERATED: {out} ({len(lines)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
