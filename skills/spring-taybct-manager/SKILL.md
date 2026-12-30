---
name: spring-taybct-manager
description: spring-taybct 项目经理/技术负责人角色的业务开发统一入口与路由技能，以项目管理者视角统筹并分派任务，整合 spring-taybct-init（环境安装与项目初始化 init-run-verify）、spring-taybct-code-maker（按文字/Word/PDF/Excel/原型图生成前后端业务代码、建表与测试数据、菜单与接口权限、需求变更同步改表并重启预览）、spring-taybct-MybatisX-maker（按已有数据库表生成纯后端 12 个 CRUD 文件、阿里规范排版与 12 条规则检查）、spring-taybct-upgrader（已有项目升级框架版本与前端底座）、spring-taybct-packaging-tool（打包 jar 与前端 dist、部署交付与部署方案文档）、spring-taybct-uninstaller（按 init 台账删除 init 安装的项目并清理 AI 安装的环境与配置，严格保留用户原有环境与配置）6 个业务开发与生命周期技能。当用户说开发/做 spring-taybct 或 taybct 项目但不确定用哪个子技能、希望统一入口统筹开发全流程、跨阶段连续开发（初始化后接着写业务、升级后继续做功能、做完功能后打包交付）、或要删除/卸载/清理 init 安装的 taybct 项目并还原环境，以及说“用 spring-taybct-manager”“/spring-taybct-manager”或以“项目经理/技术负责人统筹开发”的口吻提出需求时使用。本技能只做意图识别、子技能分发、缺失检查与安装引导及阶段衔接，不重复实现子技能逻辑。不整合框架发版（spring-taybct-release）、普通 Spring Boot 脚手架（spring-boot-maven-archetype）、独立 JavaDoc 检查（java-doc-checker）与许可证合规（license-compliance）。
agent_created: true
---

# Spring-Taybct 项目经理 / 技术负责人统一入口（spring-taybct-manager）

## 定位

把本技能当作项目的 **项目经理 / 技术负责人**：本身不直接写业务代码，而是负责识别需求阶段、分派给 6 个专业“工程师”子技能、协调跨阶段衔接。整体上是 **路由与编排层**：识别用户处于 taybct 开发的哪个阶段（含项目生命周期末端的卸载清理），分发到对应的子技能执行，并在多阶段任务之间传递上下文。具体流程、脚本参数、红线与验证标准一律以子技能自己的 `SKILL.md` 为唯一事实来源，不在本技能内复制或改写。

## 整合的 6 个业务开发与生命周期技能

| 子技能名（调用 `Skill` 工具时精确使用） | 一句话定位 | 典型阶段 |
|---|---|---|
| `spring-taybct-init` | 从零搭环境并初始化 taybct 项目，跑通 init → run → verify（含 Docker 镜像、前端模板/本地前端、nvm/Node、AI 操作留痕台账） | 项目从零开始 |
| `spring-taybct-code-maker` | 多格式需求 → 模块复用/拆分 → 建表 SQL + 建库 + 测试数据 → 前后端 CRUD 与业务代码 → 菜单与接口权限 → 重启与浏览器预览；支持需求变更增量改表改数据 | 在已有/刚初始化的项目上开发业务功能 |
| `spring-taybct-MybatisX-maker` | 从数据库已有表生成 12 个后端 CRUD 文件（domain/controller/service/mapper/DTO/POI 导入导出）+ 阿里排版 + 12 条规则检查 + AI 复核 | 只要纯后端单表 CRUD，不要前端和权限闭环 |
| `spring-taybct-upgrader` | 已有 cloud / single 项目升级框架版本（git tag 合并 / 双版本 archetype 三方合并 / 干净项目迁移），可选同步升级前端底座 | 存量项目框架版本升级 |
| `spring-taybct-packaging-tool` | 后端打可执行 jar、前端打包 dist+zip、按手动/Docker/包仓库交付并生成完整部署方案文档 | 项目开发完成后打包交付 |
| `spring-taybct-uninstaller` | 按 init 的 AI 操作台账删除 init 安装的项目，并清理台账记录由 AI 安装的环境、中间件容器/网络/可选卷镜像与 daemon.json 配置，严格保留用户原有环境与配置（先只读计划，确认后执行） | 项目不再使用、需要卸载项目并清理/还原 AI 安装的环境与配置 |

## 明确不纳入本技能的请求（边界外直接说明，不硬路由）

