# 常见问题与排查

## 1. 环境

| 现象 | 原因 / 处理 |
|---|---|
| `check_env.py` 报 docker `warn`，`docker info` 末尾 `error during connect` / `pipe dockerDesktopLinuxEngine` | Docker Desktop 未启动。启动 Docker Desktop 并等待就绪，再运行 `check_env.py` |
| Docker Desktop 启动失败或一直转圈 | 确认 BIOS 虚拟化开启、WSL2 已安装（`wsl --status`）；Windows 需管理员权限安装并可能重启/重新登录 |
| Linux `docker` permission denied | `sudo usermod -aG docker $USER`，重新登录后生效；或临时 `sudo docker ...` |
| `java -version` 是 17/25，不是 21 | 安装 Temurin 21，并把 `JAVA_HOME` 指向 JDK 21；`taybct.py` 优先使用 `JAVA_HOME`，重开终端后重试 |
| `mvn -v` 显示 Java version 不是 21 | Maven 读取 `JAVA_HOME`；修正 `JAVA_HOME` 后重开终端 |
| 只有 `java` 没有 `javac` | 安装的是 JRE；改装 JDK 21 |
| `install_env.py` 提示需要 sudo 密码 | 以管理员/root 手动执行它打印的命令，完成后重新运行 `check_env.py` |
| 安装后命令找不到 | 重开终端/AI 会话刷新 PATH；或按 `check_env.py` 输出的绝对路径设置 `JAVA_HOME`/`PATH` |

## 2. 创建项目

| 现象 | 原因 / 处理 |
|---|---|
| `git clone` 失败 | 检查网络/代理与仓库地址；确认 Git 已安装；目标目录不能非空 |
| 指定的 `--framework-version` 报「没有 tag/版本」 | 该来源没有该版本（如发版镜像缺历史 tag）。先用 `python scripts/list_versions.py --project <id>` 查看可用版本，让用户改选或换源码来源；不要静默回退最新 |
| git 模式同时传了 `--branch` 与 `--framework-version` | 二者互斥：默认分支升级用 `--branch`，锁定框架版本用 `--framework-version`，去掉其中一个 |
| 指定版本克隆后 `git status` 显示 detached HEAD | 正常：`git clone --branch <tag>` 会检出 tag 提交。`origin` 仍是框架仓库；升级用 `git fetch origin --tags && git checkout <新版本 tag>`，或先 `git checkout -b <分支>` 再合并业务改动 |
| `mvn archetype:generate` 失败 | 看末尾错误：常见为网络/Maven Central 不可达、`archetypeVersion` 不存在、`--dir` 目录名与 `artifactId` 不一致、目标目录非空。用 `--framework-version`（或 `--archetype-version`）指定版本；内网/离线需本地 Maven 仓库已有对应 archetype |
| 生成后 `ready=false`（缺 `taybct.py` / `spec/framework-spec.json`） | 当前拉取/生成的发布版本尚未包含本地开发 CLI。换用包含 `taybct.py` 与 `spec/` 的框架版本/来源；不要伪造 CLI 或跳过 init |
| archetype 生成目录没有 `.git` | 正常：archetype 模式更干净、无框架历史；如需版本管理自行 `git init` 并提交（先征得用户同意） |
| 目标目录已存在且非空 | 脚本拒绝覆盖；请用户换新目录，不要删除用户文件 |
| 前端 `clone_frontend.py` 返回 `need_token=true` | 前端模板仓库为私有库，需用户提供可拉取代码的 token（可向框架维护者申请，只读权限即可）；不要尝试匿名克隆；用户没有 token 时改选本地前端文件夹或暂不启用前端 |
| 前端 `clone_frontend.py` 返回 `token_rejected=true` | token 无效/已过期/无该私有仓库权限：请用户重新向框架维护者申请；Gitee 私人令牌可尝试 `--username <Gitee 用户名>` 或 token 用 `用户名:令牌` 形式；不要把 token 写入文件或输出，也不要在多次失败后绕过鉴权 |
| 前端拉取后 `origin` 地址 | 脚本成功后会把 `origin` 重置为不含 token 的干净地址；后续 `git pull` 更新私有库需重新提供 token |

## 3. init

