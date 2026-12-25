# 工作流程详解（创建 → init → run → 前端 → verify）

## 1. 项目类型与源码来源

项目类型来自 `references/projects.json`（当前 `cloud`、`single`）。确定类型后选择源码来源：

| 对比项 | `git` 克隆（更新源） | `archetype` 生成（更干净） |
|---|---|---|
| 来源 | 注册表 `git.url`（如 `https://gitee.com/taybct/spring-taybct-cloud.git`，默认分支 `main`；指定版本时取对应 tag） | Maven Central 的 `io.github.taybct:spring-taybct-<id>-archetype`（默认最新；指定版本用对应版本） |
| 框架版本 | 默认最新分支（`main`）；可选历史版本 → 检出对应 tag（`--framework-version 3.5.5`，detached HEAD） | 默认最新 archetype；可选历史版本 → 用该版本 archetype 生成（`--framework-version 3.5.5`） |
| 目录内容 | 完整框架脚手架 + `.git` 历史 + 示例/历史文件 | 只包含生成项目所需文件，无框架 git 历史 |
| 后续升级 | 默认分支：项目根 `git fetch origin && git pull`；tag 检出：`git fetch origin --tags && git checkout <新版本 tag>`（或自建分支），再重跑 `init` / `run` / `verify` | 无自动更新源；用新版本 archetype 生成新项目，按 `spec/changelog.json` 迁移业务代码 |
| 依赖 | Git（必需）；Maven 可选（无 `mvn` 时用 `gradlew`） | Maven + 网络（Maven Central） |
| 适用 | 希望跟随框架更新、或想 Fork 后长期维护；需要复现某个历史版本 | 想要干净的初始工程、自己管理版本历史（可自行 `git init`）；需要复现某个历史版本 |

> 先运行 `python <skill>/scripts/list_versions.py --project <cloud|single> --json` 查看两个来源各自可选的稳定版本（`sources.git.tags` 为远端 tag，`sources.archetype.versions` 为 Maven Central archetype 版本）；默认最新（`latest`），把最新与若干历史版本展示给用户选择，用户指定如 `3.5.5` 时创建命令带 `--framework-version 3.5.5`。
> 注意：不同来源可选版本并不完全相同（例如 git 发版镜像是按次打 tag，历史 tag 可能缺失；archetype 版本来自 Maven Central）。若所选来源没有该版本，`list_versions.py`/`create_project.py` 会列出可用版本并报错，应让用户改选或换来源，不要静默回退最新。

> 注意：`init` / `run` / `verify` 由项目根目录的 `taybct.py` 提供。若拉取/生成的版本缺少 `taybct.py` 或 `spec/framework-spec.json`（`create_project.py --json` 的 `ready=false`），说明该发布版本尚未包含本地开发 CLI，应换用包含它的框架版本，不能跳过或伪造。

## 2. 创建项目

```bash
# 列出可选框架版本（默认最新；用户可改选历史版本如 3.5.5）
python <skill>/scripts/list_versions.py --project cloud --json

# Gitee 克隆（默认最新分支，保留更新源）
python <skill>/scripts/create_project.py --project cloud --mode git --dir D:/dev/projects/my-cloud --json

# Gitee 克隆指定框架版本（检出该版本 tag）
python <skill>/scripts/create_project.py --project cloud --mode git --dir D:/dev/projects/my-cloud \
  --framework-version 3.5.5 --json

# Maven archetype 生成（默认最新 archetype 版本）
python <skill>/scripts/create_project.py --project single --mode archetype --dir D:/dev/projects/my-single \
  --group-id com.example --artifact-id my-single --version 1.0.0 --package com.example --json

# Maven archetype 指定框架版本（用该版本 archetype 生成）
python <skill>/scripts/create_project.py --project single --mode archetype --dir D:/dev/projects/my-single \
  --framework-version 3.5.5 --group-id com.example --artifact-id my-single --version 1.0.0 --package com.example --json
```

