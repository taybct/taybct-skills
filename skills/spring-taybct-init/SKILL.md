---
name: spring-taybct-init
description: 初始化 spring-taybct 项目并完成本地开发闭环（init → run → verify）：检查并按需安装 Docker、JDK 21、Python、Git、Maven、Node 等环境；让用户选择项目类型（当前 cloud 微服务 / single 单体，后续可扩展）、源码来源（Gitee 克隆保留更新源，或 Maven archetype 生成更干净的项目）、框架版本（默认最新，可选历史版本如 3.5.5：git 模式检出对应 tag，archetype 模式使用对应版本 archetype）以及本地前端项目文件夹；然后执行 init、run、verify 并启动前端交用户验证。当用户说“初始化 taybct 项目”“本地启动 cloud/single”“用 spring-taybct-init”“从零搭 taybct 环境并跑起来”“帮我装 Docker/Java 再初始化项目”“用 3.5.5 版本初始化”时使用。不适用于普通 Spring Boot 脚手架（用 spring-boot-maven-archetype）、taybct 发版（用 spring-taybct-release）或许可证合规（用 license-compliance）。
agent_created: true
---

# Spring-Taybct 初始化（init → run → verify）

帮助用户在任意电脑（包括什么环境都没有的新机器）上：准备开发环境 → 选择并创建/获取项目 → `init` → `run` → 可选前端 → `verify`，最后交付可访问的本地环境。

## 适用范围

- **适用**：`spring-taybct` 的 `cloud`（微服务）与 `single`（单体）项目的本地初始化、启动、验证；从零安装 Docker / JDK 21 等环境；从 Gitee 克隆或 Maven archetype 生成项目；接入本地前端文件夹。
- **不适用**：taybct 框架发版（用 `spring-taybct-release`）；普通 Spring Boot 工程（用 `spring-boot-maven-archetype`）；许可证合规（用 `license-compliance`）。
- 支持的项目类型由 `references/projects.json` 注册表决定；**后续新增待补充项目只需往注册表追加条目**（见文末「新增待补充项目」）。当前仅 `cloud`、`single`。
- 文中 `<skill>` 指本技能目录（如 `~/.workbuddy/skills/spring-taybct-init` 或 `skills/spring-taybct-init`），`python` 指可用的 Python 3.9+ 命令（Windows 也可能是 `py -3`）。

## 红线（优先级高于流程效率）

1. **先问后做**：项目类型、源码来源、框架版本、目标目录、前端文件夹、可选中间件必须由用户选择；不得替用户猜路径或覆盖已有目录。
2. **安装系统环境前必须征得用户同意**：先用 `install_env.py --dry-run` 展示将执行的命令，用户同意后才加 `--yes`；不得静默安装、不得卸载/覆盖用户已有环境。
3. **不自动提交/推送**：创建或初始化后的项目代码、`git init`、提交与推送均由用户决定。
4. **密钥与密码如实告知**：首次 `init` 默认自动轮换公开默认证书/密钥，并把 `sys_user` 全部用户密码重置为 `123456`（可用 `--default-password` 修改）；不得擅自使用 `--keep-keys`（仅用户明确要求本机调试时可用，并告知 `verify` 会 WARN）。交付时必须提醒首次登录后修改密码。
5. **端口冲突交给 `init` 自动换端口**：不要手动改 compose、不要复用/强杀未知占用进程；`init` 会把映射写入 `.taybct/ports.json`，后续 `run` 自动沿用。`9102` 被未知进程占用时让用户释放。
6. **不修改用户前端配置**：只探测并启动前端；代理地址与 9102 不匹配时提示用户确认。
7. **如实报告**：任何一步失败都要说明失败阶段、原因与修复建议；不要把未验证的步骤说成成功；`verify` 必须真实执行。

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
3. **前端项目**：
   - `已有本地前端文件夹`：请用户给出绝对路径。已知模板仓库 `https://gitee.com/taybct/gx-web-monorepo-template.git` **目前私有、不可直接拉取**，后续以其他形式提供，因此当前只支持本地文件夹。
   - `暂不启用前端（仅后端）`。
4. **可选中间件（多选）**：`mq`（RabbitMQ，自动装延迟消息插件）、`es`（Elasticsearch）、`logstash`（ELK，含 es）、`rustfs`（RustFS 对象存储）、不需要。
5. **例外**：若当前目录或用户指定目录已经是包含 `taybct.py` 与 `spec/framework-spec.json` 的项目，跳过阶段 2 直接进入 `init`。

