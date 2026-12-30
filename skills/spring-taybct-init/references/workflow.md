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

### 2.1 前端（可选）：从 git 拉取私有模板仓库

前端模板仓库 `https://gitee.com/taybct/gx-web-monorepo-template.git`（注册表 `frontend.templateRepo`）为**私有仓库**，不能匿名拉取。选择从 git 拉取时必须由用户提供可拉取代码的 token（只读权限即可，可向框架维护者申请）：

```bash
# 方式 A：token 通过参数传入（脚本不会在输出/日志中回显）
python <skill>/scripts/clone_frontend.py --dir D:/dev/frontend/app --token <用户提供的token> --json

# 方式 B：token 通过环境变量传入（避免出现在命令参数中）
TAYBCT_FRONTEND_TOKEN=<token> python <skill>/scripts/clone_frontend.py --dir D:/dev/frontend/app --json

# 可选：指定分支/tag 或仓库地址
python <skill>/scripts/clone_frontend.py --dir D:/dev/frontend/app --repo https://gitee.com/taybct/gx-web-monorepo-template.git --branch main --token <token> --json
```

- 目标目录必须不存在或为空；脚本禁用交互式凭据提示，失败不会卡住等待输入。
- **token 安全**：token 只拼进本次 clone 的临时 URL；成功后脚本自动 `git remote set-url origin <不含 token 的地址>`，不会写入 `.git/config`、项目文件或输出；错误输出中的 token 会被替换为 `***`。
- 返回 `ok=true` 后，`dir` 即前端文件夹，继续按第 5 节先检查 Node/npm/pnpm/yarn 环境。
- 返回 `need_token=true`：未提供 token → 请用户提供（可向框架维护者申请），或改选本地前端文件夹/暂不启用前端。
- 返回 `token_rejected=true`：token 无效/过期/无仓库权限 → 请用户重新提供或重新申请；Gitee 私人令牌可尝试 `--username <Gitee 用户名>`，或 token 使用 `用户名:令牌` 形式；不要反复重试或绕过鉴权。

## 3. init 执行顺序（`python taybct.py init`）

> 执行 `init` 前应先完成 Docker 国内镜像源配置：`python <skill>/scripts/docker_mirror.py --json` 查看，确认后 `--yes --restart --record <record_id>` 写入并重启，再用 `docker info` 确认 `Registry Mirrors` 生效。未配置时直连 Docker Hub 拉取镜像可能非常慢甚至超时（详见 `references/environment.md`「Docker 国内镜像源」）。
>
> 执行 `init` 前后必须调用 `ai_record.py scan-init` 记录操作留痕（见第 9 节）：`--phase before` 在 `init` 前、`--phase after --scaffold <cloud|single>` 在 `init` 后（失败也执行以记录部分结果）。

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
- single 启动 `run` 模块（`taybct.py` 自动用 `java -Djarmode=tools` 解包并以平坦 classpath 启动，规避 `java -jar` 的 bcprov 验签问题），端口 9102。
- 日志 `logs/run/<模块>.log`；运行状态 `.taybct/run.json`；再次 `run` 会先停止上次由 `run` 启动的进程。
- 入口：`http://localhost:9102/pureadmin/index.html`（备选 `/login`）；`run` 输出“全部模块已启动”且端口可访问即成功。
- 端口重映射只影响中间件；后端网关端口固定 9102，`run` 会自动注入 `.taybct/ports.json` 中的 Nacos/Redis/MQ/ES/RustFS 端口参数。

## 5. 前端（git 拉取或本地文件夹）

前端来源三选一：
- **从 git 拉取私有模板仓库**：`https://gitee.com/taybct/gx-web-monorepo-template.git`（私有，需用户提供可拉取代码的 token，可向框架维护者申请），用 `scripts/clone_frontend.py` 拉取（见 2.1）。
- **已有本地前端文件夹**：用户提供绝对路径。
- **暂不启用前端**：仅后端。

无论来源如何，**拉取/确认前端文件夹后都要先检查前端环境**：

1. **检查前端环境（nvm + Node、npm、pnpm、yarn、bun）**：
   ```bash
   python <skill>/scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend <前端文件夹> --json
   python <skill>/scripts/frontend_info.py --dir <前端文件夹> --json
   ```
   - `check_env.py` 的 `components` 包含 `nvm`（`recommended=true`，缺失时进入 `recommended_missing`）与 `node`、`npm`、`pnpm`、`yarn`、`bun`、`frontend`；其中 `node` 与项目实际使用的包管理器为 `required=true`，其余为可选；`issues` 列出缺失/版本不符的必需项。
   - `frontend_info.py` 输出 `nvm`、`tools`（每个工具的 `available/path/version/required`）、`required_tools`、`missing_required_tools`、`install_command`、`dev_script`、`dev_command`、开发端口、代理/后端地址、Node/pnpm 版本要求与 `warnings`；nvm 缺失时其 `warnings` 首条会提示安装 nvm。
