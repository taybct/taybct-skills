# spring-taybct-manager 路由与衔接手册

本文件在需要处理多阶段串联、复杂意图判断或子技能安装异常时按需读取。子技能的具体执行细节始终以各子技能自己的 `SKILL.md` 为准。

## 1. 典型用户话术 → 子技能速查

### spring-taybct-init
- “帮我初始化一个 taybct 项目 / 从零搭一套 spring-taybct 环境并跑起来”
- “本地启动 cloud（微服务）/ single（单体）项目”
- “帮我装 Docker / JDK 21 / Maven / Node 再初始化 taybct，顺便配下 Docker 国内镜像”
- “用 Maven archetype 生成 taybct 项目 / 用 3.5.5 版本初始化 taybct”
- “从私有前端模板仓库拉前端（token）/ 用我本地前端文件夹把 taybct 跑起来”

### spring-taybct-uninstaller
- “把 spring-taybct-init 装的项目删掉 / 删除 taybct 项目并清理环境”
- “不要这个项目了，把当时 AI 帮我装的 Java/Docker/镜像源配置一起清掉，我自己原来装的别动”
- “项目目录已经删了，把 init 留下的 Docker 容器和 daemon.json 配置还原一下”
- “卸载 taybct 项目并还原环境 / 清理 init 创建的中间件容器和配置 / spring-taybct-uninstaller”

### spring-taybct-code-maker
- “根据这份 Word/PDF/Excel/原型图/流程图在 taybct 项目里做一套 XX 管理功能并跑起来”
- “帮我做个 XX 功能，要建表、插点测试数据、配菜单和接口权限、能登录后台看到页面”
- “需求文档里有很多个业务大类，帮我拆成模块来做”（触发其模块盘点、复用与新建模块逻辑）
- “需求变了：XX 表加个字段 / 改字段长度 / 改名字，同步改数据库数据、前后端代码和权限，再重启让我看看”
- “数据库里已经有 t_xxx 表了，给我做出前后端增删改查页面并打开浏览器演示”（code-maker 方式 B，直接读表元数据）

### spring-taybct-MybatisX-maker
- “数据库里已有 t_xxx 表，用 MyBatisX 模板给我生成 domain、controller、service、mapper、DTO”
- “只要后端这 12 个 CRUD 文件，前端我自己写”
- “按 12 条规则生成代码并做阿里规范排版（JDT/Javadoc/XML 缩进）和规则检查”
- “这张表结构改了，用 MyBatisX 模板重新生成后端代码并复核”（注意：若同时要求保留/同步已有自定义业务代码、建菜单权限或改前端，优先评估 code-maker 的覆盖备份与 diff 机制是否更合适，并向用户说明差异）

### spring-taybct-upgrader
- “把这个 cloud / single 项目从 3.5.5 升级到新版框架 / 升到 3.6.x”
- “项目是 git 克隆后改了 origin 的（或 tag detached HEAD），怎么合上游新版 tag”
- “项目是 archetype 生成的，帮我用三方合并升级框架，别让我手工搬业务代码”
- “升级框架时顺便看看前端底座要不要更新（gx-web-monorepo-template / vue-pure-admin）”

### spring-taybct-packaging-tool
- “把后端打成可执行 jar，顺便把前端也打包，产物一起给我”
- “打包时把源码打进 jar / 排除某些 resources 文件 / 手动部署要 sources.jar”
- “前端按 config.json 的某个配置打包 / 把产物发 Docker 镜像仓库或公司包仓库”
- “给我一份完整的部署方案文档（环境、中间件、启动脚本、前端部署）”

## 2. 跨阶段衔接检查清单

串联两个子技能时，在进入下一个子技能前核对这些交接项，并以文本形式写进 `Skill` 工具的 `args`（或降级执行时的上下文说明）里：

| 交接项 | 从上一阶段获取 | 传递给下一阶段的作用 |
|---|---|---|
| 后端根目录 | init 创建/克隆目录、upgrader 工作目录 | 定位 `sql/business/`、读取数据源配置（dynamic primary / SM4 `ENC(...)`）、执行 Maven/Gradle 编译打包 |
| 项目类型 | `cloud` 或 `single` | code-maker 决定默认模块（cloud `module-business` / single `run`）、网关路由或 `application-taybct.yml` 前缀检查、重启策略；packaging-tool 决定多模块 jar 收集与启动脚本 |
| 前端目录 | init 拉取或指定的前端文件夹 | code-maker 生成页面并读取 `AGENT.md`/`AGENTS.md`；packaging-tool 识别 monorepo 与打包配置；避免前端路径丢失 |
| Git 分支 | 当前所在本地功能分支名 | 避免子技能在已符合规约的功能分支上重复建分支，或误切回基线分支 |
| 模块与前缀 | 新建/复用的业务模块名、网关外部 Path 前缀或 single `taybct.serve` 前缀 | code-maker 生成 Controller `@RequestMapping`、前端 `modulePath`、`sys_permission` `url_perm` 与重启范围保持一致 |
| 服务与端口状态 | 已启动的基础服务与业务服务、前端访问地址 | code-maker 阶段 5 精准重启目标模块而不误杀无关服务；upgrader 验证闭环复用端口配置 |
| 产物清单 | jar 路径、前端 dist/zip 路径、SQL 迁移与回滚脚本路径 | packaging-tool 核对交付物完整性；部署文档记录版本与变更 |