## 阶段总览

| 阶段 | 做什么 | 关键命令 / 判定 | 详见 |
|---|---|---|---|
| 1 | 环境检查与按需安装 | `check_env.py` → 缺失时 `install_env.py`；全部必需项 `ok` | `references/environment.md` |
| 2 | 创建/获取项目 | `create_project.py`；`ready=true`（存在 `taybct.py` 与 `spec/`） | `references/workflow.md` |
| 3 | 初始化中间件与数据 | `python taybct.py init [--with ...]`；退出码 0 | `references/workflow.md` |
| 4 | 构建并启动后端 | `python taybct.py run`；模块端口就绪 | `references/workflow.md` |
| 5 | 前端（可选） | `frontend_info.py` → 安装依赖 → 后台启动 → 浏览器验证 | `references/workflow.md` |
| 6 | 门禁校验 | `python taybct.py verify`；期望 `verify: 6/6 通过` | `references/workflow.md` |
| 7 | 交付总结 | 路径、端口、账号密码提示、verify 结果、停止命令 | 本文件 |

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
   python <skill>/scripts/install_env.py --component java,docker --yes
   ```
   - Docker Desktop（Windows/macOS）需要管理员权限/WSL2，可能要求重启或重新登录；安装后要**手动启动 Docker Desktop** 并等 `docker info` 成功。Linux 需要 sudo；若脚本提示无法自动安装（需要密码/无包管理器），把 `references/environment.md` 的对应手动步骤给用户。
   - JDK 安装后若当前终端 `PATH` 未刷新：按 `check_env.py` 输出的 JDK 21 路径设置 `JAVA_HOME`（如 `C:\Program Files\Eclipse Adoptium\jdk-21*`），或让用户重开终端/AI 会话后再检查。`JAVA_HOME` 指向 JDK 21 时即使 PATH 上默认 java 版本不同也可用（`taybct.py` 优先 `JAVA_HOME`）。
   - 不要跳过环境检查直接 `init`；Docker 未运行、JDK 非 21 时后续必然失败。

## 阶段 2：创建项目

```bash
# 列出可选框架版本（先让用户选择；默认最新）
python <skill>/scripts/list_versions.py --project cloud --json

# Gitee 克隆（保留更新源；默认最新版本分支）
python <skill>/scripts/create_project.py --project cloud --mode git --dir <目标目录> --json

# Gitee 克隆指定框架版本（检出该版本 tag，如 3.5.5）
python <skill>/scripts/create_project.py --project cloud --mode git --dir <目标目录> \
  --framework-version 3.5.5 --json

# Maven archetype 生成（更干净；默认最新 archetype 版本）
python <skill>/scripts/create_project.py --project single --mode archetype --dir <目标目录> \
  --group-id com.example --artifact-id <目录名> --version 1.0.0 --package com.example --json

# Maven archetype 指定框架版本（使用该版本的 archetype）
python <skill>/scripts/create_project.py --project single --mode archetype --dir <目标目录> \
  --framework-version 3.5.5 --group-id com.example --artifact-id <目录名> --version 1.0.0 --package com.example --json
