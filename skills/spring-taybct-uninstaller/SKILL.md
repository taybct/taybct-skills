---
name: spring-taybct-uninstaller
description: 删除/卸载通过 spring-taybct-init 安装的 spring-taybct 项目，并依据 init 记录的 AI 操作台账（~/.taybct/ai-records/ 下的记录文件与项目内 .taybct/ai-record.json 指针）一并清理 AI 安装的环境组件（Java/Docker/Maven/nvm/Node 等）、init 启动的 Docker 中间件容器/网络及可选的卷与镜像、Docker 国内镜像源 daemon.json 配置、init 新建或修改的配置文件、AI 克隆的前端目录。严格只清理台账有记录且由 AI 新增的内容，绝不触碰用户原有环境、基线已存在的工具、原有容器、原有 daemon.json、原有项目目录与本地前端目录；默认只读生成「待清理 + 严格保护 + 人工跟进」三栏计划，经用户确认清理范围后才加 --yes 执行。当用户说“删除 taybct 项目”“卸载通过 spring-taybct-init 安装的项目”“把 init 装的环境一起清掉”“删除项目并还原环境”“清理 init 创建的 Docker 容器和配置”“spring-taybct-uninstaller”时使用。不适用于只想停止或重启后端/前端服务而不删项目（用 spring-taybct-init 的 taybct.py run --stop）、框架版本升级（spring-taybct-upgrader）或框架发版（spring-taybct-release）。
agent_created: true
---

# Spring-Taybct 卸载与还原（spring-taybct-uninstaller）

按 `spring-taybct-init` 留下的 **AI 操作台账** 反向清理：把 init 创建的项目、拉取的前端、启动的中间件、写入的镜像源配置、生成/修改的配置文件以及安装的环境组件干净地移除，同时把「用户原本就有的环境」完整保留下来。

## 核心依据与铁律

- **唯一清理依据是台账**：全局台账在 `~/.taybct/ai-records/<record_id>.json`（环境变量 `TAYBCT_AI_RECORD_DIR` 可改目录），项目内指针在 `<项目>/.taybct/ai-record.json`。项目目录被删了，全局台账仍在，照样能清理残留环境。
- **只清「有记录 + AI 新增 + 非基线原有」三者同时满足的条目**：脚本会做三重校验——① 事件 `by_ai=true` 且 `pre_existing=false`；② 不在 `baseline` / `init_baseline` 快照（工具可用性、已有容器/卷/网络/镜像、目录是否已存在）中；③ 通过路径安全护栏。
- 下文中 `<skill>` 指本技能目录（如 `~/.workbuddy/skills/spring-taybct-uninstaller` 或 `skills/spring-taybct-uninstaller`），`python` 指 Python 3.9+（Windows 无 `python` 命令时可用 `py -3`）。

## 红线（优先级高于一切效率考虑）

1. **先只读计划，后执行**：任何情况下第一次都必须不带 `--yes` 运行 `scripts/uninstall.py` 输出计划，把「将清理什么、将保留什么、需人工跟进什么」讲给用户；**严禁未展示计划、未获用户明确确认就直接加 `--yes`**。
2. **清理范围必须由用户选定**：用 `AskUserQuestion` 让用户确认清理档位（是否还原 Docker 配置、是否卸载系统环境、是否删除数据卷与镜像、具体卸载哪些组件），不要用默认值替用户拍板卸载系统软件或删数据库卷。
3. **只清记录过的，绝不碰用户原有的**：
   - 绝不删除 `baseline.tools` 中 `available=true` 的工具（哪怕台账误记了 `env/install`，脚本也会拦截，AI 也不得绕过）。
   - 绝不停止/删除 init 前已在运行的容器或 `pre_existing` 容器；**绝不执行 `docker compose down`**（会连带删掉同 compose 项目下用户原有的容器）；绝不按 `taybct-*` 模糊匹配批量删容器/卷/镜像。
   - 绝不删除用户在 init 前已有的项目目录整体或本地前端目录：脚本对这类目录只回滚台账中记录的 init 配置，不整体删目录。AI 不得绕过脚本手工 `rm -rf` 删除它们。
   - 绝不修改/删除无备份无 git 回滚依据的 `manual` 类原有配置（列入人工核对）。