遇到以下诉求时，先告知用户该项不在 `spring-taybct-manager` 整合范围内；若用户明确要办且本机已单独安装对应技能，经用户确认后可直接调用对应独立技能，但**不要**把它们当成 `spring-taybct-manager` 的常规子流程：

- **框架本体发版**（tools/cloud/single 发 Maven Central、打 tag 写 Release、发博客、本地发版测试）→ 属于 `spring-taybct-release`，不在本技能内。注意区分：业务项目打 jar/dist 部署属于 `spring-taybct-packaging-tool`（在范围内）。
- **普通 Spring Boot 非 taybct 工程脚手架**（只要普通 Spring Boot archetype，不要 taybct）→ 属于 `spring-boot-maven-archetype`，不在本技能内。要在 Spring Boot 工程里搭 **taybct** 则走 `spring-taybct-init`（archetype 来源）。
- **独立 JavaDoc 报错/注释修复** → 属于 `java-doc-checker`，不在本技能内（子技能内部自身的编译验证不受此限）。
- **独立许可证 / LICENSE / NOTICE / 版权头合规** → 属于 `license-compliance`，不在本技能内。

## 红线（优先级高于流程效率）

1. **不替代子技能执行**：一旦分发到某个子技能，立即加载并严格遵循该子技能 `SKILL.md` 的阶段流程与红线（包括它的阶段 0 提问、确认项、备份、编译与验证闭环），不要跳过或用本技能的概述代替其细节。
2. **遵守 Git 分支规约**：写入项目仓库前确保在新建本地功能分支上操作，绝不直接在 `main`/`master`/`dev`/`cloud`/`single` 等基线分支上改；提交或推送前同步对应远端基线最新代码并确认无冲突。Git 分支操作交由正在执行的子技能按其规约完成，聚合层不擅自 commit、push 多个远端或强推。
3. **安装/覆盖子技能必须先征得同意**：向技能目录写入或覆盖任何子技能前，先用提问工具说明「安装/更新哪几个技能、来源仓库与分支、目标目录、是否会覆盖已有版本」，得到用户明确同意后再执行 `--install`。覆盖已有版本（`--force`）必须单独确认，脚本会自动备份旧目录。
4. **业务路线歧义先问清，不替用户盲选**：命中「歧义澄清表」时，用提问工具（如 AskUserQuestion）给用户 2–3 个清晰选项再路由。无歧义时直接路由，不要反复盘问子技能阶段 0 本来就会问的信息（如打包选项、框架版本列表、模块落点细节）。
5. **串行交接，不并行改同一项目**：跨阶段连续任务按顺序逐个执行子技能；前一个子技能未跑完交付（或用户明确要求中途停下）前，不要同时启动另一个会修改同一工作区的子技能。

## 标准工作流程

### 步骤 1：识别意图与已有上下文

从用户消息与对话上下文中提取已知信息（缺什么先记着，不要为已知信息重复提问）：

- 项目根路径、后端仓库路径、前端目录路径（未给出时记下，交给子技能确认或探测）。
- 项目形态：`cloud`（微服务）还是 `single`（单体）；是否已初始化；若是删除/卸载诉求，记录用户是否提供了 init 的 `record_id` 或项目目录路径，以及是否明确要求连系统环境（Java/Docker 等）一并卸载。
- 输入材料：一句话需求 / Word / PDF / Excel / 原型图截图 / 已有数据库表名 / 目标框架版本 / 交付方式。
- 用户原始触发词：是否点名了某个子技能（用户点名子技能时优先尊重，仅在明显不匹配时简要提示确认）。

### 步骤 2：确认目标子技能可用

1. 先看当前会话可用技能列表（`Skill` 工具目录）中是否已有目标子技能；有则直接进入步骤 4 用 `Skill` 工具调用。
2. 若会话技能列表中没有（例如刚复制到本地尚未刷新会话），或需要确认本机磁盘安装状态，执行只读检查（`<SKILL_DIR>` 为本技能 `SKILL.md` 所在目录）：

   ```bash
   python "<SKILL_DIR>/scripts/skill_hub.py" --check --json
   ```

   该脚本只读检查项目级 `<项目>/.workbuddy/skills/<名称>/SKILL.md` 与用户级 `~/.workbuddy/skills/<名称>/SKILL.md`，输出每个技能的安装位置与缺失清单，不修改任何文件，有缺失时退出码也为 `0`。
