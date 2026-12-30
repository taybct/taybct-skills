---
name: spring-taybct-init
description: 初始化 spring-taybct 项目并完成本地开发闭环（init → run → verify）：检查并按需安装 Docker、JDK 21、Python、Git、Maven、Node 等环境；Docker 就绪后顺序探测并配置国内镜像加速源（registry-mirrors）；让用户选择项目类型（当前 cloud 微服务 / single 单体，后续可扩展）、源码来源（Gitee 克隆保留更新源，或 Maven archetype 生成更干净的项目）、框架版本（默认最新，可选历史版本如 3.5.5：git 模式检出对应 tag，archetype 模式使用对应版本 archetype）以及前端来源（从私有前端模板仓库用 token 拉取，或已有本地前端文件夹，或暂不启用）；拉取前端后检查 nvm 及 Node/npm/pnpm/yarn 等前端环境，未安装 nvm 时优先安装 nvm 并通过 nvm 安装项目所需 Node 版本与包管理器；全程记录 AI 操作留痕（基线环境 + AI 安装的组件、写入的配置、创建的目录、启动的中间件、init 生成/修改的配置文件），区分用户原有环境与 AI 新增内容，供后续删除项目/还原环境时作为依据；然后执行 init、run、verify 并启动前端交用户验证。当用户说“初始化 taybct 项目”“本地启动 cloud/single”“用 spring-taybct-init”“从零搭 taybct 环境并跑起来”“帮我装 Docker/Java 再初始化项目”“用 3.5.5 版本初始化”“拉取前端模板仓库”“查看 init 环境安装留痕台账”时使用。不适用于普通 Spring Boot 脚手架（用 spring-boot-maven-archetype）、taybct 发版（用 spring-taybct-release）、许可证合规（用 license-compliance）以及删除/卸载 init 安装的项目并清理还原 AI 环境与配置（用 spring-taybct-uninstaller）。
agent_created: true
---

# Spring-Taybct 初始化（init → run → verify）

帮助用户在任意电脑（包括什么环境都没有的新机器）上：准备开发环境 → 选择并创建/获取项目 → `init` → `run` → 可选前端 → `verify`，最后交付可访问的本地环境。

## 适用范围

- **适用**：`spring-taybct` 的 `cloud`（微服务）与 `single`（单体）项目的本地初始化、启动、验证；从零安装 Docker / JDK 21 等环境并配置 Docker 国内镜像加速源；从 Gitee 克隆或 Maven archetype 生成项目；用 token 拉取私有前端模板仓库或接入本地前端文件夹，并检查 Node/npm/pnpm/yarn 等前端环境。
- **不适用**：taybct 框架发版（用 `spring-taybct-release`）；普通 Spring Boot 工程（用 `spring-boot-maven-archetype`）；许可证合规（用 `license-compliance`）；删除/卸载本项目并清理还原 AI 安装的环境与配置（用 `spring-taybct-uninstaller`）。
- 支持的项目类型由 `references/projects.json` 注册表决定；**后续新增待补充项目只需往注册表追加条目**（见文末「新增待补充项目」）。当前仅 `cloud`、`single`。
- 文中 `<skill>` 指本技能目录（如 `~/.workbuddy/skills/spring-taybct-init` 或 `skills/spring-taybct-init`），`python` 指可用的 Python 3.9+ 命令（Windows 也可能是 `py -3`）。

## 红线（优先级高于流程效率）