4. **无台账不乱清环境**：找不到台账（`--record` 解析失败）时，禁止猜测或凭印象卸载 Java/Docker/Node 等环境、禁止删 Docker 资源。如实告知用户「没有留痕无法区分原有与 AI 新增」，只给出人工核对清单。
5. **数据与未提交代码先提醒**：
   - 删除 `volumes`（PostgreSQL/Nacos 等数据卷）会永久清空数据库，默认不勾，必须单独告知不可恢复并取得明确同意。
   - 若计划 `warnings` 提示项目 git 工作区有未提交/未跟踪文件（可能含后续业务代码），先提醒用户提交推送，或征得同意加 `--backup-project` 先备份源码 zip 再删目录。
6. **如实汇报执行结果**：逐项区分 `ok` / `skipped` / `manual_required` / `failed`；需要管理员、sudo 密码、UAC 或重启 Docker 的步骤没做完就明确说「未完成 + 给出可直接复制的手动命令」，绝不把未执行的说成已完成。

## 标准流程

### 阶段 0：定位要删除的目标与台账

- 用户已给出 `record_id`、台账文件路径或项目目录：直接使用。
  - 项目还在：`--project-dir "<项目绝对路径>"` 或 `--record "<record_id>"`。
  - 项目目录已手动删除：`--record "<record_id>"`（或先 `--list` 找到对应 record_id），台账在就能继续清容器、配置和环境。
- 用户没说删哪个（或只说「删掉我之前装的项目」）：先只读列出全部台账：
  ```bash
  python "<skill>/scripts/uninstall.py" --list --json
  ```
  只有 1 条时向用户复述项目路径与创建时间确认；有多条时用 `AskUserQuestion` 让用户选择要卸载哪一条（展示 `record_id`、`project_dir`、`project_dir_exists`、`created_at`）。

### 阶段 1：生成只读清理计划（默认行为，不修改任何东西）

```bash
python "<skill>/scripts/uninstall.py" --record "<record_id>" --json
# 或用项目目录：
python "<skill>/scripts/uninstall.py" --project-dir "<项目目录>" --json
```

计划 JSON 关键字段：
- `actions`：全部候选动作。`selected=true` 是按当前参数默认勾选的项；`selected=false` 表示该项可用但当前未勾选（如 `volumes`、`images`、`env`）。每条含 `category`、`action`、`target`、`risk`、`safe`、`note`、`commands_preview`。
- `protected`：**严格保护、绝不触碰**的用户原有内容清单（原有工具、原有容器、原有项目/前端目录、原有配置及保护原因）。务必把这个清单用人话讲给用户听，让用户放心。
- `manual_followups`：脚本故意不自动执行的项（如 `corepack disable`、需要密码的 sudo、备份缺失的 `manual` 配置），附手动命令。
- `warnings`：git 未提交代码、Docker 守护进程未运行、交叉项目共用组件提醒等。

向用户输出简洁的三段式摘要（不要直接贴几百行原始 JSON）：
1. **本次默认将执行**（分类列出具体路径、容器名、镜像源还原方式、配置回滚方式）。
2. **严格保留不动**（列出用户原有 JDK/Docker/容器/目录/前端文件夹等，尤其点明 `protected` 中的内容）。
3. **可选项与风险提示**（未勾选的 `volumes`/`images`/`env` 中有哪些内容、删卷会清数据、是否有未提交代码、Docker 配置还原后需重启 Docker）。

### 阶段 2：用 AskUserQuestion 确认清理档位与可选项