- 目标目录必须不存在或为空；脚本不会覆盖非空目录。
- archetype 模式：`--dir` 的目录名必须等于 `artifactId`（未指定 `--artifact-id` 时默认取目录名）；默认 `groupId=com.example`、`version=1.0.0`、`package=groupId`。archetype 版本：`--framework-version`（或兼容参数 `--archetype-version`）省略/`latest` 时从注册表 `metadataUrl` 解析 `<release>`，失败时回退 `fallbackVersion`；指定历史版本时先校验该版本在 Maven Central 上存在（校验失败会列出可选版本），元数据不可达时给出警告并直接尝试。
- git 模式：默认分支取注册表（`main`），`--branch` 可覆盖；`--framework-version <版本>` 则先校验远端存在该 tag，再 `git clone --branch <tag>` 检出（detached HEAD，`origin` 仍是框架仓库更新源）；`--branch` 与 `--framework-version` 互斥。`--framework-version` 与 `--branch` 均省略即最新分支。
- 创建后检查 JSON：`ready`、`framework_version`、`checked_out`/`detached_head`（git 模式）、`archetype_version`（archetype 模式）、`warnings`；`ready=true` 才能继续。

## 3. init 执行顺序（`python taybct.py init`）

1. **识别项目**：定位项目根目录（含 `spec/framework-spec.json`），读取脚手架类型（`cloud` / `single`）与框架版本。
2. **解析服务**：必需服务（cloud：Nacos、Redis、PostgreSQL；single：PostgreSQL、Redis）+ `--with` 选装（`mq`、`es`、`logstash`/`elk`、`rustfs`）。
3. **检查 Docker**：`docker info` 与 `docker compose version`。
4. **证书/密钥检查与自动轮换**（未加 `--keep-keys` 时）：
   - 对比 `_ini/keys/bundled-fingerprints.json` 指纹；命中公开默认值（`jwt.jks` / `rsa.jks` / `sm2.jks` / `sm3.key` / `sm4.key`）时调用 `GenKeys#rotate`（cloud 在 `*-modules/*-module-system`，single 在 `run`；有 `mvn` 用 Maven，否则用 `gradlew`）生成项目专属密钥，默认有效期 3650 天。
   - 用新 `sm4.key` 重新加密配置中的 `ENC(...)` 密文（cloud 的 `_ini/nacos/nacos-config.zip`、single 的 `application-datasource.yml` 等）。
   - 将 `sys_user` 全部用户密码重置为 `SM3(默认密码)` 再 `SM4` 加密（默认密码 `123456`，可用 `--default-password` 修改），更新 `_ini/sqlite/taybct.db`、`_ini/pgsql/taybct.sql`，并记录 `.taybct/keys.json`。已轮换过的项目再次 `init` 不会重置密码。
5. **端口解析与自动重映射**：默认宿主机端口（Nacos 8848/9848/控制台 8080、PostgreSQL 5432、Redis 6379、RabbitMQ 5672/15672、ES 9200、Logstash 9600、RustFS 19000/19001）被占用时，不复用未知服务，改用空闲端口启动容器（Nacos 主端口与 gRPC 成对 +1000）；映射写入 `.taybct/ports.json`，后续 `init`/`run` 沿用；single 同步重加密数据源 URL 中的端口。
6. **镜像准备与启动容器**：本地已有镜像直接复用；缺失时按 `--registry` / `TAYBCT_IMAGE_REGISTRY` → Docker 已配置加速 → 官方源顺序拉取；`docker compose up -d` 启动必需与选装服务（注入端口环境变量）。
7. **等待服务就绪**：按服务探针等待（PostgreSQL 容器内 `psql SELECT 1`、Redis PING、Nacos、RabbitMQ `rabbitmq-diagnostics -q ping`、ES/Logstash/RustFS 等）。
8. **RabbitMQ 延迟插件**（启用 `mq` 时）：下载 `rabbitmq_delayed_message_exchange-3.13.0.ez` 到缓存 `.taybct/rabbitmq/`（可用 `TAYBCT_RABBITMQ_PLUGIN_URL` 覆盖），拷入容器 `/opt/rabbitmq/plugins`，在线启用并校验 `rabbitmq-plugins list` 为 `[E*]` 运行状态；容器重建后再次 `init` 自动补装。
9. **Elasticsearch 索引模板**（启用 `es`/`elk` 时）：应用 `taybct_api_log` 索引模板。
10. **Nacos 配置导入**（cloud，未加 `--skip-nacos`）：初始化 Nacos 管理员/命名空间 `taybct-3-5-x`，导入 `_ini/nacos/nacos-config.zip`（分组 `dev`），端口重映射时同步改写配置中的中间件端口。
11. **数据库初始化**（未加 `--skip-db`）：cloud 默认使用 `_ini/sqlite/taybct.db`，同时创建 PostgreSQL `taybct` 库并导入 `_ini/pgsql/taybct.sql`（含调度表）；single 默认使用 PostgreSQL；若本次轮换了密钥，同步更新 PostgreSQL 中的 `sys_user` 密码。
12. **输出结果**：默认密码重置提示、中间件实际入口（含重映射端口）、`.taybct/ports.json` 提示、下一步 `python taybct.py run`。