1. **先问后做**：项目类型、源码来源、框架版本、目标目录、前端文件夹、可选中间件必须由用户选择；不得替用户猜路径或覆盖已有目录。
2. **安装系统环境前必须征得用户同意**：先用 `install_env.py --dry-run` 展示将执行的命令，用户同意后才加 `--yes`；不得静默安装、不得卸载/覆盖用户已有环境。
3. **不自动提交/推送**：创建或初始化后的项目代码、`git init`、提交与推送均由用户决定。
4. **密钥与密码如实告知**：首次 `init` 默认自动轮换公开默认证书/密钥，并把 `sys_user` 全部用户密码重置为 `123456`（可用 `--default-password` 修改）；不得擅自使用 `--keep-keys`（仅用户明确要求本机调试时可用，并告知 `verify` 会 WARN）。交付时必须提醒首次登录后修改密码。
5. **端口冲突交给 `init` 自动换端口**：不要手动改 compose、不要复用/强杀未知占用进程；`init` 会把映射写入 `.taybct/ports.json`，后续 `run` 自动沿用。`9102` 被未知进程占用时让用户释放。
6. **不修改用户前端配置**：只探测并启动前端；代理地址与 9102 不匹配时提示用户确认。
7. **Docker 国内镜像源按顺序配置且可回退**：Docker 就绪后，先 `docker_mirror.py --json` 只读检查；需要写入时先向用户展示将修改的 `daemon.json` 路径、新增镜像源与备份路径，**征得同意**后加 `--yes`（脚本自动备份原文件并保留其他字段）；不得覆盖无法解析的 `daemon.json`，不得在未重启验证的情况下声称已生效。
8. **前端 token 不落盘、不回显**：私有前端仓库的 token 由用户提供（可向框架维护者申请），只通过 `clone_frontend.py --token` 或环境变量 `TAYBCT_FRONTEND_TOKEN` 传入；不得把 token 写入项目文件、命令日志、交付总结或 git remote 地址；脚本成功后会自动把 `origin` 重置为不含 token 的地址。拉取失败时让用户确认/重新申请 token，或改选本地前端文件夹/暂不启用，不要绕过鉴权。
9. **前端环境优先用 nvm 管理**：检查前端环境时必须同时检查 nvm；已安装 nvm 时用 `setup_frontend_env.py` 按项目 `engines.node` / `packageManager` 安装/切换 Node 并激活包管理器；未安装 nvm 时优先建议并经用户同意安装 nvm（`install_env.py --component nvm`），再安装 Node 与包管理器；不要把前端环境检查跳过直接 `install` / `dev`。
10. **全程留痕、先基线后操作**：阶段 0 确定项目目录/前端目录后，在**任何安装、写配置、创建项目、拉取前端、init 之前**，必须先执行 `ai_record.py baseline` 建立操作台账并记下 `record_id`；之后 `install_env.py`、`docker_mirror.py`、`create_project.py`、`clone_frontend.py`、`setup_frontend_env.py` 执行时必须带 `--record <record_id>`，`taybct.py init` 前后必须执行 `ai_record.py scan-init --phase before/after`。台账区分「用户原有环境/配置」与「AI 安装/创建/修改」，后续删除项目或还原环境只能以 `ai_record.py cleanup-plan` 为依据，**只清理 AI 创建的内容，不得删除/覆盖基线中已有的工具、容器、配置和文件**；任何删除/还原命令必须先征得用户确认，脚本默认只输出计划不执行。
11. **如实报告**：任何一步失败都要说明失败阶段、原因与修复建议；不要把未验证的步骤说成成功；`verify` 必须真实执行。

## 阶段 0：交互选择（使用提问工具，如 AskUserQuestion）

先读 `references/projects.json`，再依次确认（用户已明确给出的值直接采用）：

1. **项目类型**：列出注册表中全部项目（当前 `cloud（微服务）`、`single（单体）`）。每个项目的说明、必需/可选中间件见注册表。
2. **源码来源与框架版本**：
   | 选项 | 特点 | 后续升级 |
   |---|---|---|
   | `git 克隆（带更新源）` | 从注册表 `git.url` 克隆到本地，保留 `.git` 与框架历史；文件较多 | 在项目根 `git fetch origin && git pull` 合并框架更新 |
   | `Maven archetype 生成（更干净）` | 用 Maven Central 上对应版本的 archetype 生成新项目，无框架 git 历史；需要 Maven 与网络 | 无自动更新源；升级时用新版 archetype 生成新项目并迁移业务代码（参考 `spec/changelog.json`） |

   选定源码来源后，再确认**框架版本**（默认最新，允许选历史版本）：
   - 运行 `python <skill>/scripts/list_versions.py --project <项目> --json` 获取该来源的可选版本（`git` 为远端仓库的稳定版本 tag，`archetype` 为 Maven Central 上的 archetype 版本），把最新版与最近几个历史版本展示给用户选择（如默认 `3.5.6`，可选 `3.5.5`）。
   - 用户未指定 → 使用最新版本（`--framework-version latest` 或省略）；用户指定历史版本（如 `3.5.5`）→ 创建时传 `--framework-version 3.5.5`：
     - `git` 模式：按该版本的 tag 克隆（`git clone --branch <版本>`，处于 detached HEAD；`origin` 仍指向框架仓库，可作为更新源）；
     - `archetype` 模式：用该版本的 archetype 生成（`io.github.taybct:<artifactId>:<版本>`）。
   - 若所选来源没有该版本（`list_versions.py` 中看不到该 tag/版本），如实告知用户可选版本并请其改选；不要静默回退到最新。老版本项目若缺 `taybct.py` / `spec/framework-spec.json`（`ready=false`），也如实说明并请用户换一个包含本地开发 CLI 的版本。

   然后确认**目标目录**（必须不存在或为空）。选 archetype 时再确认 `groupId`（默认 `com.example`）、`artifactId`（默认取目录名）、`version`（默认 `1.0.0`）、`package`（默认同 groupId）。