建议提两个问题（用户已在原始指令里明确写清的选项直接采用，不重复问）：

**问题 1：确认清理范围（单选）**
| 选项 | 对应脚本参数 | 效果说明 |
|---|---|---|
| A. 标准清理（推荐，默认保留系统环境） | `--include default` | 停后端 + 删 AI 中间件容器/网络 + 还原 `daemon.json` + 删 AI 项目/克隆前端目录 + 保留项目目录时的 init 配置回滚。**不动系统安装的软件，不删数据卷与镜像** |
| B. 标准清理 + 卸载 AI 安装的系统环境 | `--include default,env --components <用户勾选的组件或 all>` | 在 A 基础上，把台账记录且基线中没有的 AI 安装环境组件一起卸载（nvm 的 Node 版本先卸，nvm 本体后卸） |
| C. 彻底清理（含数据卷与镜像，数据库清空） | `--include all --components <...>` | 在 B 基础上连 `volumes`（数据卷）和 `images`（AI 拉取的镜像）也删掉，**数据库数据不可恢复** |
| D. 只删项目本身，其他都保留 | `--include project,frontend,runtime --exclude daemon-json` | 只删 AI 项目/前端目录（保留目录时回滚 init 配置）并停后端，**不动 Docker 容器、`daemon.json` 和任何系统环境** |

**问题 2：细节确认（多选或单选，按问题 1 的选择裁剪）**
- 若用户倾向卸载系统环境但想要 A：单独确认「要不要顺带卸载台账记录的 xx、xx 环境组件？」，组件选项**只列计划里 `eligible` 的 AI 环境组件**，绝不把 `protected` 中的用户原有组件放进卸载选项。
  - 组件参数写法：`--components java,docker,maven,nvm`（精确指定）；`--components nvm-node` 代表所有 AI 通过 nvm 装的 Node 版本（`node@...` 也会随 `all` 一起处理）；`--components all` 代表全部符合资格的台账环境项。
  - 卸载 `docker` 本体会自动跳过还原 `daemon.json`（脚本已处理）；卸载 `python`、`git` 属于高风险项，提醒用户确认本机其他软件不再依赖。
- 是否删除 Docker 数据卷 `volumes`（保留数据卷时，下次重新 init 还能复用旧数据库数据；删除则彻底清空）。
- 若项目有 git 未提交改动：提醒先提交推送，或征得同意后加 `--backup-project`。
- Docker `daemon.json` 有还原时：询问是让脚本尝试 `--restart-docker` 还是稍后自己重启 Docker Desktop。

### 阶段 3：执行清理（必须在用户明确同意后加 `--yes`）

根据用户确认的选项拼好命令并执行（把选中的 `--include` / `--exclude` / `--components` / `--keep-project` / `--backup-project` / `--restart-docker` 明确传上）：

```bash
# 例：用户选 B，并勾选了 java,docker,nvm，保留数据卷与镜像，备份一下项目源码，自动尝试重启 Docker
python "<skill>/scripts/uninstall.py" --record "<record_id>" \
  --include default,env --components java,docker,nvm \
  --backup-project --restart-docker --yes --json
```

- 若用户只要「保留项目目录、只还原 init 改过的配置」：加 `--keep-project`（脚本会自动把 `configs` 纳入执行，即删除 init 新建配置文件、用备份还原 init 改过的原配置、`git checkout --` 还原 git 跟踪配置）。
- 部分失败后可直接重跑同一命令：已删除的目录/容器/文件会自动记为 `skipped`（幂等）。
- 权限报错处理：
  - Windows 卸载软件返回权限失败/需要管理员：请用户**右键以管理员身份运行 PowerShell** 执行报告里给出的单条卸载命令（如 `winget uninstall --id ... -e`），或由用户手动在「设置-应用」卸载。
  - macOS/Linux 需要 sudo 密码的项会标为 `manual_required` 并附完整 `sudo ...` 命令，请用户在终端执行，不要让脚本卡在密码输入上。