常用参数：

| 参数 | 说明 |
|---|---|
| `--with mq,es,logstash,rustfs` | 选装中间件（`logstash`/`elk` 会同时启用 es） |
| `--registry <host>` | 指定镜像源/私有仓库（如 `docker.m.daocloud.io`），也可用环境变量 `TAYBCT_IMAGE_REGISTRY` |
| `--pull-timeout <秒>` | 单源拉取超时（默认 300） |
| `--no-pull` | 不联网拉取镜像，缺镜像直接报错（离线先 `images load`） |
| `--timeout <秒>` | 等待中间件就绪秒数（默认 120） |
| `--skip-nacos` / `--skip-db` | 跳过 Nacos 导入 / 数据库初始化（仅在用户明确要求时用） |
| `--keep-keys` | 不轮换默认密钥（不推荐，仅本机调试；verify 会 WARN） |
| `--default-password <密码>` | 轮换时重置 `sys_user` 的默认明文密码（默认 `123456`） |

## 4. run 执行细节

```bash
python taybct.py run                     # 构建并后台启动
python taybct.py run --no-build          # 跳过构建
python taybct.py run --modules gateway,auth,module-system,admin-websocket
python taybct.py run --wait 240          # 等待就绪秒数
python taybct.py run --stop              # 停止由 run 启动的进程
```

- 构建：有 `mvn` 时用 `mvn -B -DskipTests package`，否则用 `gradlew build -x test`；构建日志 `logs/run/build.log`。
- cloud 默认模块与端口：`gateway` 9102、`auth` 9000、`module-system` 8101、`admin-websocket` 8003（`--modules` 可选 `admin-file` 8002、`admin-log` 8001、`admin-monitor` 8000、`module-lf` 8103、`module-scheduling` 8102、`module-online-doc` 8105 等）。
- single 启动 `run` 模块（`taybct.py` 自动用 `java -Djarmode=tools` 解包并以平坦 classpath 启动，规避 `java -jar` 的 bootstrap / bcprov 验签问题），端口 9102。
- 日志 `logs/run/<模块>.log`；运行状态 `.taybct/run.json`；再次 `run` 会先停止上次由 `run` 启动的进程。
- 入口：`http://localhost:9102/pureadmin/index.html`（备选 `/login`）；`run` 输出“全部模块已启动”且端口可访问即成功。
- 端口重映射只影响中间件；后端网关端口固定 9102，`run` 会自动注入 `.taybct/ports.json` 中的 Nacos/Redis/MQ/ES/RustFS 端口参数。

## 5. 前端（本地文件夹）

已知前端模板仓库：`https://gitee.com/taybct/gx-web-monorepo-template.git`（**目前私有，无法直接 clone**；后续提供形式待定，当前让用户选择本地前端文件夹）。

1. 探测：
   ```bash
   python <skill>/scripts/frontend_info.py --dir <前端文件夹> --json
   ```
   输出：包管理器（`packageManager` 字段 / lockfile）、`install_command`、`dev_script`、`dev_command`、开发端口（`.env*` 的 `VITE_PORT`/`PORT`、`vite.config.*` 的 `server.port`、脚本 `--port`）、代理/后端地址（`VITE_SERVER_HOST`、`proxy.target` 等）、Node/pnpm 版本要求与告警。
2. 若返回 `candidates`（monorepo 根目录没有 `dev` 脚本）：让用户选择 `candidates` 中的具体子项目目录后重新探测。
3. Node / 包管理器处理：
   - 版本不匹配时按项目 `engines.node` 切换：Windows 用 nvm-windows，macOS/Linux 用 nvm；切换后安装对应版本 pnpm（`corepack enable && corepack prepare pnpm@<版本> --activate`），不要用全局版本硬跑。
   - 缺 `pnpm`：`corepack enable && corepack prepare pnpm@latest --activate` 或 `npm install -g pnpm`。