3. **前端项目**（读取 `references/projects.json` 的 `frontend` 配置）：
   - `从 git 拉取前端模板仓库（需 token）`：默认仓库为注册表 `frontend.templateRepo`（`https://gitee.com/taybct/gx-web-monorepo-template.git`，**私有仓库，不能匿名拉取**）。选择此项后**必须请用户提供可拉取代码的 token**（只读权限即可，可向框架维护者申请）；同时确认前端克隆目标目录（必须不存在或为空）。用户没有 token 时，改为请其向维护者申请，或改选本地文件夹/暂不启用；不要尝试匿名克隆或绕过鉴权。token 只在拉取命令中使用，不回显、不写入文件。
   - `已有本地前端文件夹`：请用户给出绝对路径。
   - `暂不启用前端（仅后端）`。用户已明确给出的值直接采用。
4. **可选中间件（多选）**：`mq`（RabbitMQ，自动装延迟消息插件）、`es`（Elasticsearch）、`logstash`（ELK，含 es）、`rustfs`（RustFS 对象存储）、不需要。
5. **例外**：若当前目录或用户指定目录已经是包含 `taybct.py` 与 `spec/framework-spec.json` 的项目，跳过阶段 2 直接进入 `init`。
6. **创建操作台账（留痕基线，必须在任何安装/写配置/创建/init 之前）**：确定目标项目目录与前端目录后立即执行：
   ```bash
   python <skill>/scripts/ai_record.py baseline --project-dir <目标目录> --project <cloud|single> --mode <git|archetype> [--frontend-dir <前端目录>] --json
   ```
   记下返回的 `record_id` 与 `path`（台账默认在 `~/.taybct/ai-records/<record_id>.json`，项目删除后仍保留）。基线会记录操作前已有的工具/版本、Docker 镜像源与容器/卷/镜像、目标目录与前端目录是否已存在，后续所有脚本都带 `--record <record_id>`。已存在的项目也先做 baseline（会被标记为「原有」）。

## 阶段总览

| 阶段 | 做什么 | 关键命令 / 判定 | 详见 |
|---|---|---|---|
| 0 | 基线留痕（最先执行） | `ai_record.py baseline`；记下 `record_id`，后续脚本都带 `--record <id>` | `references/workflow.md` |
| 1 | 环境检查与按需安装 | `check_env.py` → 缺失时 `install_env.py --record <id>`；全部必需项 `ok`；Docker 就绪后用 `docker_mirror.py --record <id>` 检查并配置国内镜像源 | `references/environment.md` |
| 2 | 创建/获取项目 | `create_project.py --record <id>`；`ready=true`（存在 `taybct.py` 与 `spec/`）；前端选 git 时用 `clone_frontend.py --token --record <id>` 拉取 | `references/workflow.md` |
| 3 | 初始化中间件与数据 | init 前 `ai_record.py scan-init --phase before` → `python taybct.py init [--with ...]` → init 后 `scan-init --phase after`；退出码 0 | `references/workflow.md` |
| 4 | 构建并启动后端 | `python taybct.py run`；模块端口就绪 | `references/workflow.md` |
| 5 | 前端（可选） | `check_env.py --frontend` 检查 nvm 与 Node/npm/pnpm/yarn → 未装 nvm 时 `install_env.py --record <id>` 安装 nvm → `setup_frontend_env.py --record <id>` 通过 nvm 安装 Node/包管理器 → `frontend_info.py` → 安装依赖 → 后台启动 → 浏览器验证 | `references/workflow.md` |
| 6 | 门禁校验 | `python taybct.py verify`；期望 `verify: 6/6 通过` | `references/workflow.md` |
| 7 | 交付总结 | 路径、端口、账号密码提示、verify 结果、停止命令、**操作台账与清理/还原依据** | 本文件 |

## 阶段 1：环境检查与安装

1. 若连 `python` 都没有：先按 `references/environment.md` 安装 Python 3.9+（Windows `winget install -e --id Python.Python.3.12`；macOS `brew install python@3.12`；Linux `apt/dnf/pacman install python3`），重开终端后再继续。
2. 运行（`--frontend` 仅在选择前端文件夹时带）：
   ```bash
   python <skill>/scripts/check_env.py --project <cloud|single> --mode <git|archetype> [--frontend <dir>] --json
   ```
   - 必需项：Python 3.9+、JDK 21（含 `javac`，优先 `JAVA_HOME`）、Docker 守护进程 + Compose v2；`git` 模式需 Git；`archetype` 模式需 Maven；选了前端则还需匹配的 Node 与包管理器（pnpm/npm/yarn/bun）。
   - 输出 `ok=true` 才进入阶段 2；`issues` 列出待处理项，`hint` 给出安装建议。