### 阶段 4：复核与交付总结

执行后做只读复核（只核对本次清理涉及的目标，别顺手改东西）：
- 路径类：被删的项目目录 / AI 前端目录是否确实已不存在；若保留了项目目录，抽查还原后的配置文件是否存在（如 `daemon.json`、`_ini/keys`）。
- Docker 类（若 Docker 守护进程在运行）：执行 `docker ps -a --format "{{.Names}}"` 核对 **AI 启动的容器已消失，且 `protected` 中列出的用户原有容器仍在运行/仍在列表里**；核对 `daemon.json` 的 `registry-mirrors` 是否回到 AI 写入前的值。
- 系统环境类：对已卸载成功的组件可用 `where`/`which` 或版本命令抽查（注意当前会话 PATH 缓存，提示用户重开终端验证）。

最终向用户汇报：
1. **已清理/已还原清单**（含 `ok` 与 `skipped` 项）。
2. **已完整保留的用户原有环境清单**（原有工具及版本、原有容器、原有配置——证明没误删）。
3. **未完成 / 需用户手动完成的收尾事项**（附可复制的命令）：如重启 Docker 使镜像源生效、管理员终端执行的卸载命令、`corepack disable`、停止前端 dev server 终端、PATH/JAVA_HOME 缓存需重开终端等。
4. **台账与产物位置**：
   - 原台账默认保留（追加了 `cleanups` 记录与 `cleanup` 事件供审计）；若加了 `--archive-record` 且无失败项，说明已移动到 `~/.taybct/ai-records/archive/`。
   - 详细执行报告：`~/.taybct/ai-records/cleanup-reports/<record_id>-<时间戳>.json`；若做了 `--backup-project`，给出备份 zip 路径，方便用户日后找回代码。

## 常见变体速查

| 场景 | 命令示例（确认后再加 `--yes`） |
|---|---|
| 只删 AI 创建的项目目录，但保留 Docker 中间件方便下次直接用 | `--record <id> --include project,runtime`（不加 middleware 即不清理容器，不加 daemon-json 即不动镜像源） |
| 保留项目源码，只清掉 init 生成/改过的配置 | `--record <id> --include runtime,configs --keep-project`（加 `--keep-project` 会自动补入 configs；确认后加 `--yes`） |
| 项目目录早被手动删了，只想清理残留容器和环境 | `--record <record_id> --include default,env --components all` |
| 本机有 `TAYBCT_AI_RECORD_DIR` 自定义台账目录 | 运行脚本前在环境中带上同一个 `TAYBCT_AI_RECORD_DIR`（`uninstall.py` 与 `ai_record.py` 都会自动读取） |

## 资源索引

- `scripts/uninstall.py`：纯标准库 Python 3.9+ 实现。`--list` 列出全部台账；默认只读输出清理计划；`--include`（`default`/`all`/逗号类别）与 `--exclude`、`--components` 精确圈定范围；`--yes` 执行；`--keep-project`、`--backup-project`、`--restart-docker`、`--archive-record`、`--json` 辅助控制。运行 `python scripts/uninstall.py --help` 查看完整说明。
- `references/safety-and-ledger.md`：台账 schema 与事件分类对照表、`daemon.json` 三分支还原策略、跨项目共享组件/sudo/UAC/Windows 只读文件/无台账项目等边界与排错说明。
- 与 `spring-taybct-init/scripts/ai_record.py` 的关系：`ai_record.py cleanup-plan` 输出的是文本建议清单（不执行、不做基线二次卸载拦截）；本技能的 `uninstall.py` 读取同一份台账，额外做了基线交叉保护、预存在目录禁删护栏、跨记录共享提醒、幂等执行与执行报告落盘，二者不会冲突。清理结束后原台账仍可用 `ai_record.py show` 查看历史记录。