3. **子技能已安装在磁盘但当前会话 `Skill` 工具找不到**（常见于本次会话中途刚装完）时，使用降级方式：用 `Read` 读取检查输出中给出的 `<子技能目录>/SKILL.md`，严格按其中指令执行；文件内的相对路径（如 `scripts/...`、`references/...`）均相对于该子技能目录解析。执行前告知用户当前采用「读取本地 SKILL.md」方式执行该子技能。

### 步骤 3：按路由矩阵分发（含歧义澄清）

**路由矩阵（按优先级从上到下匹配）：**

| 优先级 | 用户场景 / 典型说法 | 分发子技能 | 判断要点 |
|---|---|---|---|
| 1 | 「删除/卸载 taybct 项目」「把 spring-taybct-init 装的项目和环境一起删掉」「删除项目并还原环境/清理 AI 装的 Docker 容器与镜像源配置」「spring-taybct-uninstaller」 | `spring-taybct-uninstaller` | 目标是**删除项目并清理 AI 新增的环境与配置**（不是停止服务、不是升级）；依赖 init 台账区分 AI 新增与用户原有；无台账时不自动卸系统环境 |
| 2 | 已有项目要「升级 taybct 框架版本 / 合并新版框架 / archetype 项目升级 / 同步升级前端底座 gx-web 或 vue-pure-admin」 | `spring-taybct-upgrader` | 前提是项目**已存在**且目标是换框架版本；不是发版，也不是新建项目 |
| 3 | 「初始化 taybct 项目 / 从零搭 taybct 环境 / 本地启动 cloud 或 single / 用 archetype 或指定版本（如 3.5.5）初始化 / 拉取前端模板跑起来」 | `spring-taybct-init` | 从零创建或首次跑通项目；init 内部已支持 archetype 生成 taybct 工程 |
| 4 | 「打包项目 / 打 jar / 打包前端 / dist / config.json 打包 / 手动部署 / 发 Docker / 推包仓库 / 生成部署文档」 | `spring-taybct-packaging-tool` | 针对应用/业务项目的构建产物与部署交付，非框架发版 |
| 5 | 「按需求文档/Word/PDF/Excel/原型图生成前后端功能」「做 XX 管理功能并跑起来」「生成表和测试数据、菜单权限」「需求变了改表/加字段并同步代码」「已有表生成增删改查页面并演示」「大需求拆模块」 | `spring-taybct-code-maker` | 只要涉及前端页面、建表+种子数据、菜单/接口权限、浏览器演示、需求变更同步，哪怕数据来源是已有表，都选它（其方式 B 支持直接读已有表） |
| 6 | 「用 MyBatisX 生成代码 / 按模板生成纯后端 CRUD / 生成 t_xxx 的 domain、controller、service、mapper、DTO / MyBatisX 生成后按阿里规范排版并检查 / 指定表重建后端代码」 | `spring-taybct-MybatisX-maker` | 明确只要**后端 12 个文件**与 12 条规则排版检查，不要求前端、菜单权限、重启预览 |

**命中以下歧义组合时，先用提问工具确认再路由：**

| 用户说法特征 | 歧义点 | 建议提问选项 |
|---|---|---|
| 只有一句「帮我生成 XX 的 CRUD / 生成代码」，没提前端也没提纯后端 | code-maker（全栈闭环）还是 MybatisX-maker（纯后端 12 文件） | A. 前后端完整功能并建表配权限跑起来（code-maker） B. 仅按数据库已有表生成后端 12 个文件并做规范检查（MybatisX-maker） |
| 「帮我新建个 Spring Boot / taybct 项目」，未说明是否用 taybct 框架 | init（taybct 框架项目）还是范围外普通 Spring Boot 脚手架 | A. 初始化 spring-taybct 框架项目（cloud/single，init） B. 普通 Spring Boot 工程（非 taybct，说明超出本技能范围，可单独使用 spring-boot-maven-archetype） |
| 「发布 / 发版 / 升级版本」表述含糊 | upgrader（升级业务项目用的框架版本）/ packaging-tool（业务项目打包交付）/ release（框架作者发版，范围外） | 按用户是要「升级我项目依赖的 taybct 版本」「把我的项目打包部署」还是「发布 taybct 框架新版本」三选一确认 |
| 「清理 / 重置 / 还原 taybct 环境或项目」 | uninstaller（彻底删除项目并清理 AI 环境/配置）还是仅停止或重新初始化（不删项目） | A. 彻底删除该项目并清理 AI 安装/写入的环境与配置（uninstaller） B. 只停止后端/前端服务、保留项目（init 的 run --stop） C. 保留项目重新执行幂等 init（init） |