| 现象 | 原因 / 处理 |
|---|---|
| 镜像拉取超时 / 失败 / 太慢 | 先确认已按阶段 1 配置 Docker 国内镜像源：`python scripts/docker_mirror.py --json` 查看 `configured`、`daemon_applied`，未生效则 `python scripts/docker_mirror.py --yes --restart --json` 并重启 Docker 后用 `docker info` 确认 `Registry Mirrors`；仍慢再加 `--registry docker.m.daocloud.io`（或 `TAYBCT_IMAGE_REGISTRY=host1,host2`）、调大 `--pull-timeout`、检查代理。离线：在联网机器 `python taybct.py images save`，把 `.taybct/images/*.tar` 拷到目标项目同目录，`python taybct.py images load`，再 `python taybct.py init --no-pull` |
| `docker_mirror.py` 报 `daemon.json 不是合法 JSON` | 先手动修复现有 `~/.docker/daemon.json`（Linux `/etc/docker/daemon.json`）；脚本不会覆盖损坏文件 |
| 写入 `daemon.json` / 重启 Docker 未生效 | 确认 `docker info` 输出 `Registry Mirrors:` 已含配置地址；Windows/macOS 退出并重启 Docker Desktop（或 `docker desktop restart`）；Linux `sudo systemctl restart docker` |
| `--no-pull` 报缺镜像 | 先 `images load`；或放入 `.taybct/rabbitmq/`（MQ 插件）等缓存；联网环境去掉 `--no-pull` |
| RabbitMQ 延迟插件下载失败 | 检查网络；可用 `TAYBCT_RABBITMQ_PLUGIN_URL` 指定地址，或手动把 `rabbitmq_delayed_message_exchange-3.13.0.ez` 放到 `.taybct/rabbitmq/` 后重跑 `init`；插件必须为 `[E*]` 运行态，仅 `[E ]` 表示未加载（等 MQ 就绪后重试） |
| 中间件端口被占用 | `init` 会自动改用空闲端口并写入 `.taybct/ports.json`，不要手动改 compose 或复用未知服务；如自动分配后仍冲突，检查是否有残留容器/进程，或先与用户确认清理 |
| 证书/密钥轮换失败（`GenKeys#rotate`） | 需要 JDK 21 + Maven（或项目自带 `gradlew`）；首次会编译测试代码并下载依赖，需网络；看 `init` 输出末尾构建错误。修复后重跑 `init`（不会重复轮换已完成的项目）；不要用 `--keep-keys` 绕过 |
| Nacos 配置导入失败 | 确认 Nacos 容器就绪（控制台 8080 / OpenAPI 8848 或重映射端口）；`init` 末尾会给出实际地址；检查 8080/8848 是否被占用（会自动重映射）；必要时用户明确同意后用 `--skip-nacos` 跳过（不推荐） |
| 数据库初始化失败（single 必需 PG） | 确认 PostgreSQL 容器运行且端口可达；`init` 会等待就绪；若容器内 `psql` 可用但宿主机端口冲突，查看 `.taybct/ports.json` 实际端口 |
| 首次 `init` 后登录密码不对 | 默认已把 `sys_user` 全部用户密码重置为 `123456`（或 `--default-password` 指定值）；若之前轮换过密钥不会再次重置；可用 `python taybct.py keys status` 查看状态，`python taybct.py keys rotate --default-password <新密码>` 重新轮换并重置 |
| 想跳过密钥轮换 | 不推荐；仅用户明确本机调试时 `--keep-keys`，且 `verify` 会 WARN |

## 4. run

| 现象 | 原因 / 处理 |
|---|---|
| 构建失败 | 查看 `logs/run/build.log` 末尾；常见为 JDK 版本不对、依赖下载失败（网络/代理）、内存不足。修复后重跑 `run` |
| 端口 9102 被占用 | 若为上次 `run` 启动会自动停止；否则是其他进程，请用户释放，不要强杀未知进程 |
| 模块启动失败 / 超时 | 查看 `logs/run/<模块>.log`；常见为 Nacos 不可达、Redis/PG 端口参数未注入（确认 `.taybct/ports.json` 存在）、数据库未初始化（先跑 `init`）、内存不足 |
| single 启动报 bcprov 验签相关错误 | 使用 `python taybct.py run`（内部已用 `jarmode=tools` 解包 + 平坦 classpath 启动），不要直接 `java -jar` |
| 想只启动部分模块 | `python taybct.py run --modules gateway,auth,module-system,admin-websocket`（按需选择，注意模块依赖） |

## 5. 前端