4. 安装依赖（`needs_install=true` 时，先征得用户同意）：在 frontend 目录执行 `install_command`。
5. 后台启动 `dev_command`（例如 `pnpm dev`）；等待端口监听；如果日志显示实际端口与探测不同，以日志为准。Windows 下 `package.json` 脚本里的前置环境变量可能不被 cmd 识别，可直接运行 `NODE_OPTIONS=--max-old-space-size=4096 ./node_modules/.bin/vite`（Git Bash）或等价方式。
6. 用内置浏览器/系统浏览器打开 `http://127.0.0.1:<端口>/` 交用户验证；后端网关应为 `http://127.0.0.1:9102`（探测到的代理不匹配时只提示，不擅自修改前端配置）。
7. 保留前后端运行；用户确认后继续 `verify` 与总结。

## 6. verify

```bash
python taybct.py verify
```

检查 6 项：

1. `spec/` 规约文件（`framework-spec.json`、`compatibility-matrix.yaml`、`changelog.json`）
2. AI 规约文件（`AGENTS.md`、`llms.txt`）
3. `check-class-override.py`（禁止业务项目同包同名覆盖框架类）
4. `check-version-sync.py`（Maven / Gradle 版本一致）
5. `docker-compose.yml` 与兼容矩阵一致性
6. 证书/密钥是否仍为脚手架公开默认值（默认值给 `WARN`，已轮换 `PASS`）

- 生成/克隆项目首次 `init` 已轮换密钥，预期 `verify: 6/6 通过`。
- 若为 `5/5 通过，1 项警告`：执行 `python taybct.py keys rotate`（会重置 `sys_user` 密码，先告知用户）后重跑。
- `FAIL` 必须定位修复后重跑；`verify` 不停止已启动的服务。

## 7. 交付与停止

- 交付内容见 `SKILL.md` 阶段 7。
- 停止后端：`python taybct.py run --stop`。
- 停止前端：结束本次后台启动的 dev server 进程。
- 停止中间件（仅在用户要求时）：`docker compose -p taybct-<cloud|single> down`（保留数据卷；如需彻底清理请先与用户确认）。
- 不要停止/清理用户原有的 Docker 容器、Nacos、Redis 等。

## 8. 更新源与框架升级

### git 克隆项目（默认分支）

```bash
cd <项目目录>
git status                       # 确认工作区干净或先提交业务改动
git fetch origin
git pull                         # 或 git merge origin/main，解决冲突
python taybct.py init            # 幂等；已轮换密钥不会重置密码，补齐新版本中间件/配置
python taybct.py run
python taybct.py verify
```

### git 克隆项目（按指定 tag 检出，detached HEAD）

创建时指定了 `--framework-version`（如 `3.5.5`）的项目处于 detached HEAD；`origin` 仍指向框架仓库：

```bash
cd <项目目录>
git status                       # 有业务改动先提交或建分支保留
git fetch origin --tags
git checkout <新版本 tag>         # 或 git checkout -b my-branch <tag> 后合并业务改动
python taybct.py init
python taybct.py run
python taybct.py verify
```

升级前查看 `spec/changelog.json` 的 `migrations` / `manualConfirm`，涉及破坏性变更时按说明处理；业务改动建议放在自己的分支/提交中，便于合并。

### archetype 生成项目

没有框架更新源。升级方式：用新版本 archetype 生成临时项目，对比 `spec/changelog.json` 与模板差异（配置、脚本、依赖），把业务代码迁移过去；如已 `git init`，建议先提交基线便于对比。

## 9. 完整命令速查

```bash
# 环境
python <skill>/scripts/check_env.py --project cloud --mode git --frontend <dir> --json
python <skill>/scripts/install_env.py --component java,docker --dry-run
python <skill>/scripts/install_env.py --component java,docker --yes

# 创建（省略 --framework-version 为最新版本）
python <skill>/scripts/list_versions.py --project cloud --json
python <skill>/scripts/create_project.py --project cloud --mode git --dir <target> --json
python <skill>/scripts/create_project.py --project cloud --mode git --dir <target> --framework-version 3.5.5 --json
python <skill>/scripts/create_project.py --project single --mode archetype --dir <target> --json
python <skill>/scripts/create_project.py --project single --mode archetype --dir <target> --framework-version 3.5.5 --json

# 初始化 / 启动 / 校验
cd <target>
python taybct.py init [--with mq,es,logstash,rustfs] [--registry <host>] [--no-pull]
python taybct.py run [--modules ...] [--wait 240]
python taybct.py verify
python taybct.py run --stop

# 前端
python <skill>/scripts/frontend_info.py --dir <frontend> --json
cd <frontend> && <install_command>
cd <frontend> && <dev_command>     # 后台运行
```
