# 环境准备（Docker / JDK 21 / Python / Git / Maven / Node）

## 1. 环境基线

| 组件 | 版本要求 | 何时必需 | 用途 |
|---|---|---|---|
| Python | 3.9+ | 始终 | 运行 `taybct.py` 与本技能脚本 |
| JDK | **21**（Temurin 21 推荐，需含 `javac`） | 始终 | 项目编译、`GenKeys#rotate` 密钥轮换、运行 |
| Docker | Docker Desktop（Win/macOS）或 Docker Engine + **Compose v2** | 始终 | `init` 启动 Nacos / Redis / PostgreSQL / RabbitMQ / ES / Logstash / RustFS |
| Git | 任意较新版本 | `git` 克隆模式 | 拉取源码与后续 `git pull` 更新 |
| Maven | 3.9+ | `archetype` 模式必需；`git` 模式可选（可用项目自带 `gradlew`） | `mvn archetype:generate`、构建/密钥轮换（有 `mvn` 时优先用 Maven） |
| Node + 包管理器 | 按前端项目 `engines` / `packageManager` | 仅启用前端时 | 安装依赖并启动前端开发服务器 |

资源提示：中间件镜像合计约 1–3 GB，Docker Desktop 建议分配 ≥ 4 GB 内存；cloud 默认启动 4 个 JVM，首次 Maven/Gradle 构建需要下载依赖。

本技能提供只读检查与按系统安装脚本（默认只打印计划，用户同意后才执行）：

```bash
python <skill>/scripts/check_env.py --project cloud --mode git [--frontend <dir>] --json
python <skill>/scripts/install_env.py --component java,docker --dry-run
python <skill>/scripts/install_env.py --component java,docker --yes
```

> 如果电脑上连 Python 都没有：先按下面对应系统的方法安装 Python 3.9+，重新打开终端后再运行 `check_env.py`。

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
docker info             # 守护进程运行中
node -v && pnpm -v      # 仅前端需要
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
