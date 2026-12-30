# 环境准备（Docker / JDK 21 / Python / Git / Maven / Node）

## 1. 环境基线

| 组件 | 版本要求 | 何时必需 | 用途 |
|---|---|---|---|
| Python | 3.9+ | 始终 | 运行 `taybct.py` 与本技能脚本 |
| JDK | **21**（Temurin 21 推荐，需含 `javac`） | 始终 | 项目编译、`GenKeys#rotate` 密钥轮换、运行 |
| Docker | Docker Desktop（Win/macOS）或 Docker Engine + **Compose v2** | 始终 | `init` 启动 Nacos / Redis / PostgreSQL / RabbitMQ / ES / Logstash / RustFS |
| Git | 任意较新版本 | `git` 克隆模式 | 拉取源码与后续 `git pull` 更新 |
| Maven | 3.9+ | `archetype` 模式必需；`git` 模式可选（可用项目自带 `gradlew`） | `mvn archetype:generate`、构建/密钥轮换（有 `mvn` 时优先用 Maven） |
| nvm | nvm-windows / nvm-sh（推荐） | 仅启用前端时（推荐安装） | 按前端项目 `engines.node` 安装/切换 Node 版本，再激活 pnpm/yarn |
| Node + 包管理器 | 按前端项目 `engines` / `packageManager` | 仅启用前端时 | 检查 nvm、Node、npm、pnpm、yarn（按项目实际使用）后安装依赖并启动前端开发服务器 |

资源提示：中间件镜像合计约 1–3 GB，Docker Desktop 建议分配 ≥ 4 GB 内存；cloud 默认启动 4 个 JVM，首次 Maven/Gradle 构建需要下载依赖。

本技能提供只读检查与按系统安装脚本（默认只打印计划，用户同意后才执行）：

```bash
python <skill>/scripts/check_env.py --project cloud --mode git [--frontend <dir>] --json
python <skill>/scripts/install_env.py --component java,docker --dry-run
python <skill>/scripts/install_env.py --component java,docker --yes
```

> 如果电脑上连 Python 都没有：先按下面对应系统的方法安装 Python 3.9+，重新打开终端后再运行 `check_env.py`。

## 1.1 Docker 国内镜像源（拉镜像慢必须先配）

直连 Docker Hub 拉取 Nacos / PostgreSQL / Redis / RabbitMQ / ES 等镜像在国内通常很慢甚至超时。Docker 就绪后应**顺序**完成：只读检查 → 展示计划并征得同意 → 备份并写入 → 重启 Docker → `docker info` 校验 `Registry Mirrors` 生效。

```bash
# 只读检查：读取现有 daemon.json，按顺序探测候选国内镜像站是否可达
python <skill>/scripts/docker_mirror.py --json

# 确认后写入（自动备份 daemon.json.bak-时间戳，保留其他字段与已有镜像源）并尝试重启 Docker
python <skill>/scripts/docker_mirror.py --yes --restart --json

# 自定义候选镜像源 / 不探测直接写入
python <skill>/scripts/docker_mirror.py --mirrors https://docker.m.daocloud.io,https://docker.1ms.run --yes --json
```

- 配置文件位置：Windows/macOS 为 `~/.docker/daemon.json`（设置了 `DOCKER_CONFIG` 时取 `$DOCKER_CONFIG/daemon.json`）；Linux 为 `/etc/docker/daemon.json`（需 root/sudo 写入）。
- 手工配置时保持原有字段，仅增加/合并 `registry-mirrors`，例如：

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://docker.1ms.run",
    "https://docker.xuanyuan.me"
  ]
}
```

- 重启后验证：`docker info` 输出中应有 `Registry Mirrors:` 且下面列出已配置地址；`docker_mirror.py --json` 应返回 `configured=true`、`daemon_applied=true`。Windows/macOS 修改后需退出并重启 Docker Desktop（或 `docker desktop restart`）；Linux 执行 `sudo systemctl restart docker`。
- 写入前脚本会先备份并保留用户已有自定义配置；如果现有 `daemon.json` 不是合法 JSON，脚本会报错且**不会覆盖**，请先手动修复。镜像站不可用时按候选顺序自动退化；`init` 时仍可在命令上加 `--registry docker.m.daocloud.io`（或 `TAYBCT_IMAGE_REGISTRY`）。

## 1.2 前端环境（优先用 nvm 管理 Node 与包管理器）

启用前端时，`check_env.py --frontend <dir>` 会检查 `nvm`（推荐项，缺失列入 `recommended_missing`）与 `node`、`npm`、`pnpm`、`yarn`、`bun`。**用户已安装 nvm 最好；未安装时优先安装 nvm**，再用 nvm 按项目 `engines.node` / `packageManager` 安装 Node 与包管理器：

```bash
# 1) 检查前端环境（含 nvm）
python <skill>/scripts/check_env.py --project <cloud|single> --mode <git|archetype> --frontend <dir> --json
python <skill>/scripts/frontend_info.py --dir <dir> --json