3. 有缺失项时：把缺失列表与 `python <skill>/scripts/install_env.py --component <组件列表> --dry-run` 的计划展示给用户，**征得同意**后执行：
   ```bash
   python <skill>/scripts/install_env.py --component java,docker --yes --record <record_id>
   ```
   - `--record` 会让脚本把本次安装的组件、命令与卸载提示写入操作台账（`category=env`）；不要省略，否则后续无法区分哪些环境是 AI 装的。
   - Docker Desktop（Windows/macOS）需要管理员权限/WSL2，可能要求重启或重新登录；安装后要**手动启动 Docker Desktop** 并等 `docker info` 成功。Linux 需要 sudo；若脚本提示无法自动安装（需要密码/无包管理器），把 `references/environment.md` 的对应手动步骤给用户。
   - JDK 安装后若当前终端 `PATH` 未刷新：按 `check_env.py` 输出的 JDK 21 路径设置 `JAVA_HOME`（如 `C:\Program Files\Eclipse Adoptium\jdk-21*`），或让用户重开终端/AI 会话后再检查。`JAVA_HOME` 指向 JDK 21 时即使 PATH 上默认 java 版本不同也可用（`taybct.py` 优先 `JAVA_HOME`）。
   - 不要跳过环境检查直接 `init`；Docker 未运行、JDK 非 21 时后续必然失败。
4. **配置 Docker 国内镜像源（顺序执行，必须在 `init` 之前完成）**：实测直连 Docker Hub 拉镜像很慢，所以 Docker 就绪后立即处理：
   ```bash
   python <skill>/scripts/docker_mirror.py --json
   ```
   - 脚本按顺序探测内置候选国内镜像站（daocloud、1ms、xuanyuan、1panel 等），读取现有 `daemon.json`（Windows/macOS `~/.docker/daemon.json`，Linux `/etc/docker/daemon.json`）。`action_needed=true` 表示需要写入（`configured=false` 尚未配置国内镜像源；已配置时默认不改，`--add` 可追加其他可达候选源）；`daemon_applied=false` 表示守护进程尚未加载配置。
   - 先向用户展示将修改的配置文件路径、将写入的 `selected_mirrors`、备份方式与是否需要重启；**征得同意**后执行（脚本自动备份为 `daemon.json.bak-时间戳` 并保留用户其他字段/已有镜像源）：
     ```bash
     python <skill>/scripts/docker_mirror.py --yes --restart --record <record_id> --json
     ```
   - `--record` 会把 `daemon.json` 原是否存在、写入前后镜像源、备份路径记录到台账（`category=docker-config`），后续还原时据此恢复备份或删除 AI 新建的文件。
   - 若 `--restart` 未成功或输出 `restart_required=true`：Windows/macOS 让用户退出并重新启动 Docker Desktop（或执行 `docker desktop restart`）；Linux 执行 `sudo systemctl restart docker`；等待 `docker info` 成功后重跑 `docker_mirror.py --json`，确认 `configured=true`、`daemon_applied=true` 再继续。
   - 无法解析的 `daemon.json` 不要覆盖，如实报告让用户修复；该步骤只读探测不会修改文件。若写入后 `init` 仍慢，可再加 `--registry docker.m.daocloud.io`（或 `TAYBCT_IMAGE_REGISTRY`）。

## 阶段 2：创建项目

```bash
# 列出可选框架版本（先让用户选择；默认最新）
python <skill>/scripts/list_versions.py --project cloud --json

# Gitee 克隆（保留更新源；默认最新版本分支）
python <skill>/scripts/create_project.py --project cloud --mode git --dir <目标目录> --record <record_id> --json

# Gitee 克隆指定框架版本（检出该版本 tag，如 3.5.5）
python <skill>/scripts/create_project.py --project cloud --mode git --dir <目标目录> \
  --framework-version 3.5.5 --record <record_id> --json

# Maven archetype 生成（更干净；默认最新 archetype 版本）
python <skill>/scripts/create_project.py --project single --mode archetype --dir <目标目录> \
  --group-id com.example --artifact-id <目录名> --version 1.0.0 --package com.example --record <record_id> --json

# Maven archetype 指定框架版本（使用该版本的 archetype）
python <skill>/scripts/create_project.py --project single --mode archetype --dir <目标目录> \
  --framework-version 3.5.5 --group-id com.example --artifact-id <目录名> --version 1.0.0 --package com.example --record <record_id> --json
```

- 看 JSON 的 `ready` 与 `warnings`：
  - `ready=true`：继续阶段 3；`update_note` 记录到交付总结（git 模式有更新源，archetype 模式无）。
  - `ready=false`：缺少 `taybct.py` 或 `spec/framework-spec.json`，说明当前拉取/生成的版本尚未包含本地开发 CLI。如实告诉用户 `missing` 与 `warnings`，建议换用包含 CLI 的版本/来源；**不要伪造或跳过 `taybct.py`**。
