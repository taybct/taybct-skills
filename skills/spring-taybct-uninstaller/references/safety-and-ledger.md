# 台账结构与清理安全矩阵（spring-taybct-uninstaller）

本文件供需要排查清理依据、处理特殊台账或判断边界情况时按需读取。日常清理流程以 `SKILL.md` 与 `scripts/uninstall.py --help` 为准。

## 1. 台账从哪来、存在哪

`spring-taybct-init` 在阶段 0（任何安装、写配置、拉代码、init 之前）调用 `ai_record.py baseline` 生成台账，并在后续脚本带 `--record <record_id>` 执行时自动追加事件：

- 全局台账：`~/.taybct/ai-records/<record_id>.json`（环境变量 `TAYBCT_AI_RECORD_DIR` 可改变目录；`uninstall.py` 同样读取该环境变量）。
- 项目内指针：`<项目>/.taybct/ai-record.json`（含 `record_id`、`ledger_path`）。项目目录被删后指针随之消失，但全局台账仍在。
- 原有文件备份：`~/.taybct/ai-records/backups/<record_id>/files/...`（init 前备份的已知配置文件）与 `docker_mirror.py` 生成的 `daemon.json.bak-<时间戳>`。
- 本技能产出的执行报告与备份：
  - 执行报告：`~/.taybct/ai-records/cleanup-reports/<record_id>-<时间戳>.json`。
  - 删除前项目源码备份（仅 `--backup-project`）：`~/.taybct/ai-records/backups/<record_id>/project-snapshot-before-uninstall-<时间戳>.zip`（不含 `.git`、`target`、`node_modules`、`build`、`dist`、`logs`）。
  - 归档台账（仅 `--archive-record` 且执行无 failed）：`~/.taybct/ai-records/archive/<record_id>.json`（移动而非删除，`uninstall.py` 仍能解析到）。

## 2. 台账关键字段与清理映射

### baseline（AI 动手前的环境快照）

| 字段 | 作用 | 保护规则 |
|---|---|---|
| `baseline.tools.<name>.available` / `path` / `version` | 操作前各工具是否已存在（python/git/java/mvn/docker/node/npm/pnpm/yarn/bun/corepack/nvm） | `available=true` 的一律视为**用户原有工具**，即使后续出现 `env/install` 事件也拒绝卸载 |
| `baseline.dirs.project` / `baseline.dirs.frontend` | 操作前项目/前端目录是否已存在（`exists`/`empty`） | 若目录在 init 前已存在，即使 `project/create` 事件存在，也禁止整体删目录 |
| `baseline.docker` / `init_baseline.docker` | init 前后两次快照的 `all_containers`、`running_containers`、`volumes`、`networks`、`images`、`daemon_json` | 出现在快照中的容器/卷/网络/镜像一律加入保护名单，绝不删除 |

### events（AI 操作事件流）

`uninstall.py` 只认以下带 `by_ai=true` 且非 `pre_existing` 的事件，其他一律不动：

| category / action | 含义 | 默认是否执行 | 处理方式 |
|---|---|---|---|
| `runtime`（由项目目录 `taybct.py` 推导） | 停止后端 | 是（include=runtime） | `python taybct.py run --stop`（只停 `.taybct/run.json` 记录的进程，不强杀未知进程） |
| `middleware` / `start` | init 启动的容器 | 是（middleware） | 先排除基线快照容器，再逐个 `docker rm -f <name>`；**绝不运行 `docker compose down`**（避免误删同 compose 项目下用户原有容器） |
| `middleware` / `volume-create` | init 新建的卷 | 否，需显式 `volumes` | 排除基线卷后 `docker volume rm <name>`；会清空数据库数据，必须单独向用户确认 |
| `middleware` / `network-create` | init 新建的网络 | 是（middleware） | 排除基线网络后 `docker network rm <name>`；容器未删干净占用网络时安全报错 |
| `middleware` / `image-pull` | init 新拉且基线没有的镜像 | 否，需显式 `images` | `docker rmi <image>`；若其他容器仍在使用会失败并如实报告 |
| `docker-config` / `update` | 修改/新建 `daemon.json` | 是（daemon-json） | 见下方「daemon.json 三种分支」；若 Docker 本体也在本次卸载范围内则自动跳过 |
| `project` / `create` | AI 创建的项目目录 | 是（project） | 仅当 `pre_existing=false` 且 `baseline.dirs.project.exists!=true` 且通过路径安全护栏时整体 `shutil.rmtree`（自动处理 Windows 只读 `.git` 文件） |
| `frontend` / `clone` | AI 克隆的前端模板仓库 | 是（frontend） | 仅当 `pre_existing=false` 且非 `baseline.dirs.frontend` 原有目录时删除；用户本地前端目录只进 `protected` |
| `config` / `create` | init 新建的项目配置文件 | 保留项目目录时自动执行（configs） | 仅删除台账记录 `action=create` 且 `existed_before=false` 且位于项目目录内的文件 |
| `config` / `modify` | init 修改的原有配置 | 保留项目目录时自动执行（configs） | `rollback.type=restore-backup` → 用备份还原；`git-restore` → `git checkout -- <该文件>`；`manual` → 不自动改，列入人工核对 |
| `env` / `install`（`status=ok`） | `install_env.py --yes` 成功安装的系统组件 | 否，需显式 `env`（并可用 `--components` 圈定） | 二次核对 `baseline.tools` 不原有后，按安装历史（winget/choco/brew/apt/dnf/pacman）生成卸载命令执行 |
| `env` / `node-install` | `setup_frontend_env.py` 通过 nvm 安装的 Node 版本 | 同上（类别 env，组件 key 为 `nvm-node`，target 为 `node@<ver>`） | 在卸载 nvm 本体之前执行 `nvm uninstall <ver>`；若正被 `nvm use` 占用导致失败，提示先切换版本 |
| `env` / `pm-activate` | corepack 激活 pnpm/yarn | **永不自动执行** | 只列入 `manual_followups` 建议 `corepack disable <pkg>`（避免误伤其他 Node 项目） |