| 现象 | 原因 / 处理 |
|---|---|
| `frontend_info.py` 报缺少 `package.json` | 用户给的不是前端项目根目录；让用户确认目录 |
| 返回 `candidates`（多个子项目） | monorepo 根目录没有 `dev` 脚本；让用户选择 `candidates` 中具体子目录后重新探测 |
| 拉取前端后 `check_env.py --frontend` 报缺 `node` / `npm` / `pnpm` / `yarn` | 按 `components` 中 `required=true` 的缺失项安装：优先安装 nvm 后运行 `setup_frontend_env.py --dir <前端目录> --yes` 通过 nvm 安装匹配的 Node 与包管理器；`npm` 随 Node 安装；非必需工具缺失只会显示 `[SKIP]`，不影响继续 |
| `check_env.py --frontend` 显示 `[RECOMM] nvm` 未安装 | 推荐安装 nvm：`install_env.py --component nvm --dry-run` 展示计划，征得同意后 `--yes`；重开终端/AI 会话后运行 `setup_frontend_env.py --dir <前端目录> --json` → `--yes` 安装 Node 与包管理器 |
| `setup_frontend_env.py` 返回 `need_nvm=true` | 当前 Node 缺失/版本不符且未安装 nvm；先安装 nvm 并重开终端，再重跑脚本 |
| Windows 下 `nvm use` 失败（权限/符号链接） | 以管理员身份打开终端，或开启 Windows 开发者模式；或手动执行 `nvm use <版本>` 后重跑 `check_env.py` |
| macOS/Linux 新终端里 `nvm` 找不到 | 确认 shell 配置已加载 nvm：macOS Homebrew 在 `~/.zshrc` 配置 `NVM_DIR` 并 source `$(brew --prefix nvm)/nvm.sh`；Linux 确认 `~/.bashrc` 含 nvm 加载段，必要时 `source ~/.bashrc` 或重开终端 |
| Node 版本不满足 `engines.node` | 运行 `setup_frontend_env.py --dir <前端目录> --json` 查看计划（自动按 `engines.node` 选版本），确认后 `--yes` 通过 nvm 安装并切换；不要用不匹配的全局版本硬跑 |
| 缺 pnpm / yarn / 版本不符 | 优先由 `setup_frontend_env.py` 通过 corepack 激活项目 `packageManager` 指定版本；也可手动 `corepack enable && corepack prepare <packageManager 字段> --activate` |
| Windows 下 `corepack`/`npm`/`pnpm` 执行失败 | 脚本已兼容 `.cmd`；若仍失败，可在 PowerShell/cmd 中手动执行 `corepack enable` 后重试 `check_env.py` |
| 代理地址不是 9102 | 提示用户确认前端代理/环境变量（如 `VITE_SERVER_HOST`）是否指向 `http://127.0.0.1:9102`；不要擅自修改用户前端配置 |
| Windows 下 `pnpm dev` 因 `NODE_OPTIONS=...` 前缀失败 | 在 Git Bash 中直接运行 `NODE_OPTIONS=--max-old-space-size=4096 ./node_modules/.bin/vite`，或让用户在对应 shell 中执行 |
| 前端打不开 / 端口不对 | 看 dev server 日志里的实际端口；等待端口监听后再打开浏览器 |

## 6. verify

| 现象 | 原因 / 处理 |
|---|---|
| 证书/密钥 `WARN` | 仍在使用公开默认密钥；执行 `python taybct.py keys rotate`（会重置 `sys_user` 密码，先告知用户）后重跑 `verify` |
| `check-class-override.py` FAIL | 业务代码里存在与框架同 FQCN 的类（如 `io.github.taybct.tool.*`）；按输出移回业务包或改用扩展点 |
| `check-version-sync.py` FAIL | Maven 与 Gradle 版本不一致；按输出同步 `pom.xml` / `gradle.properties` |
| `docker-compose 与兼容矩阵` FAIL | `docker-compose.yml` 的镜像/版本/端口与 `spec/compatibility-matrix.yaml` 不一致；按规约修正 |
| `spec 规约文件` / `AI 规约文件` FAIL | 缺少 `spec/` 三件套、`AGENTS.md` 或 `llms.txt`；检查是否被误删 |

## 7. AI 操作留痕

| 现象 | 原因 / 处理 |
|---|---|
| 忘记执行 `ai_record.py baseline` | 尽快补建基线已无法追溯操作前状态；如实告知用户该次记录不完整，后续清理只依据已记录事件并逐项人工确认 |
| 脚本输出 `写入 AI 操作记录失败` | 台账目录不可写或 `--record` id 不存在；检查 `~/.taybct/ai-records/` 权限/`TAYBCT_AI_RECORD_DIR`，用 `ai_record.py list` 确认 `record_id` 后手动 `ai_record.py add` 补记 |
| `scan-init --phase after` 报未执行 before | 必须先在 `init` 前执行 `scan-init --phase before`；若已错过，用 `ai_record.py add` 手工补记并注明 |
| `cleanup-plan` 显示原有容器/配置受保护 | 正常：基线中已存在的容器、文件标记 `pre_existing=true`，清理计划不会处理；不要用 `docker compose down` 或删除整个 `.docker`/项目外文件 |
| 项目内没有 `.taybct/ai-record.json` | 执行 `ai_record.py attach --record <record_id> --project-dir <项目目录>` 补写指针；台账本身在 `~/.taybct/ai-records/` 不受影响 |

## 8. 原则

- 任何失败都先读错误输出/日志定位，不要盲目重试或绕过校验。
- 修复后重新执行对应阶段并如实汇报；`init` 可重复执行，`run` 会先停止上次由它启动的进程。
- 不确定是否应删除/停止/修改用户环境时，先询问用户。
