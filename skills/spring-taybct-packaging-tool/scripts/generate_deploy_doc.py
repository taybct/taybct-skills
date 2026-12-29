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


def build_frontend_section(fe_report: dict, fe_art: dict, is_cloud: bool) -> list[str]:
    info = fe_report.get("inspect", {})
    chosen = fe_report.get("selected_config") or {}
    cfg_file = next(
        (o.get("file", "") for o in info.get("options", [])
         if o.get("kind") == chosen.get("kind") and o.get("id") == chosen.get("id")),
        "",
    )
    base_api = fe_art.get("base_api") or ""
    api_prefix = fe_art.get("api_prefix") or "/api"
    if not api_prefix.startswith("/"):
        api_prefix = "/" + api_prefix
    proxy_loc = api_prefix if api_prefix.endswith("/") else api_prefix + "/"
    public_path = fe_art.get("public_path") or "/"
    pm = info.get("package_manager", "pnpm")
    node_ver = info.get("node_version") or "见 engines.node"
    eng_node = info.get("engines", {}).get("node", "")
    lines = [
        "## 10. 前端部署方案与注意事项",
        "",
        "### 10.1 本次前端产物与构建信息",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 前端产物压缩包 | `{fe_art['zip_path']}` |",
        f"| 前端解压目录 | `{fe_art['delivered_dir']}` |",
        f"| 包内文件数 / 压缩包大小 | {fe_art.get('file_count', '-')} 个 / {fe_art.get('size_bytes', 0) / 1024 / 1024:.2f} MB |",
        f"| 使用的打包配置 | `{chosen.get('kind', '-')}`：`{chosen.get('id', '-')}`（来源 `{cfg_file or '-'}`） |",
        f"| 构建命令 | `{' '.join(fe_report.get('build_command') or [])}` |",
        f"| 构建时环境 | Node `{node_ver}` / `{pm}`（项目要求 Node `{eng_node or '未声明'}`） |",
        f"| 打包路径 publicPath / 接口前缀 | `{public_path}` / `{api_prefix}`（`VITE_APP_BASE_API`=`{base_api or '未单独设置'}`） |",
        "",
        "### 10.2 前端运行环境要求",
        "",
        "- **运行服务器无需安装 Node.js**：交付的是纯静态 HTML/CSS/JS 产物，只需 **Nginx**（推荐，1.24+）或由后端 Spring Boot 静态资源目录直接托管。",
        f"- Node.js（`{eng_node or '满足前端 engines.node'}`）与包管理器 `{pm}` **仅在前端重新构建的机器上需要**。",
        "- 防火墙/安全组放行前端站点端口（如 80/443）与后端网关端口（默认 9102，若走同域反代则后端端口可不对外暴露）。",
        "",
        "### 10.3 部署方式一：Nginx 独立托管（推荐）",
        "",
        "1. 上传前端 zip 到服务器并解压（示例目标 `/data/taybct/frontend/`）：",
        "",
        "```bash",
        "mkdir -p /data/taybct/frontend",
        "# 上传 zip 后解压；本压缩包根目录直接包含 index.html，无需多套一层目录",
        "unzip -o <前端压缩包名>.zip -d /data/taybct/frontend/",
        "ls -l /data/taybct/frontend/index.html   # 确认存在",
        "```",
        "",
        "2. Nginx 配置示例（保存为 `/etc/nginx/conf.d/taybct-web.conf`，Windows 为 `conf/conf.d/` 或直接在 `nginx.conf` 的 `http` 块内）：",
        "",
        "```nginx",
        "server {",
        "    listen 80;",
        "    server_name <服务器IP或域名>;",
        "    root /data/taybct/frontend;",
        "    index index.html;",
        "    gzip on;",
        "    gzip_types text/plain text/css application/json application/javascript image/svg+xml;",
        "",
        "    # 入口与运行时配置禁止缓存，避免发版后仍加载旧入口",
        "    location = /index.html {",
        "        add_header Cache-Control \"no-cache, no-store, must-revalidate\";",
        "    }",
        "    location = /config.json {",
        "        add_header Cache-Control \"no-cache\";",
        "    }",
        "    location = /platform-config.json {",
        "        add_header Cache-Control \"no-cache\";",
        "    }",
        "",
        "    # 带 hash 的静态资源长缓存",
        "    location ~* \\.(js|css|png|jpg|jpeg|gif|svg|ico|woff|woff2|ttf)$ {",
        "        expires 7d;",
        "        add_header Cache-Control \"public\";",
        "    }",
        "",
        "    # 后端接口反向代理（避免浏览器跨域；按实际接口前缀与后端网关地址调整）",
        f"    location {proxy_loc} {{",
        "        proxy_pass http://127.0.0.1:9102;",
        "        proxy_set_header Host $host;",
        "        proxy_set_header X-Real-IP $remote_addr;",
        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
        "        proxy_set_header X-Forwarded-Proto $scheme;",
        "        proxy_read_timeout 300s;",
        "    }",
        "",
        "    # history 路由刷新不 404（hash 模式同样无害）",
        "    location / {",
        "        try_files $uri $uri/ /index.html;",
        "    }",
        "}",
        "```",
        "",
        "> 接口前缀说明：上面 `proxy_pass http://127.0.0.1:9102;` 不带末尾 `/`，会把 `" + proxy_loc + "` 前缀原样转发给后端；若后端接口路径本身不带该前缀，改为 `proxy_pass http://127.0.0.1:9102/;`（带末尾 `/`）去掉前缀。",
        "",
        "3. 校验并重载 Nginx：",
        "",
        "```bash",
        "nginx -t && nginx -s reload    # Windows: nginx.exe -t && nginx.exe -s reload",
        "curl -I http://127.0.0.1/index.html",
        "```",
        "",
        "### 10.4 部署方式二：由后端服务托管（/pureadmin/ 入口）",
        "",
        "Spring TayBct 官方默认页面入口为 `http://<后端地址>:9102/pureadmin/index.html`。若希望前后端同端口交付：",
        "",
        f"- **打包路径要求**：前端构建时的 publicPath（`VITE_BASE_PATH` / `VITE_PUBLIC_PATH`）必须为 `/pureadmin/`（本次产物探测值为 `{public_path}`，不一致时需在前端 `.env.production` 或 config.json 中调整后重新打包，先新建分支再改）。",
        "- **外置静态目录方式（无需重打 jar）**：把前端产物内容放到服务器的 `/data/taybct/frontend-static/pureadmin/` 目录下（即 `pureadmin/index.html`），后端启动参数追加：",
        "  `--spring.web.resources.static-locations=classpath:/META-INF/resources/,classpath:/resources/,classpath:/static/,classpath:/public/,file:/data/taybct/frontend-static/`",
        "- **打进 jar 方式**：把 dist 目录内容放到后端启动模块 `src/main/resources/static/pureadmin/` 下（先新建分支），重新执行后端打包并重启 jar。",
        "",
        "### 10.5 前端注意事项与回滚",
        "",
        f"1. **接口地址**：本次构建 `VITE_APP_BASE_API` = `{base_api or '未设置（走相对路径/代理）'}`。若它是写死的绝对地址（如 `http://旧IP:9102`），部署到新环境后浏览器会直接请求该地址导致跨域或连不通；推荐改为相对路径让 Nginx 同域反代，修改后重新构建。",
        "2. **跨域 CORS**：直连后端绝对地址时需后端允许前端域名跨域；使用上面的 Nginx `proxy_pass` 同域反代可避免跨域。",
        "3. **刷新 404**：history 路由模式必须配置 `try_files $uri $uri/ /index.html;`，否则二级页面刷新报 404。",
        f"4. **访问子路径**：publicPath 为 `{public_path}`，请通过对应路径访问（如根路径 `http://IP/` 或 `http://IP/pureadmin/index.html`），路径不一致会导致 js/css 加载 404。",
        "5. **发版防缓存与旧文件残留**：发新版时先备份并清空旧前端目录再解压新包，避免旧 hash 文件越积越多；浏览器强刷 `Ctrl + F5` 验证。若构建产物含版本探测文件（如 `version.json`），确认其未被强缓存。",
        "6. **运行时配置外置**：若压缩包根目录含 `config.json` 或 `platform-config.json`（位于 `public/` 下的配置会被原样拷入产物），部署后可直接在服务器编辑修改标题、接口或主题参数而无需重新打包，保存后强刷浏览器生效（不要把密钥类敏感信息写进前端静态配置，任何人都可在浏览器查看）。",
        "7. **HTTPS 混合内容**：站点启用 HTTPS 后，页面内请求的接口也必须是 HTTPS（通过 Nginx 反代转发到内网 HTTP 后端即可）。",
        f"8. **回滚**：保留上一版 `{fe_art['name']}-dist.zip` 或旧目录备份；回滚时用旧包重新解压覆盖 `/data/taybct/frontend/` 并 `nginx -s reload`（或重启后端）即可。",
        "",
    ]
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--inspect")
    ap.add_argument("--artifacts")
    ap.add_argument("--frontend-artifacts", default="", help="前端打包报告 JSON 路径（build_frontend.py 的 --json-out）")
    ap.add_argument("--mode", choices=["manual", "docker", "registry", "custom"], default="manual")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: 项目目录不存在: {repo}", file=sys.stderr)
        return 2

    inspect = load_json(args.inspect)
    artifacts = load_json(args.artifacts)
    fe_report = load_json(args.frontend_artifacts)
    fe_art = fe_report.get("artifact") if fe_report.get("status") == "ok" and fe_report.get("artifact") else None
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
    if fe_art:
        lines.append(f"- 前端产物（一并交付）：`{fe_art['zip_path']}`（解压目录 `{fe_art['delivered_dir']}`，{fe_art.get('file_count', '-')} 个文件），部署见第 10 节。")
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
    ]
    if fe_art:
        lines.append("| Web 服务器（前端） | **Nginx**（独立托管前端静态文件，推荐）或由 Spring Boot 静态目录托管；服务器运行前端无需 Node.js |")
    lines += [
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

    if fe_art:
        lines += build_frontend_section(fe_report, fe_art, is_cloud)
        sec_docs, sec_notes = "11", "12"
    else:
        sec_docs, sec_notes = "10", "11"

    lines += [
        f"## {sec_docs}. 项目内已有说明文档与要点",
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
        f"## {sec_notes}. 注意事项与回滚",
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