## 3. daemon.json 三种处理分支（脚本内置保护）

每次清理前，脚本都会先把当前 `daemon.json` 另存为 `daemon.json.bak-before-uninstall-<时间戳>`：

1. **AI 修改前用户已有 `daemon.json` 且有备份**（最常见）：直接复制 AI 首次写入前的备份覆盖回去，完整恢复用户原有镜像源与其他字段（如 `proxies`、`insecure-registries`）。
2. **原有 `daemon.json` 但备份文件丢失**：不覆盖整个文件；解析当前 JSON，只从 `registry-mirrors` 中剔除 AI 新增项并按原顺序恢复原有镜像源，其他字段原样保留。
3. **AI 新建的 `daemon.json`**：若当前 JSON 除 `registry-mirrors` 外无其他键且镜像源均为 AI 写入项，则删除整个文件；若用户后来又手工加了其他配置键或镜像源，则只剔除 AI 写入的镜像源、保留用户新增的其余内容。
4. JSON 解析失败：不修改文件并报 `failed`，把备份路径告知用户人工处理。

修改/还原 `daemon.json` 后必须重启 Docker 才生效：脚本默认只提醒（并在总结中明确写出），加 `--restart-docker` 时会尝试 `docker desktop restart`（Windows/macOS）或免密 `sudo systemctl restart docker`（Linux），失败时给出明确手动步骤。

## 4. 特殊场景与边界处理

- **项目目录已被用户手动删了**：直接 `--record <record_id>`（先 `--list` 查到 record_id）即可继续清理残留的容器、daemon.json 和 AI 环境；`runtime/stop-backend` 因找不到 `taybct.py` 自动跳过。
- **用户只有一个项目、AI 从零装好了全部环境**：这是卸载环境收益最大、风险最小的场景。`protected` 列表里原有工具为空，用户确认后即可 `--include default,env --components all`（按需决定加不加 `volumes`）。
- **多项目共用同一套 AI 安装的环境**：脚本会扫描 `~/.taybct/ai-records/*.json` 中其他「项目目录仍存在」的台账，若其也记录了同一个 `env` 组件或同一容器，会在 action 的 `note` 中给出交叉引用提醒；执行前务必告知用户「卸载 Java/Docker 后另一个项目也会受影响」。
- **需要管理员 / sudo 权限**：
  - Windows：winget/choco 卸载系统级软件可能触发 UAC 或要求管理员终端。若返回权限错误，提示用户「以管理员身份运行 PowerShell，执行报告中的单条命令」，不要在普通会话里无限重试。
  - macOS/Linux：`apt-get`/`dnf`/`pacman` 需要 root。脚本会先探测 `sudo -n true`：有免密 sudo 才自动执行，否则将该项标为 `manual_required` 并把完整 `sudo ...` 命令交给用户在终端输入密码执行。
  - Windows 下若待卸载 Python 正是当前运行 `uninstall.py` 的解释器，脚本自动降级为 `manual_required` 并在新终端执行命令中给出指引（避免卸载程序因文件占用失败）。
- **Linux 上 Python 与 nvm 的特殊保护**：Debian/Ubuntu 系统 `python3` 可能被系统组件依赖，卸载风险标为 `high`；Linux 脚本安装的 nvm 会改写 `~/.bashrc`/`~/.zshrc`，本技能不自动删 `$NVM_DIR` 或改 shell 配置，只给出手动核对建议。
- **无台账的老项目 / 非 init 安装的项目**：本技能**不能**可靠区分哪些是 AI 装的、哪些是用户原有的。此时绝不凭猜测卸载系统环境或删 Docker 资源；如用户坚持清理，只能逐项让用户明确指定具体路径/容器名/组件名，且逐项复述风险并获得确认。
- **幂等重跑**：脚本支持部分失败后重跑同一命令——已删的目录/容器/卷/镜像/文件会记为 `skipped`，不会报致命错误；台账保留全部历史 `cleanups` 与 `events` 供审计。