# 2) 未安装 nvm 时安装（先看计划，征得同意后 --yes）
python <skill>/scripts/install_env.py --component nvm --dry-run
python <skill>/scripts/install_env.py --component nvm --yes

# 3) 重开终端/AI 会话后，用 nvm 安装项目所需 Node 版本并激活 pnpm/yarn（先看计划，征得同意后 --yes）
python <skill>/scripts/setup_frontend_env.py --dir <dir> --json
python <skill>/scripts/setup_frontend_env.py --dir <dir> --yes --json
# 可选：--node-version 20 / 20.11.1 / lts 覆盖目标版本
```

- 各系统安装 nvm：
  - Windows：`winget install -e --id CoreyButler.NVMforWindows`（或 `choco install nvm -y`）；安装后重开终端；`nvm use` 需要管理员权限或开启 Windows 开发者模式（创建符号链接）。
  - macOS：`brew install nvm`，在 `~/.zshrc` 加入：
    ```bash
    export NVM_DIR="$HOME/.nvm"
    [ -s "$(brew --prefix nvm)/nvm.sh" ] && \. "$(brew --prefix nvm)/nvm.sh"
    ```
  - Linux：`curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash`，重开终端或 `source ~/.bashrc`。
- `setup_frontend_env.py` 的版本选择：`engines.node` 为精确版本直接用；`^`/`~`/`20.x` 锁定主版本；`>=18` 等范围优先选满足范围的 LTS 主版本；未声明用最新 LTS。当前 Node 不满足时执行 `nvm install/use`（macOS/Linux 同时设置 `nvm alias default`），并激活包管理器：`corepack enable && corepack prepare <packageManager 字段> --activate`（无 corepack 时 `npm install -g <spec>`）。
- 用户拒绝安装 nvm 或 nvm 安装失败时：若系统 Node 版本已满足要求，可退回 `install_env.py --component node,pnpm|yarn` 直接安装；否则如实说明阻塞原因。

## 1.3 操作留痕（AI 安装 vs 用户原有）

任何安装/配置/写文件之前，先创建基线记录，之后所有脚本带 `--record <record_id>`：

```bash
python <skill>/scripts/ai_record.py baseline --project-dir <项目目录> --project <cloud|single> --mode <git|archetype> [--frontend-dir <前端目录>] --json
python <skill>/scripts/install_env.py --component java,docker --yes --record <record_id>
python <skill>/scripts/docker_mirror.py --yes --restart --record <record_id> --json
python <skill>/scripts/setup_frontend_env.py --dir <前端目录> --yes --record <record_id> --json
```

- 基线记录操作前已有的工具及版本、`daemon.json` 是否存在/镜像源、容器/卷/网络/镜像、目标目录状态；`install_env.py` 等脚本只把本次 AI 安装/写入的内容追加为事件（含卸载提示、备份路径）。
- 后续 `ai_record.py show --record <record_id>` 可区分「AI 安装的组件」与「用户原有工具」；`cleanup-plan` 只给出清理 AI 创建内容的建议命令，不自动执行。
- 台账在 `~/.taybct/ai-records/`，不随项目删除而丢失。

## 2. Windows

推荐使用 Windows 10 2004+ / Windows 11，自带 `winget`。

```powershell
# Python 3.12（3.9+ 均可）
winget install -e --id Python.Python.3.12
# Git
winget install -e --id Git.Git
# JDK 21（Temurin，含 javac）
winget install -e --id EclipseAdoptium.Temurin.21.JDK
# Maven（archetype 模式必需；git 模式可选）
winget install -e --id Apache.Maven
# Node LTS（仅前端需要）
winget install -e --id OpenJS.NodeJS.LTS
```

**Docker Desktop（Windows）**

1. 启用 WSL2（管理员 PowerShell）：`wsl --install`；如提示需要重启，先重启电脑。
2. 安装：`winget install -e --id Docker.DockerDesktop`（或从 <https://www.docker.com/products/docker-desktop/> 下载安装包）。
3. 安装后**手动启动 Docker Desktop**，按提示完成首次启动（可能要求注销/重启、开启虚拟化）。
4. 验证：`docker info` 成功且 `docker compose version` 有输出。

**JDK 21 环境变量（PowerShell）**

```powershell
# 找到实际安装目录（版本号可能不同）
Get-ChildItem "C:\Program Files\Eclipse Adoptium" -Directory
# 设置为用户级 JAVA_HOME，然后重新打开终端 / AI 会话
[Environment]::SetEnvironmentVariable("JAVA_HOME", "C:\Program Files\Eclipse Adoptium\jdk-21.0.x-hotspot", "User")
```

- 也可以让 `check_env.py` 自动发现标准安装目录；若当前生效的是 Java 17/25，请把 `JAVA_HOME` 指向 JDK 21（`taybct.py` 优先用 `JAVA_HOME`）。
- `winget` 不可用时：可从下方「手动下载」链接安装，或使用 `choco` / `scoop`（`install_env.py` 会优先尝试 winget，其次 choco）。

## 3. macOS

需要 Homebrew（<https://brew.sh>）：

```bash
brew install python@3.12 git maven node pnpm
brew install --cask temurin@21
brew install --cask docker
open -a Docker     # 启动 Docker Desktop，等待 docker info 成功
```

- JDK 21 路径：`/usr/libexec/java_home -v 21`；需要时在 `~/.zshrc` 中 `export JAVA_HOME=$(/usr/libexec/java_home -v 21)`。
- Apple Silicon 与 Intel 均使用官方 Temurin 21 cask。

## 4. Linux

### Ubuntu / Debian

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-pip git openjdk-21-jdk maven nodejs npm
# Docker Engine + Compose 插件（二选一）
# 方式 A：官方便捷脚本（本技能 install_env.py 使用）
curl -fsSL https://get.docker.com -o /tmp/taybct-get-docker.sh
sudo sh /tmp/taybct-get-docker.sh
# 方式 B：按官方文档添加 Docker 仓库安装 docker-ce docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"   # 重新登录后生效
```