2. **nvm：已安装最好，未安装则优先安装**：
   - `components.nvm.status == "ok"`：直接用 nvm 管理 Node 版本。
   - 缺失（`recommended_missing` 含 `nvm`）：向用户说明推荐用 nvm 管理 Node 版本，展示 `python <skill>/scripts/install_env.py --component nvm --dry-run`，**征得同意**后 `--yes` 安装：
     - Windows：`winget install -e --id CoreyButler.NVMforWindows`（或 choco `nvm`）；安装后重开终端；`nvm use` 需要管理员权限或开启 Windows 开发者模式。
     - macOS：`brew install nvm`，按脚本提示在 `~/.zshrc` 配置 `NVM_DIR` 与 `nvm.sh` 后重开终端。
     - Linux：nvm 官方安装脚本（v0.40.1），安装后重开终端 / `source ~/.bashrc`。
   - 用户拒绝安装 nvm 或安装失败时：若系统 Node 版本已满足要求，可回退用 `install_env.py --component node,pnpm|yarn`（先 dry-run 再 `--yes`），并如实说明未使用 nvm。
3. **通过 nvm 安装项目所需 Node 与包管理器**（先看计划，征得同意后执行）：
   ```bash
   python <skill>/scripts/setup_frontend_env.py --dir <前端文件夹> --json
   python <skill>/scripts/setup_frontend_env.py --dir <前端文件夹> --yes --json
   # 可选：--node-version 20 / 20.11.1 / lts 覆盖目标 Node 版本
   ```
   - 脚本根据 `engines.node` 选择目标：精确版本直接用；`^`/`~`/`20.x` 等锁定主版本；`>=18` 等范围优先选满足范围的 LTS 主版本；未声明时用最新 LTS。
   - 当前 Node 缺失或不满足时调用 nvm：Windows 执行 `nvm install <target>` + `nvm use <target>`；macOS/Linux 在加载 nvm 的 shell 中执行 `nvm install <target> && nvm use <target> && nvm alias default "$(nvm current)"`（使新终端默认生效）。
   - 切换 Node 后（或当前缺少/版本不符时）激活包管理器：`corepack enable && corepack prepare <packageManager 字段，如 pnpm@9.0.0> --activate`，无 corepack 时退回 `npm install -g <spec>`；`npm` 项目无需额外操作，`bun` 需按项目文档单独安装。
   - `need_nvm=true` 表示尚未安装 nvm：回到第 2 步安装 nvm 后重试；执行完成后重开终端/AI 会话，再重跑 `check_env.py --frontend` 与 `frontend_info.py` 确认 `ok=true`。
4. 探测前端项目：若 `frontend_info.py` 返回 `candidates`（monorepo 根目录没有 `dev` 脚本），让用户选择 `candidates` 中的具体子项目目录后重新探测。
5. 安装依赖（`needs_install=true` 时，先征得用户同意）：在 frontend 目录执行 `install_command`。
6. 后台启动 `dev_command`（例如 `pnpm dev`）；等待端口监听；如果日志显示实际端口与探测不同，以日志为准。Windows 下 `package.json` 脚本里的前置环境变量可能不被 cmd 识别，可直接运行 `NODE_OPTIONS=--max-old-space-size=4096 ./node_modules/.bin/vite`（Git Bash）或等价方式。
7. 用内置浏览器/系统浏览器打开 `http://127.0.0.1:<端口>/` 交用户验证；后端网关应为 `http://127.0.0.1:9102`（探测到的代理不匹配时只提示，不擅自修改前端配置）。
8. 保留前后端运行；用户确认后继续 `verify` 与总结。

> 私有前端仓库的 token 只用于本次克隆，不写进项目文件、命令输出、交付总结或 `.git/config`；后续在该前端目录执行 `git pull` 更新私有库时需重新提供 token。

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

## 9. AI 操作留痕与删除/还原依据

初始化过程中 AI 会改系统环境、写 Docker 配置、创建目录、启动中间件、生成/修改项目配置；这些操作都必须记录到台账，后续用户删除项目或还原环境时，只处理 AI 创建的内容，不破坏用户原有环境。

### 9.1 记录流程

```bash
# 1) 阶段 0 确定目录后、任何 AI 操作之前：记录基线（已有工具/版本、daemon.json、容器/卷/网络/镜像、目录状态）
python <skill>/scripts/ai_record.py baseline --project-dir <项目目录> --project <cloud|single> --mode <git|archetype> [--frontend-dir <前端目录>] --json

# 2) 后续脚本都带 --record <record_id>，成功后自动追加事件：
python <skill>/scripts/install_env.py --component java,docker --yes --record <record_id>
python <skill>/scripts/docker_mirror.py --yes --restart --record <record_id> --json
python <skill>/scripts/create_project.py --project cloud --mode git --dir <项目目录> --record <record_id> --json
python <skill>/scripts/clone_frontend.py --dir <前端目录> --token <token> --record <record_id> --json
python <skill>/scripts/setup_frontend_env.py --dir <前端目录> --yes --record <record_id> --json

# 3) init 前记录文件/配置/中间件基线（会备份已有 keys/sqlite/sql/nacos 配置）
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <项目目录> --phase before --json
cd <项目目录> && python taybct.py init [--with ...]
# 4) init 后对比并记录：新建/修改的配置文件、AI 启动的容器/卷/网络/镜像、原有容器
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <项目目录> --phase after --scaffold <cloud|single> --json
```