## 3. 典型组合剧本

### 剧本 A：全新项目从零到业务演示再到部署包
1. `spring-taybct-init`：确认 cloud/single、来源、版本、前端来源，跑完 init → run → verify 并确认前端可访问。
2. 询问用户是否继续开发第一个业务功能（若用户初始诉求已明确“搭好环境直接做 XX 功能”，init 验证通过后直接进入下一步，无需多余确认）。
3. `spring-taybct-code-maker`：传入后端路径、前端路径、cloud/single、需求材料路径；完成后确认服务重启与浏览器预览结果。
4. 用户确认要打包交付时，调用 `spring-taybct-packaging-tool`：传入后端/前端路径，由它按阶段询问打包与交付选项。

### 剧本 B：老项目升级框架 + 需求变更
1. `spring-taybct-upgrader`：完成框架版本升级、SQL/Nacos 差异确认执行与 init/run/verify 验证（前端底座升级由其内部询问用户）。
2. 升级闭环通过后，再调用 `spring-taybct-code-maker` 处理新需求或表结构变更。
3. 注意：不要把框架升级中的「改表结构/执行 SQL」交给 code-maker 做，升级 SQL 属于 upgrader 的迁移清单范畴。

### 剧本 C：纯后端补表代码 → 后续补全栈页面
1. 先用 `spring-taybct-MybatisX-maker` 生成 12 个后端文件并完成排版、规则检查和 AI 复核。
2. 用户后续说“这些表还要配菜单权限和前端页面跑起来”时，转 `spring-taybct-code-maker`（方式 B 读已有表），提醒 code-maker 会自动备份已有同名文件并基于模板 diff/合并，按其覆盖确认流程执行。

### 剧本 D：项目下线与环境清理还原（init → uninstaller）
1. 用户表示通过 `spring-taybct-init` 搭建的项目不再需要，要求删除项目并清理当时 AI 安装的环境与配置。
2. 交接上下文时给出：项目绝对路径（或 `record_id`，项目已被手动删除时 `record_id` 尤其重要）、用户是否要连系统环境（Java/Docker/nvm 等）一起卸载、是否有还要保留的业务代码/数据库数据。
3. 交给 `spring-taybct-uninstaller` 后，严格按它的流程先跑只读计划，向用户展示「待清理 / 严格保护（用户原有环境）/ 人工跟进」三栏清单，经 `AskUserQuestion` 确认清理档位与可选卷/镜像/组件后再加 `--yes` 执行。
4. 注意：若用户只是嫌端口冲突或想重跑初始化，不要走 uninstaller（会删容器/配置/环境），走 `spring-taybct-init` 重新幂等 `init` 即可。

## 4. 子技能安装与降级执行细节

### skill_hub.py 命令速查

```bash
# 人类可读文本检查（项目级 + 用户级）
python scripts/skill_hub.py --check

# JSON 输出，供脚本化解析（有缺失项时退出码仍为 0）
python scripts/skill_hub.py --check --json

# 查看本聚合技能支持管理的 6 个子技能清单
python scripts/skill_hub.py --list

# 安装指定技能（仅未安装项，已存在的自动跳过）
python scripts/skill_hub.py --install spring-taybct-init spring-taybct-upgrader spring-taybct-uninstaller

# 安装全部缺失的整合内技能
python scripts/skill_hub.py --install missing

# 覆盖更新已安装技能（必须先获得用户确认；自动备份到 ~/.workbuddy/skill-backups/）
python scripts/skill_hub.py --install spring-taybct-code-maker --force

# 自定义来源（默认 https://gitee.com/taybct/taybct-skills.git 的 main 分支）
python scripts/skill_hub.py --install missing --repo-url "https://gitee.com/taybct/taybct-skills.git" --ref main
```

### 拉取失败排查
- `git clone` 超时或 TLS 报错：多为网络/代理问题。确认能访问 `https://gitee.com/taybct/taybct-skills` 后重试；不要改用来源不明的镜像站下载技能代码。
- `sparse-checkout` 失败：本机 Git 版本过老（建议 Git ≥ 2.25）；或 `--ref` 分支名不存在，默认保持 `main`。
- Windows 目标路径含中文/空格：脚本内部使用 `pathlib` 与列表参数调用 `subprocess.run`，无需手工拼接引号；但调用脚本本身时路径参数用引号包起来。

### 会话内降级执行注意事项
- 刚通过 `--install` 复制到 `~/.workbuddy/skills` 的技能，WorkBuddy 可能要**新开对话**才会把它加入 `Skill` 工具的可用列表。
- 当前会话内继续任务时，直接 `Read` 该子技能目录的 `SKILL.md` 并严格照做即可；该 `SKILL.md` 中引用的 `scripts/xxx.py` 请拼接为 `<子技能目录>/scripts/xxx.py` 的绝对路径再运行，`references/xxx.md` 同理用绝对路径读取。