- 脚本拒绝覆盖非空目录；archetype 模式要求 `--dir` 目录名与 `artifactId` 一致（Maven 以 artifactId 建目录）。archetype 生成目录默认没有 `.git`，仅提示可按需 `git init`，不要自动提交。
- 源码来源对比与升级方式详见 `references/workflow.md`。
- `--record <record_id>` 会把「项目由 AI 创建、方式/版本、目录创建前是否存在」写入台账（`category=project`），用于后续删除项目时判断是否可整体移除。
- **前端选择「从 git 拉取」时**（目标目录必须不存在或为空；token 由用户提供，可向框架维护者申请）：
  ```bash
  python <skill>/scripts/clone_frontend.py --dir <前端目录> --token <用户提供的token> --record <record_id> --json
  # 也可用环境变量避免 token 出现在参数里：
  # TAYBCT_FRONTEND_TOKEN=<token> python <skill>/scripts/clone_frontend.py --dir <前端目录> --record <record_id> --json
  ```
  - 成功：`ok=true`，脚本已把 `origin` 重置为不含 token 的地址（token 不落盘）；`dir` 作为阶段 5 的前端文件夹，**立即执行阶段 5 第 1~3 步检查前端环境（含 nvm）并安装所需 Node/包管理器**。
  - 失败：`need_token=true` 表示未提供 token；`token_rejected=true` 表示 token 无效/已过期/无该私有仓库权限——请用户重新提供或向框架维护者重新申请 token（Gitee 私人令牌可尝试 `--username <Gitee 用户名>`，或 token 用 `用户名:令牌` 形式），也可改选本地前端文件夹/暂不启用前端；不要反复重试或绕过鉴权。不要在回复/总结/项目文件中回显 token。
  - 可选 `--branch <分支/tag>`、`--repo <地址>`；拉取后运行 `check_env.py --frontend <前端目录>` 检查前端环境。`--record` 会记录前端目录由 AI 拉取（不记录 token）。

## 阶段 3：init

```bash
cd <目标目录>
# init 前：记录项目文件/配置/中间件的操作前基线（会备份已有的 keys/sqlite/sql/nacos 等配置）
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <目标目录> --phase before --json

python taybct.py init [--with mq,es,logstash,rustfs]

# init 后（无论成功还是中途失败都执行，记录已完成的部分）：对比并写入新建/修改的配置文件、中间件容器/卷/网络/镜像
python <skill>/scripts/ai_record.py scan-init --record <record_id> --project-dir <目标目录> --phase after --scaffold <cloud|single> --json
```

- `scan-init --phase after` 会区分：AI 启动的中间件容器（`by_ai=true`）与 init 前已在运行的容器（`pre_existing=true`，属于用户原有环境）；AI 新建/修改的配置文件（如 `.taybct/ports.json`、`_ini/keys/*`、`_ini/sqlite/taybct.db`、`_ini/nacos/nacos-config.zip`）与原有未改动文件，并在项目写入 `.taybct/ai-record.json` 指针（全局台账在 `~/.taybct/ai-records/`，删除项目后仍保留）。
- `--scaffold` 必须与项目类型一致（`cloud` / `single`），用于按 `taybct-<scaffold>-*` 过滤中间件容器。

- 运行前可向用户简述 `init` 顺序（完整版见 `references/workflow.md`）：检查 Docker → 证书/密钥检查与自动轮换（首次约 1 分钟）→ 端口占用自动重映射 → 拉取/复用镜像并启动中间件 → 等待就绪 → 安装 RabbitMQ 延迟插件（如启用 mq）→ 应用 ES 索引模板（如启用 es）→ cloud 导入 Nacos 配置 → 初始化数据库 → 打印中间件入口与下一步。
- 不要加 `--keep-keys`，除非用户明确要求且接受 `verify` 警告。`--skip-nacos` / `--skip-db` 仅在用户明确要求时使用。
- 镜像拉取慢或失败：正常情况下阶段 1 第 4 步已配置好 Docker 国内镜像源（`registry-mirrors`）；若仍慢，先确认 `docker info` 的 `Registry Mirrors` 包含已配置地址且已重启生效，再考虑加 `--registry docker.m.daocloud.io`（或用户指定镜像源）；离线场景按 `references/troubleshooting.md` 使用 `images save/load` + `--no-pull`。
- 失败时读错误信息定位（常见：Docker 未启动、镜像拉取超时、密钥轮换构建失败），修复后重跑；`init` 可重复执行（已轮换密钥不会再次重置密码）。

## 阶段 4：run

```bash
python taybct.py run
```

- cloud 默认启动 `gateway,auth,module-system,admin-websocket` 四个模块（`--modules` 可指定子集）；single 启动 `run` 模块；日志在 `logs/run/`，运行状态在 `.taybct/run.json`。
- 成功判定：命令返回 0 且输出“全部模块已启动”；再确认入口 URL 可访问（cloud/single 默认 `http://localhost:9102/pureadmin/index.html`，备选 `/login`；以注册表 `run.entryUrl` 为准）。
- 若 `run` 报端口 9102 被占用：若是上次 `run` 启动的进程，命令会自动先停止；否则请用户释放端口，不要强杀未知进程。
- 交付前保持后端运行；用户要求停止时用 `python taybct.py run --stop`。