### 步骤 4：调用子技能并交接上下文

- **调用方式（已收录进会话技能列表）**：使用 `Skill` 工具，`skill` 参数填上表精确的子技能名（注意大小写：`spring-taybct-MybatisX-maker` 的 `M`、`X` 为大写），`args` 中带上已收集到的上下文（项目路径、cloud/single、需求材料路径或原文、目标版本、用户特殊约束），减少子技能重复追问。
- **降级方式（已安装在磁盘但会话未收录）**：按步骤 2 第 3 点读取其 `SKILL.md` 执行。
- **多阶段串联时，在两个子技能之间显式交接以下上下文**：
  - 后端项目绝对路径、前端目录绝对路径、项目类型（cloud/single）。
  - 当前所在本地 Git 功能分支名（如子技能新建了分支，直接沿用，不另起冲突分支，除非子技能规约要求）。
  - 本次涉及的业务模块名/路径、端口、外部路由前缀（cloud）或 `taybct.serve` context-path（single）。
  - 上一阶段产物位置（建表/迁移 SQL 路径、后端 jar 或前端 dist 产物路径）与服务运行状态（哪些服务已启动、预览 URL）。
  - 下一阶段目标与用户尚未满足的约束。

### 步骤 5：子技能缺失时的安装引导（先确认，后执行）

1. 汇总缺失的子技能名称与用途，使用提问工具请用户确认是否安装、安装到哪个范围：
   - 用户级（默认）：`~/.workbuddy/skills/<名称>/`（所有项目可用）。
   - 项目级：`<目标项目>/.workbuddy/skills/<名称>/`（通过 `--target-dir` 传入该 `skills` 目录）。
2. 用户同意后执行安装脚本（默认只从 Gitee `https://gitee.com/taybct/taybct-skills.git` 的 `main` 分支稀疏拉取所需技能目录，只安装缺失项，不动已安装项）：

   ```bash
   # 安装指定子技能（可一次多个）
   python "<SKILL_DIR>/scripts/skill_hub.py" --install spring-taybct-init spring-taybct-code-maker

   # 安装 6 个整合内技能中所有缺失项
   python "<SKILL_DIR>/scripts/skill_hub.py" --install missing

   # 安装到指定项目级 skills 目录
   python "<SKILL_DIR>/scripts/skill_hub.py" --install spring-taybct-init --target-dir "<项目>/.workbuddy/skills"
   ```

3. 若用户要求**更新/覆盖已安装子技能**（如本地版本较旧）：先单独确认，再加 `--force` 执行；脚本会先把旧目录备份到 `~/.workbuddy/skill-backups/spring-taybct-manager/<时间戳>/`（位于技能扫描目录之外，不会被当成重复技能加载），再写入新版本，并在输出中给出备份路径。
4. 安装完成后提示用户：新开对话可自动识别新技能；若需在当前会话立即继续，使用步骤 2 第 3 点的「读取本地 `SKILL.md`」方式继续执行，不必中断任务。

## 常见跨阶段组合（详细剧本见参考文档）

- **从零到业务演示**：`spring-taybct-init` → 用户确认项目跑通后 → `spring-taybct-code-maker`。
- **存量项目先升框架再做新功能**：`spring-taybct-upgrader` → 升级验证通过后 → `spring-taybct-code-maker`（或纯后端表 CRUD 用 `spring-taybct-MybatisX-maker`）。
- **业务做完准备交付**：代码与验证完成后 → `spring-taybct-packaging-tool`。
- **项目下线与环境清理还原**：任意阶段后项目不再需要 → `spring-taybct-uninstaller`（交接项目路径或 `record_id`，并说明用户是否要连系统环境一并卸载；由它只清台账记录的 AI 新增产物，严格保留用户原有环境）。注意在卸载前先询问用户是否还有未备份的业务代码需要保留（可先走 packaging 或 git 提交推送）。
- 更完整的阶段衔接检查清单、实战剧本与安装排查见 `references/routing-playbook.md`。

## 资源索引

- `scripts/skill_hub.py`：6 个整合内子技能的只读安装检查与按需稀疏拉取安装工具（支持 `--check`、`--list`、`--install`、`--target-dir`、`--force` 备份覆盖、`--json`）。直接运行 `python scripts/skill_hub.py --help` 查看全部参数。
- `references/routing-playbook.md`：意图细分话术库、跨阶段交接上下文模板、典型组合剧本与常见异常处理。