- 台账位置：`~/.taybct/ai-records/<record_id>.json`（`TAYBCT_AI_RECORD_DIR` 可覆盖），备份在 `~/.taybct/ai-records/backups/<record_id>/`；项目内 `.taybct/ai-record.json` 仅保存指向台账的指针，删除项目后台账与备份仍在。
- `scan-init --phase after` 只把「基线中没有」或「init 后新增/变化」的内容记为 AI 操作；init 前已有的容器/文件标记 `pre_existing=true`，清理时受保护。
- 已有项目/补写指针：`python <skill>/scripts/ai_record.py attach --record <record_id> --project-dir <项目目录> --json`。

### 9.2 查看与清理/还原

```bash
# 查看摘要：哪些是 AI 安装/创建/修改的，哪些是用户原有
python <skill>/scripts/ai_record.py show --record <record_id>
python <skill>/scripts/ai_record.py show --project-dir <项目目录>

# 生成删除项目/还原环境的建议步骤（只输出计划，不自动执行任何删除/还原）
python <skill>/scripts/ai_record.py cleanup-plan --record <record_id>
python <skill>/scripts/ai_record.py cleanup-plan --project-dir <项目目录>

# 列出本机全部记录
python <skill>/scripts/ai_record.py list
```

`cleanup-plan` 输出包含：受保护的用户原有内容（`pre_existing_protected`：原有工具、原有中间件容器、原有未改动配置）、按顺序的建议步骤（停止后端、恢复/删除 `daemon.json`、只删除 AI 启动的容器/卷/网络/镜像、删除 AI 拉取的前端目录与 AI 创建的项目目录、还原/删除项目内 AI 新建或修改的配置、AI 安装组件的卸载提示）。`safe=false` 的步骤（删除卷/镜像/项目目录、卸载组件、删除 AI 新建的 `daemon.json`）必须由用户明确确认后才能执行；不要用 `docker compose down` 代替按容器名清理，以免误删用户原有容器。

## 10. 完整命令速查

```bash
# 操作留痕（最先执行 baseline；后续脚本带 --record <record_id>）
python <skill>/scripts/ai_record.py baseline --project-dir <target> --project cloud --mode git --frontend <frontend> --json
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <target> --phase before --json
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <target> --phase after --scaffold cloud --json
python <skill>/scripts/ai_record.py show --record <record_id>
python <skill>/scripts/ai_record.py cleanup-plan --record <record_id>

# 环境
python <skill>/scripts/check_env.py --project cloud --mode git --frontend <dir> --json
python <skill>/scripts/install_env.py --component java,docker --dry-run
python <skill>/scripts/install_env.py --component java,docker --yes --record <record_id>

# Docker 国内镜像源（默认只读，--yes 备份并写入，--restart 重启 Docker）
python <skill>/scripts/docker_mirror.py --json
python <skill>/scripts/docker_mirror.py --yes --restart --record <record_id> --json

# 创建（省略 --framework-version 为最新版本）
python <skill>/scripts/list_versions.py --project cloud --json
python <skill>/scripts/create_project.py --project cloud --mode git --dir <target> --record <record_id> --json
python <skill>/scripts/create_project.py --project cloud --mode git --dir <target> --framework-version 3.5.5 --record <record_id> --json
python <skill>/scripts/create_project.py --project single --mode archetype --dir <target> --record <record_id> --json
python <skill>/scripts/create_project.py --project single --mode archetype --dir <target> --framework-version 3.5.5 --record <record_id> --json

# 前端私有模板仓库（token 可向框架维护者申请；不回显、不落盘）
python <skill>/scripts/clone_frontend.py --dir <frontend> --token <token> --record <record_id> --json
TAYBCT_FRONTEND_TOKEN=<token> python <skill>/scripts/clone_frontend.py --dir <frontend> --record <record_id> --json

# 初始化 / 启动 / 校验
cd <target>
python taybct.py init [--with mq,es,logstash,rustfs] [--registry <host>] [--no-pull]
python taybct.py run [--modules ...] [--wait 240]
python taybct.py verify
python taybct.py run --stop

# 前端
python <skill>/scripts/check_env.py --project cloud --mode git --frontend <frontend> --json
python <skill>/scripts/frontend_info.py --dir <frontend> --json
python <skill>/scripts/install_env.py --component nvm --dry-run          # 未安装 nvm 时先装 nvm
python <skill>/scripts/install_env.py --component nvm --yes --record <record_id>
python <skill>/scripts/setup_frontend_env.py --dir <frontend> --json     # 查看 nvm 安装 Node/包管理器计划
python <skill>/scripts/setup_frontend_env.py --dir <frontend> --yes --record <record_id> --json
cd <frontend> && <install_command>
cd <frontend> && <dev_command>     # 后台运行
```