- 若发行版仓库没有 `openjdk-21-jdk`（如较旧的 Debian），按 <https://adoptium.net/installation/linux/> 添加 Adoptium 仓库，或下载 Temurin 21 tar.gz 解压后设置 `JAVA_HOME`。
- pnpm：`corepack enable && corepack prepare pnpm@latest --activate`（或 `sudo npm install -g pnpm`）。

### Fedora / RHEL 系

```bash
sudo dnf install -y python3 python3-pip git java-21-openjdk-devel maven nodejs npm
curl -fsSL https://get.docker.com -o /tmp/taybct-get-docker.sh && sudo sh /tmp/taybct-get-docker.sh
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

### Arch Linux

```bash
sudo pacman -Sy --noconfirm python git jdk21-openjdk maven nodejs npm docker docker-compose
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

- WSL2 中：推荐直接用 Windows 的 Docker Desktop 并开启 WSL Integration；若在 WSL 内装 Docker Engine，systemd 不可用时用 `sudo service docker start`。
- 无 root/sudo 权限时，把 `install_env.py` 打印的命令交给管理员执行，或使用用户级安装（如解压 JDK tar.gz 到 `$HOME` 并设置 `JAVA_HOME`/`PATH`）。

## 5. 安装后验证

```bash
python --version        # 3.9+
git --version
java -version           # 21（或 JAVA_HOME 指向 JDK 21）
mvn -v                  # 可选；输出中 Java version 应为 21
docker --version
docker compose version  # Compose v2
docker info             # 守护进程运行中，且 Registry Mirrors 含已配置的国内源
node -v && npm -v && pnpm -v && yarn -v   # 仅前端需要（推荐用 nvm 管理；按项目实际使用的包管理器）
nvm -v                                  # 前端推荐使用 nvm（Windows nvm-windows；macOS/Linux 需先加载 nvm.sh）
```