## 阶段 5：前端（git 拉取或本地文件夹都要先检查前端环境）

1. **检查前端环境（nvm 与 Node、npm、pnpm、yarn 等）**——无论前端来自 `clone_frontend.py` 拉取还是本地文件夹，都必须先做：
   ```bash
   python <skill>/scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend <前端文件夹> --json
   python <skill>/scripts/frontend_info.py --dir <前端文件夹> --json
   ```
   - `check_env.py` 的 `components` 包含 `nvm`（`recommended=true`，缺失时列入 `recommended_missing` 并给出 `[RECOMM]` 提示）与 `node`、`npm`、`pnpm`、`yarn`、`bun`；其中 `node` 与项目实际使用的包管理器为必需项（`required=true`），`issues` 列出缺失/版本不符的必需项。
   - `frontend_info.py` 的 `nvm`、`tools`、`required_tools`、`missing_required_tools` 给出 nvm 与每个工具的路径/版本/状态；`ok=false` 时先不要安装依赖或启动。
2. **nvm：已安装最好；未安装则优先安装 nvm**：
   - 若 `components.nvm.status == "ok"`：直接进入下一步，用 nvm 管理 Node 版本。
   - 若缺失（`recommended_missing` 含 `nvm`）：向用户说明「推荐使用 nvm 管理 Node 版本，便于按项目要求切换」，展示 `python <skill>/scripts/install_env.py --component nvm --dry-run` 的计划，**征得同意**后执行 `--yes --record <record_id>`；安装后让用户**重新打开终端/AI 会话**（Windows nvm-windows 的 `nvm use` 需要管理员权限或开启开发者模式；macOS Homebrew 安装需按提示在 `~/.zshrc` 配置 `NVM_DIR` 与 `nvm.sh`；Linux 安装脚本需重开终端加载）。若用户拒绝或 nvm 安装失败，可退回系统 Node 直接用 `install_env.py --component node,pnpm|yarn --record <record_id>`，但要如实说明并确保 `check_env.py` 必需项满足。
3. **通过 nvm 安装项目所需 Node 版本与包管理器**（先看计划，再征得同意）：
   ```bash
   python <skill>/scripts/setup_frontend_env.py --dir <前端文件夹> --json
   # 确认计划后执行（按 engines.node 选择 Node 版本；可用 --node-version 覆盖）
   python <skill>/scripts/setup_frontend_env.py --dir <前端文件夹> --yes --record <record_id> --json
   ```
   - 脚本读取 `engines.node` / `packageManager`：当前 Node 不满足时通过 nvm 安装并切换（`nvm install <target>` / `nvm use <target>`，macOS/Linux 额外设置 `nvm alias default`），再用 `corepack enable && corepack prepare <packageManager> --activate` 激活 pnpm/yarn（无 corepack 时回退 `npm install -g`）。
   - 返回 `need_nvm=true`：尚未安装 nvm → 回到第 2 步先安装 nvm；执行后重开终端/AI 会话，再重跑 `check_env.py --frontend` 与 `frontend_info.py` 确认 `ok=true`。
4. 探测前端项目（若上一步 `frontend_info.py` 返回 `candidates`，让用户选择具体子目录后重新探测）。
5. 需要安装依赖（`needs_install=true`）时，先征得用户同意，再在 frontend 目录执行 JSON 给出的 `install_command`（如 `pnpm install`）。
6. 后台启动 `dev_command`（如 `pnpm dev`；用工具的后台运行能力，工作目录为前端文件夹），等待 `port` 监听；若日志显示实际端口不同，以日志为准。
7. 用内置浏览器/系统浏览器打开 `http://127.0.0.1:<port>/` 交用户验证；后端网关地址应为 `http://127.0.0.1:9102`。代理不匹配时只提示，不修改用户前端配置。
8. 前后端都保持运行，用户确认页面正常后再继续 `verify` 与总结。

## 阶段 6：verify

```bash
python taybct.py verify
```

- 期望输出：`verify: 6/6 通过`，检查项为：spec 规约文件、AI 规约文件、`check-class-override.py`、`check-version-sync.py`、docker-compose 与兼容矩阵、证书/密钥。
- 若证书/密钥为 `WARN`（仍是公开默认值）：执行 `python taybct.py keys rotate`（会重置 `sys_user` 密码，先告知用户）后重跑 `verify`。
- 有 `FAIL`：按输出定位并修复后重跑，不得跳过或只口头报告成功。
- `verify` 是静态门禁，不会停止 `run` 启动的进程。