```

- 看 JSON 的 `ready` 与 `warnings`：
  - `ready=true`：继续阶段 3；`update_note` 记录到交付总结（git 模式有更新源，archetype 模式无）。
  - `ready=false`：缺少 `taybct.py` 或 `spec/framework-spec.json`，说明当前拉取/生成的版本尚未包含本地开发 CLI。如实告诉用户 `missing` 与 `warnings`，建议换用包含 CLI 的版本/来源；**不要伪造或跳过 `taybct.py`**。
- 脚本拒绝覆盖非空目录；archetype 模式要求 `--dir` 目录名与 `artifactId` 一致（Maven 以 artifactId 建目录）。archetype 生成目录默认没有 `.git`，仅提示可按需 `git init`，不要自动提交。
- 源码来源对比与升级方式详见 `references/workflow.md`。

## 阶段 3：init

```bash
cd <目标目录>
python taybct.py init [--with mq,es,logstash,rustfs]
```

- 运行前可向用户简述 `init` 顺序（完整版见 `references/workflow.md`）：检查 Docker → 证书/密钥检查与自动轮换（首次约 1 分钟）→ 端口占用自动重映射 → 拉取/复用镜像并启动中间件 → 等待就绪 → 安装 RabbitMQ 延迟插件（如启用 mq）→ 应用 ES 索引模板（如启用 es）→ cloud 导入 Nacos 配置 → 初始化数据库 → 打印中间件入口与下一步。
- 不要加 `--keep-keys`，除非用户明确要求且接受 `verify` 警告。`--skip-nacos` / `--skip-db` 仅在用户明确要求时使用。
- 镜像拉取慢或失败：加 `--registry docker.m.daocloud.io`（或用户指定镜像源）；离线场景按 `references/troubleshooting.md` 使用 `images save/load` + `--no-pull`。
- 失败时读错误信息定位（常见：Docker 未启动、镜像拉取超时、密钥轮换构建失败），修复后重跑；`init` 可重复执行（已轮换密钥不会再次重置密码）。

## 阶段 4：run

```bash
python taybct.py run
```

- cloud 默认启动 `gateway,auth,module-system,admin-websocket` 四个模块（`--modules` 可指定子集）；single 启动 `run` 模块；日志在 `logs/run/`，运行状态在 `.taybct/run.json`。
- 成功判定：命令返回 0 且输出“全部模块已启动”；再确认入口 URL 可访问（cloud/single 默认 `http://localhost:9102/pureadmin/index.html`，备选 `/login`；以注册表 `run.entryUrl` 为准）。
- 若 `run` 报端口 9102 被占用：若是上次 `run` 启动的进程，命令会自动先停止；否则请用户释放端口，不要强杀未知进程。
- 交付前保持后端运行；用户要求停止时用 `python taybct.py run --stop`。

## 阶段 5：前端（仅用户选择了前端文件夹）

1. 探测：
   ```bash
   python <skill>/scripts/frontend_info.py --dir <前端文件夹> --json
   ```
   若返回 `candidates`（monorepo 子项目），让用户选择具体子目录后重新探测；若 `ok=false`，先按提示补齐 Node/包管理器（版本切换见 `references/workflow.md`）。
2. 需要安装依赖（`needs_install=true`）时，先征得用户同意，再在 frontend 目录执行 JSON 给出的 `install_command`（如 `pnpm install`）。
3. 后台启动 `dev_command`（如 `pnpm dev`；用工具的后台运行能力，工作目录为前端文件夹），等待 `port` 监听；若日志显示实际端口不同，以日志为准。
4. 用内置浏览器/系统浏览器打开 `http://127.0.0.1:<port>/` 交用户验证；后端网关地址应为 `http://127.0.0.1:9102`。代理不匹配时只提示，不修改用户前端配置。
5. 前后端都保持运行，用户确认页面正常后再继续 `verify` 与总结。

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
- 后端入口（默认 `http://localhost:9102/pureadmin/index.html`）、前端地址（如有）。
- `verify` 实际结果（如 `6/6 通过`）。
- 停止方式：`python taybct.py run --stop`；停止前端后台进程；如用户要求停止中间件：`docker compose -p taybct-<cloud|single> down`（不要擅自停止）。
- 后续升级：git 模式默认分支在项目根 `git fetch origin && git pull`；若创建时选了历史版本（detached HEAD tag），升级用 `git fetch origin --tags && git checkout <新版本 tag>`（或先 `git checkout -b <分支>` 再合并），然后重跑 `python taybct.py init`（幂等）、`run`、`verify`；archetype 模式用新版 archetype 生成新项目并按 `spec/changelog.json` 迁移。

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
| `scripts/check_env.py` | 只读环境探测（`--project --mode --frontend --json`） |
| `scripts/install_env.py` | 按系统安装缺失组件（默认打印计划，`--yes` 才执行） |
| `scripts/create_project.py` | 按注册表 git 克隆或 archetype 生成项目（`--framework-version` 指定框架版本） |
| `scripts/list_versions.py` | 只读列出可选框架版本（git tag / archetype 版本） |
| `scripts/frontend_info.py` | 只读探测前端文件夹（包管理器、命令、端口、代理、Node 版本） |

## 约束

- 不把用户密码、token、代理凭据写入项目文件或输出；安装命令只来自脚本生成或 `references/environment.md`。
- 任何系统级安装、依赖安装、删除/覆盖操作前先确认；用户拒绝时给出替代方案或停止，不强行继续。
- 汇报必须包含实际验证结果与遗留问题，不把计划或未执行的步骤描述为已完成。