- 安装后若当前终端/AI 会话仍找不到新命令：**重新打开终端或重启 AI 会话**，或在当前会话中设置 `JAVA_HOME` / `PATH`。
- 最终以 `python <skill>/scripts/check_env.py --project <id> --mode <git|archetype> [--frontend <dir>]` 输出 `结论: 环境就绪`（退出码 0）为准。

## 6. 常见安装问题

| 现象 | 处理 |
|---|---|
| `docker info` 报 `error during connect` / `pipe dockerDesktopLinuxEngine` | Docker Desktop 未启动；启动并等待托盘图标就绪后重试 |
| Docker Desktop 启动失败 | 确认 BIOS 虚拟化已开启、WSL2 已安装（`wsl --status`）；Windows 家庭版需 WSL2 后端 |
| `java -version` 不是 21 | 安装 Temurin 21 并把 `JAVA_HOME` 指向 JDK 21；重新打开终端 |
| `mvn -v` 的 Java version 不是 21 | Maven 使用 `JAVA_HOME`；修正 `JAVA_HOME` 后重开终端 |
| 只有 `java` 没有 `javac` | 安装的是 JRE；改装 JDK 21 |
| `pnpm` 不存在 | `corepack enable && corepack prepare pnpm@latest --activate`，或 `npm install -g pnpm` |
| `yarn` 不存在 | `corepack enable && corepack prepare yarn@latest --activate`，或 `npm install -g yarn`（也可 `install_env.py --component yarn --yes`） |
| 未安装 nvm / `nvm` 命令找不到 | 安装 nvm：`install_env.py --component nvm --dry-run` 查看计划后加 `--yes`；安装后重开终端/AI 会话（macOS Homebrew 需配置 `NVM_DIR`；Linux 重新加载 `~/.bashrc`） |
| `nvm use` 报权限不足 / 无法创建符号链接（Windows） | 以管理员身份打开终端，或在「设置 → 开发者选项」开启开发人员模式后重试；也可手动执行 `nvm use <版本>` |
| `setup_frontend_env.py` 返回 `need_nvm=true` | 先安装 nvm 并重开终端/AI 会话，再重跑该脚本；不要跳过 nvm 直接安装不匹配版本的全局包管理器 |
| `docker pull` / `init` 拉镜像很慢或超时 | 先配置国内镜像源：`docker_mirror.py --json` 查看，确认后 `--yes --restart`，重启 Docker 后 `docker info` 确认 `Registry Mirrors`；仍慢再加 `--registry docker.m.daocloud.io` |
| `docker_mirror.py` 报 `daemon.json 不是合法 JSON` | 先修复现有 `~/.docker/daemon.json`（或 Linux `/etc/docker/daemon.json`）的 JSON 语法；脚本不会覆盖损坏文件，修复后再运行 |
| `daemon.json` 写入报无权限 | Linux 用 `sudo python <skill>/scripts/docker_mirror.py --yes --restart --json`，或按脚本输出的 `next_steps` 手动合并 `registry-mirrors` |
| Node 版本不符合 `engines.node` | Windows 用 nvm-windows、macOS/Linux 用 nvm 切到项目要求的版本后再装对应 pnpm（不要用全局版本硬跑） |
| Linux `docker` 报 permission denied | `sudo usermod -aG docker $USER` 后重新登录 |
| 无管理员权限 | 把 `install_env.py --dry-run` 打印的命令交给管理员；或手动安装到用户目录并配置环境变量 |

## 7. 手动下载

- Docker Desktop：<https://www.docker.com/products/docker-desktop/>
- Docker Engine：<https://docs.docker.com/engine/install/>
- Eclipse Temurin 21：<https://adoptium.net/temurin/releases/?version=21>
- Python：<https://www.python.org/downloads/>
- Git：<https://git-scm.com/downloads>
- Maven：<https://maven.apache.org/download.cgi>
- Node.js：<https://nodejs.org/>