## 阶段 7：交付总结

向用户给出：

- 项目目录、项目类型（cloud/single）、来源方式（git 给出更新命令；archetype 说明无更新源及升级方式）、框架版本（`git` 若按 tag 检出，说明处于 detached HEAD 及升级方式）。
- 中间件入口与端口（如 `.taybct/ports.json` 有重映射，列出实际端口；Nacos 控制台 `nacos/nacos`，PostgreSQL `postgres/password` 等以 init 输出为准）。
- 默认账号密码提示：`sys_user` 全部用户密码已重置为 `123456`（或用户指定密码），首次登录后请修改。
- 后端入口（默认 `http://localhost:9102/pureadmin/index.html`）、前端地址（如有；若前端来自 git 拉取，说明 `origin` 为不含 token 的干净地址，后续更新私有仓库需重新提供 token）。
- `verify` 实际结果（如 `6/6 通过`）。
- 停止方式：`python taybct.py run --stop`；停止前端后台进程；如用户要求停止中间件：`docker compose -p taybct-<cloud|single> down`（不要擅自停止）。
- **操作台账（留痕）**：给出 `record_id` 与台账路径（`~/.taybct/ai-records/<record_id>.json`，项目内 `.taybct/ai-record.json` 有指针），并简述：哪些环境组件是 AI 安装的、哪些是用户原有；`daemon.json` 是否被 AI 修改及备份位置；哪些中间件容器/卷/网络是 AI 创建的、哪些是原有；哪些配置文件是 AI 新建/修改的。后续用户想删除项目或还原环境时，执行：
  ```bash
  python <skill>/scripts/ai_record.py show --record <record_id>
  python <skill>/scripts/ai_record.py cleanup-plan --record <record_id>   # 只输出建议步骤，不自动删除
  ```
  清理/还原只能按 `cleanup-plan` 只处理 AI 创建的内容，保留 `pre_existing_protected` 中的原有环境与配置；执行任何删除命令前必须先征得用户确认。**若用户要真正删除/卸载项目并清理 AI 安装的环境与配置（而不只是看建议清单），优先分发/使用 `spring-taybct-uninstaller` 技能**，它会直接读取本台账、先出只读计划并在用户确认范围后安全执行。
- 后续升级：git 模式默认分支在项目根 `git fetch origin && git pull`；若创建时选了历史版本（detached HEAD tag），升级用 `git fetch origin --tags && git checkout <新版本 tag>`（或先 `git checkout -b <分支>` 再合并），然后重跑 `python taybct.py init`（幂等）、`run`、`verify`；archetype 模式用新版 archetype 生成新项目并按 `spec/changelog.json` 迁移。

## 操作留痕与删除/还原依据（`ai_record.py`）

台账用于回答两个问题：**哪些环境/中间件/配置是 AI 做的，哪些是用户本来就有的**；用户后续想删除项目或还原环境时，只处理 AI 创建的内容。

- **存放位置**：全局台账 `~/.taybct/ai-records/<record_id>.json`（可用 `TAYBCT_AI_RECORD_DIR` 覆盖），项目内指针 `<项目>/.taybct/ai-record.json`。删除项目不会删除全局台账；操作前备份的原有配置在 `~/.taybct/ai-records/backups/<record_id>/`。
- **记录内容**：
  - 基线（`baseline`）：操作前已存在的工具及版本、Docker `daemon.json` 路径/是否存在/镜像源/哈希、运行中容器/卷/网络/镜像、目标目录与前端目录是否存在/为空。
  - 事件（`events`）：`env`（AI 安装的 java/docker/nvm/Node/包管理器等，含卸载提示）、`docker-config`（`daemon.json` 写入前后镜像源与备份路径）、`project`（AI 创建的项目目录与方式/版本）、`frontend`（AI 拉取的前端仓库）、`middleware`（AI 启动的容器/卷/网络/镜像 vs 原有容器）、`config` / `project-file`（init 新建/修改的项目文件及回滚方式：删除文件 / 备份还原 / `git checkout`）、`init`（汇总）。
- **脚本自动留痕**：`install_env.py`、`docker_mirror.py`、`create_project.py`、`clone_frontend.py`、`setup_frontend_env.py` 带 `--record <record_id>` 时会在成功后自动追加事件；`scan-init` 负责 init 前后的文件/中间件对比。台账写入失败只告警，不影响主流程，但必须如实告知用户留痕不完整。
- **查看**：`python <skill>/scripts/ai_record.py show --record <record_id>`（或 `--project-dir <项目目录>`）；`list` 列出本机所有记录。
- **清理/还原**：`python <skill>/scripts/ai_record.py cleanup-plan --record <record_id>`（或 `--project-dir <项目目录>`）只输出建议步骤（含受保护的原有环境清单），**不会自动执行**；`safe=false` 的步骤需用户重点确认。不要绕过台账直接删除用户原有容器、`daemon.json` 或项目外文件。需要交互式确认范围并实际执行「删项目 + 清 AI 环境/中间件 + 还原配置」时，交给 **`spring-taybct-uninstaller`** 技能（与本台账格式完全兼容）。
- 已有项目但缺少记录指针时，可用 `ai_record.py attach --record <record_id> --project-dir <项目目录>` 补写指针；没有历史记录的老项目无法追溯哪些是 AI 做的，只能按 `cleanup-plan` 的通用建议人工确认。

## 新增待补充项目

1. 编辑 `references/projects.json`，在 `projects` 数组追加一个条目（保持 `schema` 不变）：
   ```json
   {
     "id": "新项目 id",
     "name": "展示名称（如 cloud（微服务））",
     "description": "项目架构与本地依赖说明",
     "git": { "url": "https://gitee.com/taybct/xxx.git", "branch": "main", "updateSource": true, "updateNote": "..." },
     "archetype": { "groupId": "io.github.taybct", "artifactId": "xxx-archetype",
                    "metadataUrl": "https://repo1.maven.org/maven2/.../maven-metadata.xml", "fallbackVersion": "x.y.z" },
     "services": { "required": ["redis"], "optional": [{ "id": "mq", "label": "..." }] },
     "run": { "defaultModules": "...", "port": 9102, "entryUrl": "http://localhost:9102/...", "fallbackUrl": "..." },
     "frontend": { "proxyTarget": "http://127.0.0.1:9102" }
   }
   ```
2. 脚本（`create_project.py`、`check_env.py`）自动按注册表读取，无需改代码；`SKILL.md` 阶段 0 会自动列出新项目。
3. 如果新项目的 `taybct.py` 命令/中间件/端口与 cloud/single 不同，在本文件对应阶段与 `references/workflow.md` 补充说明；若 `spec/framework-spec.json` 的 `framework.scaffold` 不是 `cloud`/`single`，需先扩展该项目自身的 `taybct.py`。

## 脚本与参考文档

| 路径 | 用途 |
|---|---|
| `references/projects.json` | 项目注册表（cloud/single 及后续扩展） |
| `references/environment.md` | Windows / macOS / Linux 安装 Docker、JDK 21、Python、Git、Maven、Node 的详细方法与验证 |
| `references/workflow.md` | 两种源码来源对比与升级、init 详细顺序、run/verify、前端、停止命令 |
| `references/troubleshooting.md` | 环境、镜像、端口、密钥、构建、前端、verify 常见问题 |
| `scripts/ai_record.py` | AI 操作留痕：`baseline` 记录操作前基线、`attach` 写项目指针、`add` 追加事件、`scan-init` 对比 init 前后文件与中间件、`show` 查看「AI 创建 vs 用户原有」、`cleanup-plan` 生成删除/还原建议（不执行）、`list` 列出记录 |
| `scripts/check_env.py` | 只读环境探测（`--project --mode --frontend --json`）；含 Docker 镜像源状态与前端 nvm/Node/npm/pnpm/yarn 工具链检查 |
| `scripts/install_env.py` | 按系统安装缺失组件（默认打印计划，`--yes` 才执行；支持 nvm/node/pnpm/yarn 等；`--record` 自动留痕） |
| `scripts/setup_frontend_env.py` | 按前端项目 `engines.node`/`packageManager`，通过 nvm 安装/切换 Node 并激活 pnpm/yarn（默认只打印计划，`--yes` 执行；`--record` 自动留痕） |
| `scripts/docker_mirror.py` | 检查并按顺序配置 Docker 国内镜像加速源（`registry-mirrors`）；默认只读，`--yes` 备份并写入，`--restart` 尝试重启 Docker；`--record` 自动留痕 |
| `scripts/create_project.py` | 按注册表 git 克隆或 archetype 生成项目（`--framework-version` 指定框架版本；`--record` 自动留痕） |
| `scripts/clone_frontend.py` | 用用户提供的 token 拉取私有前端模板仓库（token 不回显、不落盘、成功后重置 origin；`--record` 自动留痕） |
| `scripts/list_versions.py` | 只读列出可选框架版本（git tag / archetype 版本） |
| `scripts/frontend_info.py` | 只读探测前端文件夹（包管理器、命令、端口、代理、Node 版本、nvm 与 node/npm/pnpm/yarn/bun 工具链） |

## 约束

- 不把用户密码、token、代理凭据写入项目文件或输出；安装命令只来自脚本生成或 `references/environment.md`。
- 任何系统级安装、依赖安装、删除/覆盖操作前先确认；用户拒绝时给出替代方案或停止，不强行继续。
- 汇报必须包含实际验证结果与遗留问题，不把计划或未执行的步骤描述为已完成。
