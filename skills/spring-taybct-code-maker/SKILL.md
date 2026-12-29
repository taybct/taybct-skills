---
name: spring-taybct-code-maker
description: spring-taybct 项目的组合代码生成与运行演示闭环技能（衔接 spring-taybct-init 之后使用）：AI 根据用户提供的文字描述、Word(.doc/.docx)、图片原型/流程图/表结构截图、Excel(.xls/.xlsx/.csv)、PDF（含扫描件）等多格式业务需求，先解析文档与视觉识读图片梳理字段和业务规则，在生成前后端业务代码的同时生成正式数据库建表 SQL 代码并落盘到后端项目 sql/business/ 目录，自动读取后端配置文件中的数据库连接（支持 dynamic-datasource 多数据源 primary 选择与 ENC(...) SM4 密文自动解密）执行建表并插入业务测试数据；再按官方 MyBatisX ftl 模板（Controller-Service-Mapper-MP3 后端 CRUD；前端优先遵循前端底座 AGENT.md/AGENTS.md 规范生成代码，底座未提供 AGENT.md/AGENTS.md 时按底座选 VUE3-TS-Template 或 vue-pure-admin-template）生成基础增删改查并以之为风格基准编写业务代码。生成业务代码后同步配置菜单与接口访问权限（sys_menu 菜单与动态路由 + sys_permission 接口 url_perm/按钮 btn_perm + sys_role_permission 角色授权，支持扫描 Controller 自动收集自定义接口、自动刷新 Redis 权限缓存）。支持后续需求变更闭环：对比新旧需求与数据库真实结构，安全增量同步修改表结构（加列、renamedFrom 改名保数据、改长度/精度/必填回填，确认后删列/缩容）与存量业务数据/测试数据并同步接口权限，输出带时间戳的迁移与回滚 SQL，再基于自动备份 diff 合并更新前后端代码、编译重启与浏览器回归。随后重启前后端服务并打开/刷新浏览器预览。模块落点遵循“默认模块放通用小需求、大需求按业务大类拆分”：cloud 默认通用/小型业务放 module-business、single 放 run 启动模块（用户指定模块始终优先）；遇到含多个独立业务大类的大需求文档，AI 按文档标题/目录结构或内容语义细分大类，先盘点并优先复用语义匹配的已有业务模块，没有匹配模块时以项目内 module-business 为模板新建独立 cloud 微服务模块（自动分配不冲突端口、挂载 Maven/Gradle 构建）或在 single 的 modules 模块目录下与 module-system 同级新建非启动 jar 业务子模块（目录命名跟随兄弟 module-system、mica-auto 装配 + AutoConfiguration.imports 兜底 + @MapperScan 覆盖校验）。每生成/定位一个模块都执行配套配置检查：cloud 检查网关模块的路由配置（spring.cloud.gateway.*.routes，沿用已有真实 Path 外部前缀，缺失补齐 StripPrefix=1 路由）与 OpenAPI 配置（knife4j.gateway.discover.service-config 补齐 order/group-name/context-path 并移出 excluded-services，另只读检查 Nacos gateway.yml 覆盖风险）；single 检查 run/src/main/resources/application-taybct.yml 中 taybct.serve.*.context-path 请求前缀配置（已有保留原值，缺失补建，gen_backend.py 自动把该外部前缀同步进 Controller 类级 @RequestMapping）。并把对应大类的代码、前端 modulePath、sys_permission url_perm 前缀和重启范围（网关配置有变更时带 --restart-gateway 重启网关）精准联动到各自模块。cloud 重启时确保 gateway、auth、system（module-system）、websocket（admin-websocket）4 个必要服务在线，只精准重启本次涉及的业务模块、保留其它未参与的业务模块。当用户说“在 taybct 项目里生成业务代码/功能并跑起来”“根据需求文档/Word/PDF/Excel/原型图生成前后端代码和数据库表”“大需求按业务大类拆分模块/新建业务模块”“按后端配置生成业务表和测试数据”“配置菜单和接口访问权限”“需求变了同步改表结构和数据”“给已有功能加字段/改字段并同步代码”“生成增删改查页面并演示”“用 spring-taybct-code-maker”“/spring-taybct-code-maker”“接着 spring-taybct-init 初始化好的项目做功能”时使用。不适用于全新项目初始化（先用 spring-taybct-init）或单独的纯后端 MyBatisX 规则排版流水线（用 spring-taybct-MybatisX-maker）。
agent_created: true
---

# Spring-Taybct 业务代码生成与运行演示（code-maker）

本技能承接 `spring-taybct-init` 初始化并启动的项目，完成一条完整闭环：

**首次生成：确认环境与需求（文字/Word/图片/Excel/PDF）→ 多格式需求解析与视觉识读 → 模块归类（通用小需求落 business/run；大需求按标题/语义细分大类 → `module_manager.py list` 盘点已有模块 → 优先复用或以 business 为模板新建模块，输出 `module-execution-plan.json` 分组规格）→（分支保护）→ 按模块分组生成数据库建表 SQL 代码落盘项目 `sql/business/` + 自动读后端配置建表插测试数据 + 生成后端基础 CRUD → 按各组 `modulePath` 生成前端基础 CRUD → 按业务规则清单编写业务代码并编译/检查 → 配置菜单（sys_menu）与接口访问权限（sys_permission 按各组 `urlPrefix` + 角色授权 + 刷新权限缓存）→ 重启本次涉及的前后端服务（cloud 可一次重启多个目标业务模块）→ 打开/刷新浏览器交付预览。**

**后续需求变更：合并新旧需求更新 spec/seed/规则清单 → 表结构与数据 dry-run 只读预览（给用户核对）→ `migrate_schema.py --apply` 同步改表结构+刷存量数据+upsert 测试数据并落盘迁移/回滚 SQL → 同步后端与前端业务代码（利用自动备份 diff 合并手工逻辑）→ 编译重启 → 回归验证交付。**

文中 `<skill>` 指本技能目录（默认 `~/.workbuddy/skills/spring-taybct-code-maker`）；`python` 指可用的 Python 3.9+（Windows 也可为 `py -3`）。
Windows Git Bash 下执行带 URL 路径参数（如 `--module-path /xxx`、`--route-path /xxx`）的命令时，在命令前加 `MSYS_NO_PATHCONV=1`（脚本已内置盘符污染拦截）。

## 适用与不适用

- **适用**：已由 `spring-taybct-init`（或其它方式本地启动）初始化好的 `spring-taybct` **cloud**（微服务）或 **single**（单体）项目，需要按需求生成前后端增删改查、补充业务逻辑并运行演示。
- **不适用**：
  - 后端、前端项目都还没初始化/拉取下来 → 先调用 `spring-taybct-init` 完成 init → run → verify。
  - 仅需要后端 MyBatisX 模板生成 + 排版 + 12 条规则检查（不需要前端、不需要写业务逻辑、不需要重启演示）→ 用 `spring-taybct-MybatisX-maker`。
- **外部依赖技能**：`spring-taybct-MybatisX-maker` 必须已安装（本技能的 `gen_backend.py` 复用它的 `dump_model.py`、`emit_model.py`、`Render.java`、`format.py`、`check_rules.py`、`prepare_deps.py`）。默认路径 `~/.workbuddy/skills/spring-taybct-MybatisX-maker`，不在时用 `--maker-skill <路径>` 指定；若本机没有且用户允许安装，可从 `https://gitee.com/taybct/taybct-skills/tree/main/skills/spring-taybct-MybatisX-maker` 获取。

## 红线（优先级高于流程效率）

1. **先问后做，只问缺失项**：
   - 不知道**后端代码位置**时必须先问用户；同时确认项目底座是 `cloud` 还是 `single`（若路径已能明确推断架构，如含 `spring-taybct-modules` 且无 `run/pom.xml`，或 `spec/framework-spec.json` 已声明 scaffold，不必重复追问用户已明确给出的信息，但要在动手前向用户说明判定结果）。
   - 不知道**前端代码位置**时必须先问用户（纯后端需求除外）；随后询问**前端底座**，选项：
     - `gx-web-monorepo-template`（**默认选中，放在第一位**，标注“默认”）→ 无 `AGENT.md`/`AGENTS.md` 时使用 `VUE3-TS-Template`
     - `vue-pure-admin`（第二项）→ 无 `AGENT.md`/`AGENTS.md` 时使用 `vue-pure-admin-template`
     用户已在对话中明确指定底座时直接采用，不再重复询问。用户不需要前端时确认“仅后端”。
   - **前端底座 `AGENT.md` / `AGENTS.md` 优先（不可违反）**：只要前端底座仓库存在 `AGENT.md` 或 `AGENTS.md`（也兼容 `agent.md` 等大小写变体，查找范围覆盖 git 根、monorepo 根、`--frontend-root`、`--src-dir` 上级目录），其目录分层、model/api 组织、页面组件范式、字典/权限/请求约定与类型检查要求**一律优先于默认 FreeMarker 前端模板和默认文件落点**。`gen_frontend.py` 默认 `--agent-mode auto` 已自动落实：`biz-contract` 架构确定性生成 `biz` model/api 工厂 + 桶导出 + 端侧薄壳 + `GxSearch`/`GxPaginationTable` 页面；其它自定义规范不硬套模板，返回 `needAiAuthoring: true` 和完整 `agentRules` 由 AI 亲手按规范编写（详见阶段 3 与 `references/templates-and-paths.md` 第 7 节）。严禁明知有 `AGENT.md` 还用旧模板把文件塞进 `src/types` 或裸写 `request` api 导致违反底座规范。
2. **模块落点与按大类拆分规则（用户指定优先，大需求不堆进 business）**：
   - **用户明确指定优先**：用户明确提出“放到 xxx 模块 / 放到 business / 放到 run”，或显式给了目标模块路径时，按用户指定落点（后端 `--module` + 同步给前端 `--module-path` 与权限 `--url-prefix`，cloud 重启传对应 `--module-dirs`）。
   - **默认模块定位（未指定时）**：cloud 的 `module-business`（`spring-taybct-modules/*-module-business`）与 single 的启动模块 `run` **只放通用或单一主题的小型业务**（通常 1～4 张强关联表的主从业务，如单独“图书管理”）。single 放 `run` 时 `basePackage` 必须在 `RunApplication` 包或子包内（脚本强制检查组件扫描）。
   - **大需求必须按大类拆分/复用/新建模块**（详见 **`references/module-splitting.md`**）：大需求文档包含 ≥2 个独立业务大类/顶层章节/子系统（或 ≥6 张跨域表、用户要求按业务建模块）时，AI **不得把所有代码一股脑塞进 `business`**，必须按文档标题/目录层级（优先）或内容语义聚合细分大类（主从表、同一事务内强耦合表绝不拆散），先 `module_manager.py list` 盘点并**优先复用语义匹配的已有业务模块**，没有匹配模块时通过 `module_manager.py ensure/split` **以 cloud `module-business` 为模板新建独立业务微服务模块**（single 则新建非启动 jar 业务子模块）。避开 `system`/`scheduling`/`lf` 等框架内置模块。
3. **先建本地分支再改项目文件**：向 git 仓库项目写入任何生成代码或业务代码前，先按 `references/business-customization.md` 第 3 节确认并新建本地分支（如 `feat/<功能名>`），不得在 `main`/`cloud`/`single`/`dev` 等主干/开发分支上直接写入。遵守用户全局规约：cloud 基线分支 `cloud`、single 基线分支 `single`（若本地只有 `main` 等其它分支，从当前 HEAD 建分支并说明）。**不自动 git commit / push**，除非用户明确要求（提交推送前先合并远端对应基线最新代码并确认无冲突）。
4. **覆盖保护与手工代码合并**：`gen_backend.py` 与 `gen_frontend.py` 发现目标同名文件已存在时会中止并返回退出码 3 与冲突列表。向用户展示受影响文件、征得明确同意后，才加 `--overwrite` 重跑；**已有手工修改的文件禁止未经确认直接覆盖**。加 `--overwrite` 时脚本会**自动把原有文件备份到 `<work-dir>/backup/<时间戳>/`（输出 `backupDir`）**，AI **必须用 diff 对照备份把原有手工编写的业务逻辑合并回新生成代码**，严禁覆盖后直接丢弃自定义逻辑。推荐先用 `--dry-run` 预览。
5. **数据库表代码同步生成、增量演进与数据安全**：
   - **生成业务代码必须同时生成数据库表代码**：`--spec` 模式下必须把建表 SQL 作为正式产物写入后端项目 `sql/business/<功能名>_schema.sql`（`gen_backend.py` 自动落盘到 `projectSqlFile`）并纳入当前功能分支，不得只在数据库里建表而不交付 SQL 代码文件；也不得篡改官方初始化脚本 `taybct.sql` 或 `_ini/` 下文件。
   - 首次建表只用 `CREATE TABLE IF NOT EXISTS`（`--apply-ddl`），绝不自动 DROP/TRUNCATE 已有表。
   - **后续需求改表与改数据必须走 `migrate_schema.py` 增量迁移**（详见“后续需求变更”章节与 `references/schema-evolution.md`）：先不加 `--apply` 做 dry-run 只读预览并核对 SQL → 确认后加 `--apply` 执行并自动把迁移 SQL 与回滚 SQL 写入项目 `sql/business/migrations/`。**严禁 DROP 业务表重建或手工清空表重插种子来“改表”**。删列（`--drop-columns`）、缩容/跨类型变更（`--allow-type-change`）必须先征得用户明确同意（脚本会自动先备份整表，SQLite 重建保留旧表为 `<tbl>_old_<时间戳>`）。
   - 测试数据（`--seed`）默认**非空表跳过不重复插入**；只有用户明确要求重置或追加时才使用 `--force-seed`。后续需求更新测试数据用 `migrate_schema.py --sync-seed`（按业务键 upsert，只处理 `seed.json` 写出的行，不动其它真实业务数据）。
6. **菜单与接口权限配置（`sys_menu` + `sys_permission`）**：
   - **生成业务代码后必须同时配置菜单和接口访问权限**：除了 `sys_menu`（及 `sys_role_menu`）菜单与动态路由，还必须生成 `sys_permission`（`url_perm` 格式 `METHOD:外部路径`、`btn_perm` 按钮权限、`menu_id` 关联菜单）以及给角色授权用的 `sys_role_permission` 权限 SQL，并作为 `<名称>_menu.sql` 落盘到后端项目 `sql/business/`（绝不篡改官方 `taybct.sql` / `_ini/`）。按钮权限标识放在 `sys_permission.btn_perm`（前端取角色权限的 `btnPerm`），不要靠往 `sys_menu` 插 `menu_type='F'` 代替。
   - 菜单与权限表（`sys_menu`/`sys_role_menu`/`sys_permission`/`sys_role_permission`/`sys_permission_group`）的 SQL 默认只生成不执行；**写库（`menu_sql.py --apply`）必须先征得用户同意**。也可由用户选择在后台界面手动配置（界面保存会自动刷新权限缓存）。
   - **只插 `sys_permission` 不给角色授权、或写库后不刷新 Redis 权限缓存，都会导致非 ROOT 角色接口 403 或权限不生效**（框架 `allow-when-no-match` 默认 `true`：URL 没配规则时放行，一旦配了 `url_perm` 就只放行 `sys_role_permission` 授权角色与默认租户 ROOT）。必须给目标角色（如 `ADMIN` 或用户指定角色）同时写 `sys_role_permission`，并在写库后调用 `POST /system/v1/rolePerm/iniConfig`（或后台保存角色权限）刷新 Redis。
   - **多模块拆分时前缀严格对应**：每个模块组的前端 `--module-path`、菜单权限 `--url-prefix` 必须等于该组后端模块的外部服务前缀（执行清单的 `g.modulePath` / `g.urlPrefix`），**严禁给新建模块的接口套用默认 `/module-business`**。前缀来源已由脚本按框架机制核准：cloud 取网关真实路由 `Path` 外部前缀（如 `/module-erp`，复用 `module-system` 时是 `/system`）；single 非 `run` 子模块按 `application-taybct.yml` 的 `taybct.serve.*.context-path` 同步 Controller 映射与外部前缀（默认 `/module-<key>`，如 `/module-erp`），single `run` 模块为 `""`。同时各组必须传执行清单中各自的 `workDir`、`sqlName`（`specFile`/`seedFile` 已由 `split` 隔离），防止不同分组的 `model.json`、缓存和 `<sqlName>_schema.sql` 互相覆盖。
   - 数据库连接默认**自动读取后端配置文件**（含 dynamic-datasource 主数据源 `primary` 和 `ENC(...)` 密文 SM4 自动解密），不默认写死 PG；连接参数必须与后端实际主数据源对齐（否则页面查询报“表不存在”）。密码不写入项目源码文件、不在总结或日志中回显明文（脚本已脱敏）。
7. **多来源需求完整识读（上传文档/图片时不可跳过）**：
   - 用户提供 Word/Excel/PDF/图片需求资料时，必须先运行 `extract_requirements.py` 提取，并**用 `Read` 读完全部文本/Markdown、用 `ViewImage` 逐张查看全部 `allImagesForVision` 图片（含扫描 PDF 页图、原型图、流程图、表结构截图）**，严禁只看文件名或部分文字就开始生成代码。
   - 业务规则不能只停留在基础 CRUD：梳理出的规则编号 `R01/R02…` 必须在阶段 4 逐条编码实现并在交付时核对完成状态。
8. **生成后 AI 复核不可跳过**：ftl 模板生成的是基础骨架，脚本已修复已知断行 import 等缺陷并做 Prettier 格式化，但 AI 仍须阅读生成结果并按需求改好业务代码、确认 import/路由/类型无误、确认编译或类型检查结果；不得把“脚本退出码 0”等同于“演示可用”。
9. **重启与预览如实报告**：后端重启必须等端口/进程就绪，前端 dev 服务必须确认端口可访问；浏览器打开或刷新后要说明实际访问的 URL、账号与是否需要登录/配菜单。未验证通过不得说“演示已跑通”。
10. **保持服务运行**：演示完成后保持后端服务与前端 dev 服务运行，交付停止方式；不要擅自停掉中间件（Docker）或用户其它进程。禁止强杀非本项目的 java/node 进程（`restart_services.py` 已限定只处理目标模块与跟踪过的前端进程）。

## 阶段 0：需求与路径确认（使用 AskUserQuestion 等提问工具）

整理并向用户确认（已给出的直接采用）：

1. **业务需求来源（支持多格式混传）**：要做什么功能？
   - 用户可直接发文字描述，也可上传/给出文件路径：**Word（.doc/.docx）、图片（.png/.jpg 等原型图/流程图/表结构截图）、Excel（.xls/.xlsx/.csv）、PDF（文字或扫描件）、txt/md，或一个需求资料目录**，可同时给多个文件并附带文字补充说明。
   - 若用户只给了文字描述没给表名 → 由 AI 设计表名（`t_` 前缀 snake_case）与字段规格 JSON（`--spec` 模式），再自动建表并插入测试数据。
   - 若表已在数据库存在且需直接读取真实表结构 → 用 `--tables t_xxx` 模式从后端配置对应的数据库读取元数据生成（也可加 `--seed` 补测试数据）。
2. **后端信息**：
   - 后端代码位置（后端项目根目录，含 `taybct.py` / `pom.xml` / `spec/`）。用户刚跑完 `spring-taybct-init` 时优先从当前会话上下文或最近创建的项目路径获取并确认。
   - 底座 `cloud` 还是 `single`。
   - 目标后端模块：用户指定则从用户；未指定时通用/单一主题小需求 cloud 放 `module-business`、single 放 `run`；大需求文档（多业务大类）默认按大类复用或新建业务模块（向用户说明判定结果，详见阶段 0.5 第 5 步）。
3. **前端信息**：
   - 前端代码位置（前端根目录或 monorepo 根目录）。不知道就问用户。
   - 前端底座：`gx-web-monorepo-template`（默认第一项）或 `vue-pure-admin`。纯后端需求时跳过前端并说明。
   - 若前端是 monorepo 且含多个应用包，`gen_frontend.py` 无法唯一确定 `src` 时返回退出码 4 和 `candidates`，把候选路径给用户选择后传 `--src-dir`。
4. **环境探测（只读）**：确认项目已 `init` 且中间件/基础服务运行正常（`docker ps`、`.taybct/run.json`、端口 9102 是否在线）；若还没初始化或未启动，先引导用户用 `spring-taybct-init` 完成初始化。

## 阶段 0.5：多来源业务需求解析与规格梳理（有文档/图片时必做；纯文字简述）

> 详细规范见 `references/requirement-inputs.md`（含提取原理、PDF 扫描件处理与三份产物格式）。

1. **纯文字需求**：直接在会话中梳理字段、页面交互和业务规则，按下方要求写出 `spec.json`、业务示例数据 `seed.json` 和需求对照清单 `requirement-summary.md`（放入工作目录 `~/.workbuddy/.cache/spring-taybct-code-maker/work/<模块名>/` 或 `--work-dir` 指定目录）。
2. **含上传文件（Word/Excel/PDF/图片）或目录**：
   - 先运行提取脚本（路径支持引号、`file://` URL、多个混传；自动跳过 `~$` 锁文件）：
     ```bash
     MSYS_NO_PATHCONV=1 python <skill>/scripts/extract_requirements.py \
       --out-dir <工作目录>/req-extract \
       "<需求文件1.docx>" "<原型图.png>" "<字段表.xlsx>" "<需求说明.pdf>"
     # 或目录输入： --input-dir "<资料目录>" [--recursive]
     ```
   - 读 `manifest.json`，处理 `warnings`（例如不支持的格式或 `.doc` 转换失败时提示用户转换或补文字）。
   - **逐项识读**：用 `Read` 读完 `allMarkdownFiles`（大 Excel 看 `allCsvFiles` 核对完整行），用 **`ViewImage` 分批逐张查看全部 `allImagesForVision`**（内嵌原型图、流程图、表结构截图、扫描 PDF 渲染页图）。
3. **融合与结构化输出**：把文字补充、Markdown 表格与图片识读结果融合（用户在对话里最新明确的表述优先；材料间冲突列入待确认项），在工作目录生成：
   - `spec.json`：`tables[].fields[]`（`name/type/length/remark/nullable`，decimal 建议 `precision/scale`，表可加 `indexes` 索引），枚举值写进 `remark`（如 `状态：0草稿 1已上架`），不手写审计字段。**若是后续需求变更**：`spec.json` 必须写全目标表的完整字段清单；字段改名写 `renamedFrom`（旧列名），新增必填字段写 `defaultValue`，详见 `references/schema-evolution.md`。
   - `seed.json`（`--seed-file` 用）：按业务文档/Excel/原型中的真实样例编写示例数据，未给样例时写 5–10 条有业务语义的中文示例记录（只写业务字段，主键与审计字段脚本自动填）。
   - `requirement-summary.md`：包含数据字段字典、页面交互、**编号业务规则清单（R01、R02…）**、菜单/权限/导入导出与待确认假设。
4. **确认**：仅当存在关键歧义（表归属冲突、核心计算/状态规则缺失）时用 `AskUserQuestion` 提 1–3 个关键问题；文档清晰时简要展示表清单与核心规则摘要即可继续。
5. **模块归类与拆分规划（决定大需求是否落默认模块）**：
   - 按红线第 2 条判断落点：单一主题小需求（1～4 张强关联表）或未指定模块的通用业务 → 走默认模块（cloud `business`、single `run`），无需 `module-plan.json`。
   - 命中大需求条件（≥2 个独立业务大类/顶层章节/子系统、≥6 张跨域表或用户要求按大类建模块）时：
     1) 先只读盘点现有模块：`MSYS_NO_PATHCONV=1 python <skill>/scripts/module_manager.py list --project-root <后端项目根> --scaffold <cloud|single> --json`（关注 `modules` / `businessModules` 的 `moduleKey`、`serviceName`、`title`、`basePackage`、`artifactId`、`isFrameworkModule` 和 `defaultModule`）。
     2) 按文档标题/目录层级优先、内容语义其次划分大类（主从表/同事务表不拆散；避开 `isFrameworkModule=true` 的框架模块），为每个大类决定“复用已有模块（写 `existingModule`）还是新建模块（写新 `moduleKey` 与中文 `title`）”，未明确归类的少量通用表落入 `unassignedModuleKey`（默认 cloud `business` / single `run`）。在大类语义匹配上也可同步给 `spec.json` 的 `tables[]` 写可选 `"module"` 短标识字段（不写也可，`module-plan.json` 的 `tableNames` 显式分配优先）。
     3) 在工作目录写 `module-plan.json`（格式见 `references/module-splitting.md` 4.2 节），向用户简要展示“大类 → 复用/新建 → 模块名 → 表清单”映射后继续。

## 阶段 1：Git 分支准备（对要写入的后端仓库与前端仓库分别做）

参考 `references/business-customization.md` 第 3 节。在每个是 git 工作区的仓库中执行：

```bash
git -C <仓库路径> status --short
git -C <仓库路径> branch --show-current
# 若当前分支是 main/master/cloud/single/dev 等基线分支，新建本地功能分支（保留工作区已有改动）：
git -C <仓库路径> switch -c feat/<功能英文名>-$(date +%Y%m%d)
```

用户全局规约要求以远端基线分支为基线且本地已存在对应远端基线分支（cloud 的 `origin/cloud`、single 的 `origin/single`）时，先 `git fetch origin` 并与用户确认基线后从 `origin/<基线分支>` 建分支；`spring-taybct-init` 克隆出的 `main` 项目默认从当前 HEAD 建分支即可，避免擅自切换用户版本线。

## 阶段 2：生成后端基础增删改查

模板 URL（无需手下载，`gen_backend.py` 自动解析本地固化模板或下载 Gitee 官方模板到缓存）：
`https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3`
流水线复用参考技能 `spring-taybct-MybatisX-maker`（渲染 → JDT 阿里规范排版 → 12 条规则检查）。

### 方式 0：大需求按大类拆分模块批次（命中红线第 2 条大需求条件时必走）

先用 `module_manager.py split` 一次性解析/复用/新建各大类对应的模块，并把完整 `spec.json` 与 `seed.json` 拆成**每组独立的** `specFile`、`seedFile`、`workDir` 与 `sqlName`：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/module_manager.py split \
  --project-root <后端项目根> --scaffold <cloud|single> \
  --spec <完整 spec.json 路径> \
  --plan <工作目录>/module-plan.json \
  --seed-file <完整 seed.json 路径> \
  --work-dir <工作目录>/module-split --json
```

- **产物与模块骨架**：`split` 返回（并落盘 `<工作目录>/module-split/module-execution-plan.json`）：
  - `modules[]`：1 个目标模块对应 1 个生成批次 `g`，字段含 `moduleKey`、`groupTitle`、`created`（本次是否新建）、`reused`（是否复用）、`moduleDir`、`basePackage`、`serviceName`、`port`、`modulePath`（cloud 取网关真实路由外部前缀如 `/module-erp`；single 非 `run` 子模块为 `taybct.serve` 外部前缀如 `/module-erp`，single `run` 为 `""`）、`urlPrefix`（权限 SQL 用，同 `modulePath`）、`contextPath`（single `application-taybct.yml` 中的 `context-path` 原值）、`routePrefix`（前端菜单路由前缀建议，如 `/erp`）、`sqlName`、`specFile`、`seedFile`、`workDir`、`tables`、`hasUnassignedMerged`（为 true 时说明该组混入了未显式归类的表，需向用户确认归类合理）。
  - `gatewayChanged` / `restartGateway` 与 `restartModuleDirs` / `restartCommandArgs`（cloud 基础为 `["--module-dirs", "dir1,dir2,..."]`；若本次路由或 OpenAPI 配置有改动，自动包含 `"--restart-gateway"`）：**阶段 5 重启后端直接复用**，确保本次所有目标模块都被重启、漏不掉新建模块，也不会误停其它未参与的业务模块。
- **新建模块骨架与配置检查已自动完成（不要手工再复制一份）**：
  - cloud：以项目内 `*-module-business` 为模板克隆（只复制 `pom.xml`、`build.gradle`、启动类与 `config/*Config.java`、resources 根目录 yml，**不带入 business 的 Controller/domain/Mapper**），服务名为 `module-<moduleKey>`，自动分配互不冲突且宿主可绑定的 6 个端口组（dev/prod 与 test 各自的 server/dubbo/qos），自动挂载聚合父 pom / 根 pom / `settings.gradle`。
    - **每生成模块检查网关路由与 OpenAPI 配置（新建和复用都查）**：① 路由检查 `spring.cloud.gateway.*.routes`——已有路由沿用其真实 `Path` 外部前缀，缺失补齐 `StripPrefix=1` 路由（优先插在 `module-business` 路由旁；没有 `module-business` 路由时插到列表末尾或补建 `routes:` 节）；② OpenAPI 检查 `knife4j.gateway.*.service-config`——缺失按现有最大 `order+1` 补 `group-name` 和 `context-path: /`，并自动从 `excluded-services` 移除误排除项；③ 只读检查 `_ini/nacos/nacos-config.zip` 的 `gateway.yml` 是否覆盖 `routes`/`knife4j`（有覆盖风险时输出警告并在工作目录落补丁片段）。写网关文件前自动备份，幂等不重复插。
  - single：在 **`module-system` 所在的 `modules` 模块目录下与 `module-system` 同级**新建非启动 jar 子模块（目录命名跟随兄弟 `module-system`：如 `modules/module-system` → `modules/module-<key>`；`<前缀>-module-system` → `<前缀>-module-<key>`），自动挂载容器/根 pom、`run/pom.xml` 依赖、`settings.gradle`、`run/build.gradle`，校验并必要时补齐 `RunApplication` 的 `@MapperScan`（原文件自动备份到 workDir），不复制模板 `bootstrap.yml`。
    - **每生成模块检查 `application-taybct.yml` 请求前缀配置（新建和复用非 run 模块都查）**：检查 `run/src/main/resources/application-taybct.yml` 的 `taybct.serve` 下该模块 `context-path`——已有条目保留原值，缺失按 `taybct-<moduleKey>: {context-path: "/module-<moduleKey>/"}` 补齐（默认前缀与 cloud 外部前缀一致，写前自动备份）。`gen_backend.py` 随后会把该外部前缀写入生成 Controller 的类级 `@RequestMapping`，保证前端请求路径、Controller 映射与 `url_perm` 三者一致。`run` 默认模块保持 `/v1` 无前缀并做只读检查。生成代码后 `gen_backend.py` 还会自动合并写入各子模块的 `AutoConfiguration.imports` 双保险。
- **循环 `modules[]` 逐组生成后端基础 CRUD**（先不加 `--verify` 快速渲染，待阶段 4 业务代码写完再统一编译）：
  ```bash
  # 对执行清单中每个 g 执行（g.specFile / g.seedFile / g.workDir / g.sqlName 各不相同，严禁改用同一个 spec.json 路径）：
  MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
    --project-root <后端项目根> --scaffold <cloud|single> \
    --module "<g.moduleDir>" --base-package "<g.basePackage>" \
    --spec "<g.specFile>" --sql-name "<g.sqlName>" \
    --apply-ddl --seed --seed-file "<g.seedFile>" --seed-count 10 \
    --work-dir "<g.workDir>" --json
  ```
  每组跑完同样核对 `dbPrepare`、`ruleCheckPass`、`projectSqlFile`（形如 `sql/business/<g.sqlName>_schema.sql`），并记录各组的 `modelJson` 供阶段 3 对应组生成前端使用。业务规则写完后编译验证：cloud 可合并 `mvn -B -DskipTests -pl <modA>,<modB> -am compile`；**single 必须额外验证 `mvn -B -DskipTests -pl run -am compile`**（确保新子模块挂载到 `run` 后整体编译通过）。

下面「方式 A / 方式 B」是**单模块模式**（用户指定模块、或通用/单一主题小需求落默认模块时使用）。

### 方式 A：按需求设计新表（推荐用于“做一个 XX 功能”）

先写表结构 JSON（如 `<临时或缓存目录>/spec.json`）：

```json
{
  "tables": [
    {
      "tableName": "t_book",
      "remark": "图书管理",
      "fields": [
        {"name": "title", "type": "string", "length": 128, "remark": "书名", "nullable": false},
        {"name": "authorName", "type": "string", "length": 64, "remark": "作者"},
        {"name": "price", "type": "decimal", "remark": "价格"},
        {"name": "publishDate", "type": "date", "remark": "出版日期"},
        {"name": "summary", "type": "text", "remark": "简介"}
      ]
    }
  ]
}
```

- `type` 支持 `string/varchar/text/int/long/decimal/double/float/date/datetime/time/boolean/json/bytes`；默认自动补齐 `id, create_user, create_time, update_user, update_time, is_deleted, unique_key` 审计字段，使 domain 继承 `UniqueDeleteLogic` / `BaseEntity`（无需手填这 7 个字段）。
- 若业务表名不带 `t_` 前缀，传 `--strip-prefix` 调整（默认 `t_`）。

执行（**自动读取后端配置文件中的数据库连接建表并插入测试数据**）：

```bash
# cloud（默认 module-business）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold cloud \
  --spec <spec.json 路径> --apply-ddl \
  --seed --seed-file <seed.json 路径> --seed-count 10 \
  --verify --json

# single（默认 run 启动模块）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold single \
  --spec <spec.json 路径> --apply-ddl \
  --seed --seed-file <seed.json 路径> --seed-count 10 \
  --verify --json
```

- **自动读取后端数据库配置**（`references/database-and-seed.md` 有完整规则）：
  - 扫描模块 `application*.yml` / `bootstrap*.yml` 以及 cloud 本地 `_ini/nacos/nacos-config.zip`（`taybct-datasource.yml` 等），识别 `spring.datasource.dynamic.primary`（如 `sqlite3`、`pgsql-db`、`mysql-db`）下的 JDBC `url/username/password`。
  - 配置中的 `ENC(...)` 密文用项目内 `sm4.key` 按框架 SM4/ECB 算法自动解密（找不到 key 可用 `--sm4-key` 指定）；支持 `${user.dir}` 与 `${ENV:default}` 占位符。
  - 支持 PostgreSQL（`pg8000`）、SQLite（标准库 `sqlite3`，`--sqlite-path` 可覆盖文件路径）和 MySQL（需 `pymysql`）。日志与 JSON 中密码已脱敏。
  - `--ds <节点名>` 显式指定数据源节点，`--db-type pg|mysql|sqlite` 优先选对应类型节点；`--host/--port/--database/--schema/--user/--password` 仅在显式传入时覆盖。
  - 若后端 primary 是 `sqlite3`（cloud 默认），表会建在对应的 `.db` 文件中——这样后端启动后直接查这个库就能读到表和测试数据，不会出现“表建在了别的库里导致接口报表不存在”。
- **数据库表代码随业务代码生成并落盘项目**：`gen_backend.py --spec` 会自动把完整建表 SQL（含列/表注释、`precision/scale` 精度、`indexes` 索引）写到后端项目 `<项目根>/sql/business/<spec文件名>_schema.sql`（也可显式传 `--sql-dir <目录> --sql-name <功能名>` 控制，文件名形如 `<sql-name>_schema.sql`）。AI 在生成完业务代码后**必须 `Read` 该 `projectSqlFile` 核对**字段类型、长度、必填、默认值、注释和索引与需求文档一致（如有特殊复合约束或部分索引需求，可补充进该 SQL 或补充迁移脚本），并在交付中给出该 SQL 文件路径。
- `--apply-ddl` 用 `CREATE TABLE IF NOT EXISTS` 幂等建表（不改已有表的列）；`--seed` 插入测试数据：优先用 `--seed-file` 的业务示例，剩余条数按字段备注/枚举/外键智能补齐并自动填 Long 主键与审计字段；**表内已有数据默认跳过**（可加 `--force-seed` 强制追加，需用户同意）。不需要测试数据时不传 `--seed`。
- 也可在 `model.json` 生成后单独重跑建表/种子：`python <skill>/scripts/prepare_database.py --model <model.json> --project-root <后端根> --module <模块路径> --apply-ddl --seed --seed-file <seed.json>`。
- 若 `dbPrepare.ok == false`（`dbPrepare.errors` 非空）：读取具体报错（数据库未启动、密码/密钥不匹配、端口不对等）先修复数据库连接再重跑建表，**不要在业务表没建好的情况下往下跑演示**。
- `--verify` 用 Maven `mvn -B -DskipTests -pl <模块> -am compile`（无 Maven 则 Gradle）编译模块；若首次 `-am` 编译较慢属正常。
- **用户指定生成到非默认模块时**：追加 `--module <用户指定的模块绝对路径>`（已有独立启动类的模块 basePackage 默认取启动类 package；single 非启动 jar 子模块请传 `--module` 与对应的 `--base-package`，或先通过 `module_manager.py ensure --existing-module <路径> --module-key <key>` 配置好 MapperScan）。前端 `modulePath`、权限 `urlPrefix` 与重启目标必须同步指向该模块。

### 方式 B：数据库已有表，直接读表元数据

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold <cloud|single> \
  --tables t_xxx,t_yyy --verify --json
# 同样自动从后端配置读取连接；需要加测试数据时追加 --seed --seed-file <seed.json>
```

### 生成结果处理

- 脚本末尾 JSON 汇总里有：`module`、`basePackage`、`modelJson`、`files`（12×N 个文件）、`ruleCheckPass`、`compileVerified`、`checkReport`、`projectSqlFile`（**项目内正式建表 SQL 代码文件**）、`ddlSql`（缓存目录建表 SQL）、`backupDir`（`--overwrite` 时原有同名文件自动备份目录）、`dbConfig`（脱敏后的数据源信息）与 `dbPrepare`（建表/测试数据结果：`tablesCreated`、`seedInserted`、`seedSkipped`、`errors`）。
- 在交付中告知用户表建在了哪个数据源、各表插入了多少条测试数据。
- **记录 `modelJson` 绝对路径**（下一阶段前端生成直接传 `--model <modelJson>`，保证前端字段/类型与后端完全一致）。
- 若返回 `ruleCheckPass=false`（退出码 1）或编译失败（`compileVerified=false`）：读 `checkReport` 与编译报错，定位修复（参考 `spring-taybct-MybatisX-maker` 的 `references/ai-review.md`）并重新排版检查，修不好先如实报告，不继续往下走。
- 若返回退出码 3（同名文件冲突）：列出冲突文件让用户确认是否覆盖或换个表/类名；确认覆盖后追加 `--overwrite`（脚本会自动把原有同名文件备份到 `backupDir`，AI 必须 `diff` 对照 `backupDir` 把原有手工业务逻辑合并回来）。

## 阶段 3：生成前端基础增删改查（用户未要求纯后端时）

### 第 0 步（必做）：检查前端底座 `AGENT.md` / `AGENTS.md`

只要前端底座存在 `AGENT.md` 或 `AGENTS.md`，就**必须按该文件生成前端代码**，不要先下载/套用旧 FreeMarker 模板。
`gen_frontend.py` 默认 `--agent-mode auto` 会自动从 `--src-dir` 向上到 `--frontend-root`、git 根收集全部 `AGENT.md` / `AGENTS.md`（越内层越具体），无需手工预读也能先跑一次拿到结构化结果；AI 随后必须 `Read` 输出的 `agentRules.primaryPath` 全文与 `agentRules.referencedDocs` 核对定制。

统一命令（两种底座都一样；拆分时逐组循环）：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_frontend.py \
  --frontend-root <前端项目根或 monorepo 根> --base <gx-web-monorepo-template|vue-pure-admin> \
  --model <阶段2的modelJson> --scaffold <cloud|single> \
  --module-path "<g.modulePath>" --src-dir "<monorepo中具体应用src目录，可唯一推断时省略>" \
  --work-dir "<工作目录或 g.workDir>/frontend" \
  [--biz-domain "<业务域目录，拆分时传 g.moduleKey>"] [--btn-prefix "<camel>"] \
  [--controller "<Controller.java 路径，用于对齐 basePath 和自定义接口>"] [--ts-check]
```

参数要点（AGENT 模式与模板模式通用）：

- `--module-path`：cloud 默认 `/module-business`，single 默认 `""`。**按大类拆分时必须显式传该组 `g.modulePath`**（cloud 新模块 `/module-<g.moduleKey>`，single 非 `run` 子模块为 `/module-<g.moduleKey>` 或 `taybct.serve` 前缀，`run` 组才传 `""`）。不同组必须传各自 `--work-dir`。
- `--biz-domain`：仅 `biz-contract` 模式使用，决定 `packages/biz/src/{model,api}/<domain>/` 业务域目录；默认从 `modulePath` 最后一段去掉 `module-` 推导（推不出为 `business`）。多模块拆分时建议显式传 `g.moduleKey`，避免不同大类挤进同一域目录。
- `--btn-prefix`：页面按钮权限前缀，默认各类 `<camel>`（如 `purchaseOrder:add`），**必须与阶段 4 `menu_sql.py --btn-prefix` 一致**（两者默认值一致，显式改任意一边时另一边也要传同样值）。
- `--controller`：传入后会解析类级 `@RequestMapping` 与非标准 CRUD 接口（如 `@PostMapping("audit")`），在 biz api 工厂中生成对应的 `audit` 等方法，并保证 `URL` 与模块外部前缀一致。

`gen_frontend.py` 在 `auto` 下的三种分支与 AI 后续动作：

1. **有 `AGENT.md`/`AGENTS.md` 且识别为 `biz-contract` 架构**（如新版 `gx-web-monorepo-template`：存在 `packages/biz/src` 且规范要求 `@gx-web/biz` model 契约 + api 工厂 + 模型驱动页面）：
   - 返回 `generator: "agent-biz-contract"`、`needAiAuthoring: false`。脚本**不跑旧模板**，直接生成：
     - `packages/biz/src/model/<domain>/<kebab>.ts`：`Entity`（`@ClassName`/`@FieldName`，不继承已遗弃的 `BaseEntity`）、`SearchModel`、`TableModel`、`FormModel`；
     - `packages/biz/src/api/<domain>/<kebab>.ts`：`create<Cls>Api(request)` 工厂（分页为 `POST ${URL}/page`，query 传 `pageNum/pageSize/pageOrder`，body 传 `{<camel>QueryDTO: query}`，与后端 `SqlPageParams + XxxQueryBody` 对齐）；
     - 幂等补齐 `model/index.ts`、`model/<domain>/index.ts`、`api/index.ts`、`api/<domain>/index.ts` 桶导出；
     - `<appSrc>/api/<domain>/<kebab>.ts` 端侧薄壳（`import request` 路径自动沿用底座现有薄壳写法）；
     - `<appSrc>/views/<kebab>/index.vue` 与 `components/add.vue`（`useStateRef`/`useTablePage`/`useToggle`/`useTemplateRef` + `GxSearch`/`GxPaginationTable`/`GxDialog`/`GxForm`，按钮自带 `v-perm`）。
   - **AI 必须**：阅读输出 `agentRules` 与引用文档（若有 `referencedSkills` 如 `gx-conventions` 优先调用该 skill），在阶段 4 按原型补齐查询项、字典（底座 `DICT_META`/`Dict` 组件）与自定义业务按钮；建议加 `--ts-check` 或手动执行 `agentRules.checkCommands`（如 `pnpm web:ts-check`）确保**类型检查全绿**。
   - 菜单组件路径：输出 `menuComponentHints`（如 `purchase-order/index`），阶段 4 `menu_sql.py --component` 直接传它（`--route-name` 传 `<Cls>List`）。
2. **有 `AGENT.md`/`AGENTS.md` 但不是上述 `biz-contract` 范式**（如 `vue-pure-admin` 自定义底座、或自定义 `AGENT.md`）：
   - 默认返回 `generator: "agent-authoring"`、`needAiAuthoring: true`、`files: []`，**脚本刻意不写任何前端文件**，避免生成与底座规范冲突的旧模板代码。
   - **AI 必须**按返回的 `authoringInstructions` 和 `agentRules.files` 完整规范全文亲自编写前端文件（先读 `referencedDocs`、`sampleFiles`，若 `referencedSkills` 非空调用对应 skill；目录与组件风格严格服从 `AGENT.md`），完成后跑 `checkCommands` 校验，并在阶段 4 按真实页面路径传 `--component`。
   - 如确认仍想用旧模板先铺底再人工改，可显式加 `--agent-mode template`（或 `--agent-mode off` 完全忽略 AGENT.md；仅在用户明确同意旧模板与 AGENT.md 冲突风险时使用）。若底座有 `packages/biz` 但规范未写明关键词，可显式加 `--agent-mode biz` 强制走契约生成。
3. **未找到 `AGENT.md` / `AGENTS.md`**：走下方原 FreeMarker 模板流程（`generator` 为默认旧模板流程，文件 5～7 个/表）。

### 未找到 AGENT.md / AGENTS.md 时的默认模板（原逻辑不变）

模板对应关系（自动从 Gitee 下载/缓存，无需手工下载）：

- 底座 `gx-web-monorepo-template` → `VUE3-TS-Template`
  `https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/VUE3-TS-Template`
- 底座 `vue-pure-admin` → `vue-pure-admin-template`
  `https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/vue-pure-admin-template`

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_frontend.py \
  --frontend-root <前端项目根或应用包目录> --base <gx-web-monorepo-template|vue-pure-admin> \
  --model <阶段2的modelJson> --scaffold <cloud|single> \
  [--module-path <网关到业务模块的前缀>] [--src-dir <monorepo中具体src目录>] [--work-dir <独立工作目录>]
```

参数与退出码说明：

- 生成后**必须检查**目标前端 `src/api` 里其它业务模块（如 system）的请求前缀写法：若前端 axios `baseURL` 或代理带 `/api`，或网关自定义了路由前缀（如 `/business`），按实际项目约定调整生成文件里 `api/<camel>/<camel>.ts` 的 `modulePath`（或传对应 `--module-path` 重新生成）。不同大类的表类名若重复会在 `src/views/<camel>`、`src/api/<camel>` 冲突，生成前需在 `spec.json` 中调整表名/类名前缀区分。
- 退出码 4：monorepo 存在多个 `src` 候选 → 用 `--src-dir` 指定用户选择的应用包 `src` 目录后重跑。
- 退出码 3：同名文件冲突 → 经用户确认后加 `--overwrite` 重跑（三种模式通用；脚本会自动备份原文件到 `backupDir`，AI 随后用 diff 把原有定制交互/按钮合并回来；`biz` 模式下桶文件 `index.ts` 只做幂等追加导出并一并备份，不会覆盖已有导出）。
- 默认模板模式已自动完成：跳过 Java `domain.ftl`、修复上游模板断行 import / 未插值 `use$` / `permission` 残留名 / hook API 引用路径不一致，并在项目已装依赖时运行本地 `prettier --write` 格式化生成文件。
- 生成后立即检查输出 `warnings` 列表，并用阅读工具核对生成文件：确认 `useToggle`/`ElMessage` 等是否需补 import、组件 props/事件名是否与项目实际组件库版本匹配。详细参考 `references/templates-and-paths.md` 第 4、7 节。


## 阶段 4：按用户需求编写业务代码（以生成的 CRUD 为风格基准）

严格遵守“先生成基础 CRUD，再基于它写业务代码”的顺序，不要跳过模板直接手写全套。

1. 先阅读刚生成的 `CController.java`、`ICService.java`、`CServiceImpl.java`、`CMapper.xml` 和前端 `index.vue` / `edit.vue`（或 `form.vue` + `hook.tsx`），提取代码风格基准。
2. 打开阶段 0.5 的 `requirement-summary.md`，把 **R 编号业务规则清单（R01、R02…）作为实现 Checklist**，逐条在生成文件基础上修改或新增代码实现，完成一条勾一条并记录对应代码位置：
   - 后端：字段校验（含跨字段/唯一性校验）、自定义查询 SQL（参数用 `#{}` 防注入，过滤下推到 SQL 不捞出全表再过滤）、Service 业务规则/状态流转/事务、Controller 新接口（保持 `/v1/...` 前缀与统一返回结构）、权限注解跟随项目惯例。
   - 前端：查询表单（含原型图上的查询项与区间筛选）、列表列与状态展示、编辑表单项与联动校验、自定义按钮（如原型上的“审核/上下架/导出”按钮）与 API 方法、TS 类型同步。
   - 如果原型图上有额外字段或按钮是基础模板没生成的，务必在此补齐到 `domain`/DTO/前端 `types`/`api`/页面中（后端改 DTO/domain 时注意同步 POI 导入导出 VO 以保持 12 条规则一致）。
3. 验证（小步快跑，改完即验）：
   - 后端编译：`mvn -B -DskipTests -pl <后端模块相对路径> -am compile`（在对应后端根目录执行；或 Gradle 等价命令）。失败则读报错一次性定位修好再编译。
   - 前端类型/构建检查：依赖已装时，在对应前端包目录执行项目的 `typecheck`（或 `pnpm exec vue-tsc --noEmit`）/ lint 检查本次生成文件；把项目其它历史文件报错与本次新增文件报错区分开，本次新增代码引入的报错必须清零。
4. **菜单与接口访问权限配置（必做闭环：`sys_menu` + `sys_permission` + 角色授权）**：
   - 详细模型、路径计算与排障规则见 **`references/menu-and-permission.md`**。核心原则：**菜单可见 ≠ 接口有权限**；必须同时生成 `sys_menu`（+`sys_role_menu`）和 `sys_permission`（`url_perm` + `btn_perm` + `menu_id`），并通过 `sys_role_permission` 给角色授权（`--role-ids`，推荐覆盖 `ADMIN` 或用户指定角色）。
   - 检查目标前端是后端动态菜单路由还是本地静态路由（看 `src/router` 与 `src/api` 中菜单来源）：
     - **本地静态路由**：按项目路由配置格式在对应模块路由文件中登记路由；**接口权限仍须配 `sys_permission`**（除非用户明确说该项目不做接口权限控制）。
     - **动态菜单路由（taybct 默认）**：
       1) **先生成 SQL 代码落盘项目 `sql/business/<camel>_menu.sql` 并审阅**（默认不写库，AI 必须 `Read` 核对 SQL 中的 `url_perm` 路径与授权角色）：
          ```bash
          MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
            --name "<菜单中文名>" --route-path "/<业务路由前缀>/<camel>" \
            --component "<组件路径：AGENT.md biz 模式传 gen_frontend 返回的 menuComponentHints[i]，默认模板模式传 <camel>/index>" \
            --route-name "<页面defineOptions的name>" \
            [--btn-prefix "<与 gen_frontend --btn-prefix 一致的值，默认留空即为 <camel>>"] \
            --icon "ri:menu-line" --scaffold <single|cloud> \
            --url-prefix "<前端实际 modulePath：single 传 ''；cloud 默认模块传 /module-business，拆分模块必须传该组 g.urlPrefix>" \
            --controller "<刚写完业务接口的 Controller.java 绝对路径>" \
            --perm-group "<菜单中文名>" \
            --role-ids "ADMIN" \
            --project-root "<后端项目根>" --out "<工作目录>/menu-preview.sql"
          ```
          - `--controller` 会自动提取基础 CRUD 与你在第 2 步新增的自定义接口（如 `@PostMapping("audit/{id}")`），生成 `POST:<url-prefix><controller-base>/<method-path>` 格式的 `url_perm` 与 `<camel>:xxx` 格式的 `btn_perm`（脚本已做前缀防重复：single 子模块 Controller 映射里已带 `/module-erp` 时，传 `--url-prefix /module-erp` 或 `""` 都会得到正确的 `/module-erp/v1/...`）。**务必传 Controller 文件路径**（多模块拆分时传该表所在分组 `g.moduleDir` 下的 Controller，不同表类名的 `<名称>_menu.sql` 自然不同，必要时也可加 `--sql-name <模块key>_<camel>` 区分），否则只用内置 16 个默认 CRUD 接口。
          - 多模块拆分可选按大类建目录菜单：先 `menu_sql.py --menu-type M --no-perms --name "<大类中文名>" --route-path "<g.routePrefix>" --component "" --route-name "<大类Pascal名>" ...` 创建目录菜单并取其 `id`，再给每个子菜单传 `--parent-id <目录id>` 与 `--route-path "<g.routePrefix>/<camel>"`（也可不建目录，直接用平级 `<g.routePrefix>/<camel>`）。
          - **`--component` 与 `--btn-prefix` 必须与阶段 3 实际生成结果对齐**：AGENT.md `biz` 模式页面在 `views/<kebab>/index.vue`、`defineOptions` 为 `<Cls>List`、按钮默认 `v-perm="['<btnPrefix>:add']"`（`edit`/`del`/`delBatch` 同理），所以 `--component` 传 `menuComponentHints[i]`（如 `purchase-order/index`）、`--route-name` 传 `<Cls>List`、`--btn-prefix` 与阶段 3 相同（默认两者都是 `<camel>`，无需额外传参即一致）；`authoring` 模式传 AI 实际落盘的 `src/views` 相对路径。若 AGENT.md 要求的按钮权限指令不是 `v-perm`，阶段 4 第 2 步按底座规范调整页面指令并确保标识等于 `btn_perm`。
          - `url_perm` 是网关/single 鉴权看到的 `METHOD:路径`（cloud 网关看到的是 `StripPrefix` 之前的 `modulePath + /v1/...`，single 是 `modulePath(空) + /v1/...`），不要写成 StripPrefix 后的内部路径。
       2) **询问用户写库方式**：“由我执行菜单与接口权限 SQL 并刷新权限缓存（写库前经你确认），还是你在后台界面手动添加”。若用户同意 SQL 写库：在上一命令加 `--apply`（自动读后端 `primary` 数据源与 SM4 解密；若菜单已存在会复用原菜单并只幂等补权限）。若用户选界面手动添加，给出菜单参数（组件路径 `<camel>/index`、路由 path/name）和需要添加的接口权限清单（脚本输出的 `meta.permissions`）。
       3) **刷新 Redis 权限缓存（SQL 写库后必做）**：直接 SQL 写库不会自动刷新鉴权缓存 `CacheConstants.Perm.URL`。写库执行时传 `--gateway-url "http://127.0.0.1:<网关或后端端口>" --refresh-token "<有效JWT>"` 自动调用 `POST /system/v1/rolePerm/iniConfig`；未提供 token 时，AI 在已登录的前端浏览器页面用 `fetch('/api/system/v1/rolePerm/iniConfig', {method:'POST', headers:{Authorization:'Bearer '+token}})` 调用（或引导用户在角色管理重新保存一次权限），并让用户重新登录或 Ctrl+F5 拉取新菜单路由。**未完成缓存刷新不得声称接口权限已生效。**
       4) **前端按钮权限（按需）**：若前端按钮需按权限标识控制显示，在按钮上加项目对应的权限指令/组件并绑定生成的 `btn_perm`（如 `book:add`）；基础模板默认不强制加，保持与现有页面风格一致。

## 后续需求变更：同步修改表结构、数据与业务代码

> 适用触发语：“再加个 xx 字段”“把 xx 字段改成 yy / 改下长度精度”“状态枚举调一下，把历史数据刷过来”“去掉旧字段”“需求文档更新了，按新版同步改表和代码”。
> 详细规则与数据刷写格式见 **`references/schema-evolution.md`**。严禁用 DROP 表重建、清空表重插种子的方式应付表结构变更。

1. **合并需求与规格、确认每张表的归属模块**：读上一轮的 `spec.json`、`seed.json`、`requirement-summary.md`，合并用户最新文字/文档/原型图，更新完整 `spec.json`（写全目标表全部字段；改名加 `renamedFrom`、必填默认值加 `defaultValue`、decimal 写 `precision/scale`）、`seed.json` 与 `requirement-summary.md`（新增/修订 R 编号规则与表变更点）。检查后端与前端仓库都在 `feat/...` 功能分支（若被切回了主干则按阶段 1 重新建分支）。
   - **模块归属原则（严禁跨模块搬表）**：**已有表的字段/约束/数据规则变更必须回到该表当前所在的模块**处理（`migrate_schema.py --module <原模块路径>`、`gen_backend.py --module <原模块路径>`，前端 `--module-path` 与权限 `--url-prefix` 沿用该模块原值）。若不确定表在哪个模块，先在后端根 `Grep` 该表的 `@TableName("t_xxx")` 定位 `moduleDir`。
   - **后续新增全新大类**：只对本次新表走阶段 0.5 第 5 步 → `module_manager.py split`（`module-plan.json` 只放本次要处理的新表，别把已存在的老表重复放进去全量 `--overwrite`）；**给已有模块加新表**：在该组 `module-plan.json` 中写 `"existingModule": "<已有模块路径或标识>"`，`module_manager` 直接复用不新建、不改端口。
2. **准备数据规则（仅当存量数据需要刷写/口径变化时）**：在工作目录写 `data-rules.json`（如旧状态 `2` 改新状态 `3`、`set` 字典值批量更新、纯 `UPDATE` SQL 等，格式见 `schema-evolution.md` 第 4 节）。
3. **dry-run 只读预览（必做）**：
   ```bash
   MSYS_NO_PATHCONV=1 python <skill>/scripts/migrate_schema.py \
     --spec <最新 spec.json> \
     --project-root <后端项目根> --module <目标模块绝对路径> --scaffold <cloud|single> \
     --data-rules <data-rules.json> \
     --seed-file <最新 seed.json> --sync-seed --seed-keys "t_xxx:<业务匹配列>" \
     --name <变更英文名如 book_publisher> --work-dir <工作目录>/mig \
     [--ds <数据源节点>] [--sqlite-path <实际SQLite文件>]
   ```
   - 不加 `--apply` 时只读连接后端 `primary` 数据源算 diff，**不改数据库、不写项目目录**，预览 SQL 写到 `<work-dir>/migration-preview/V...sql`。
   - 读预览输出 JSON：`addedColumns` / `renamedColumns` / `alteredColumns` / `backfilledRows` / `dataRules[].affectedRows`（预估影响行数），并 `Read` 预览 SQL。
   - 重点看保护项：`riskyChangesSkipped`（缩容/跨类型被拦截）与 `extraColumnsKept`（spec 未收录的多余列默认不删）。若确需删列或高风险变更，先向用户说明并征得同意后，在执行时追加 `--drop-columns t_xxx.col`（或 `all`）与/或 `--allow-type-change`。
4. **执行迁移并落盘迁移/回滚 SQL**（数据表变更本身与常规演示种子/回填随 `--apply` 执行；遇到上述需确认的高风险项先拿到用户明确同意）：
   - 在上一步命令末尾加 `--apply` 重跑。
   - 成功后 SQL 写入 `<后端根>/sql/business/migrations/V<时间戳>__<name>.sql` 与同目录 `_rollback.sql`，同步输出最新模型 `model-after-migrate.json`。检查 `errors` 必须为空。
5. **同步后端代码与项目建表基线 SQL**（在数据库结构已改好之后）：
   ```bash
   MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
     --project-root <后端项目根> --scaffold <cloud|single> --module <目标模块路径> \
     --spec <最新 spec.json> --sql-dir <后端根>/sql/business --sql-name <功能名> \
     --apply-ddl --seed --seed-file <最新 seed.json> \
     --overwrite --verify --json
   ```
   - `--overwrite` 会自动备份原有文件到返回的 `backupDir`（保留手工逻辑）；`projectSqlFile` 会更新为最新表结构基线 SQL。
   - **AI 必须 `diff` 对照 `backupDir` 中的旧 `ServiceImpl`/`Controller`/`Mapper.xml`/`domain` 等**，把阶段 4 写过的自定义接口、业务校验、状态流转和导入导出定制合并回新文件，再跑一次 Maven/Gradle 编译确保通过。
6. **同步前端代码**：用最新的 `modelJson` 运行 `gen_frontend.py ... --overwrite`（同样会自动备份到 `backupDir`），AI 用 diff 把原有的自定义查询项、按钮、弹窗交互和权限点合并回新生成的页面/`hook`/`api`/`types`，并补齐原型上新加的字段控件与查询条件；跑类型检查清零本次错误。
7. **同步接口权限**：后续需求在 Controller 新增了接口（如 `@PostMapping("audit")`）或修改了接口路径时，用合并后的最新 `Controller.java` 重跑阶段 4 的 `menu_sql.py`（带上 `--controller` 与 `--role-ids`；只追加少量接口可用 `--perms-only --no-default-crud --extra-perms ...`），更新项目 `sql/business/<名称>_menu.sql` 并在用户同意后 `--apply` 写库、触发 `iniConfig` 刷新 Redis 权限缓存。
8. **重启与回归验收**：按阶段 5 运行 `restart_services.py`、按阶段 6 刷新/打开浏览器，重点验证**改名/新增字段能正常新增、编辑、查询**，`data-rules` 刷过的历史状态在页面上展示正确，且新接口对授权角色不报 403，然后按阶段 7 汇报迁移项、影响行数、备份表名、权限同步结果与代码合并结果。

## 阶段 5：重启前后端服务

前后端代码都生成并编译通过后执行（脚本自动处理各场景差异）：

```bash
# 同时重启后端与前端（推荐）
python <skill>/scripts/restart_services.py \
  --backend-root <后端项目根> \
  --frontend-root <前端项目根或应用包目录>

# 仅后端（纯后端需求时）
python <skill>/scripts/restart_services.py --backend-root <后端项目根> --only-backend

# 仅前端（只改了前端代码时）
python <skill>/scripts/restart_services.py --backend-root <后端项目根> --only-frontend \
  --frontend-root <前端项目根>
```

cloud 重启涉及非默认业务模块时，必须给后端重启加上目标模块参数：单模块用 `--module-dir <该业务模块绝对路径>`（也可加 `--module-port`），**多模块拆分用 `--module-dirs <目录1,目录2,...>`（直接按 `module_manager.py split` 输出的 `restartCommandArgs` 传参，如 `restart_services.py --backend-root <后端根> --module-dirs "..." [--restart-gateway] --frontend-root <前端根>`）**。`--module-dir` 也支持逗号分隔多个路径。single 无论新建多少 jar 子模块都**不要**传 `--module-dir`（重启唯一 `run` 进程即可加载全部子模块）。
- **网关重启规则（cloud 路由/OpenAPI 改动后必做）**：本次模块检查只要新增/修改了网关 `routes` 或 `knife4j` 配置（`gatewayChanged=true`，`restartCommandArgs` 会自动包含 `--restart-gateway`），重启时必须给 `restart_services.py` 传 `--restart-gateway`：脚本会在目标业务模块全部就绪后重新构建网关 jar、停旧网关并启动新网关等待端口就绪，否则新路由和 OpenAPI 文档分组不会生效。若网关配置未改动（`gatewayChanged=false`），不加该参数保持网关稳定运行。

脚本行为（务必了解，便于排障与向用户解释）：

- **cloud 后端**（`restart_cloud_backend`）：
  - **不会**调用 `taybct.py run --modules business`（因为 `taybct.py` 只注册了 gateway/auth/module-system/admin-websocket 4 个键，且会停掉 `run.json` 里全部进程）。
  - 先构建本次全部目标业务模块（多个 Maven 目标合并为一条 `mvn -B -DskipTests -pl modA,modB -am package`）——**若构建失败，保留所有旧进程不动并报错返回**。
  - 检查并确保 **gateway（9102）、auth（9000）、system 即 module-system（8101）、websocket 即 admin-websocket（8003）** 4 个必要服务在线，缺哪个自动拉起哪个。
  - 只精准停止并重启本次目标模块列表内的 java 进程（按目标 jar/模块目录名/精确服务名/目标端口匹配，各目标端口需互不相同），逐个等待端口就绪后合并更新 `.taybct/run.json`（**保留其它未参与本次重启的业务模块进程记录**），最后复核 4 个必要服务端口仍全部在线。
  - 注意：业务模块启动依赖 Nacos 配置与数据库；若新模块端口超时就绪失败，读返回的 `error`（含 `logs/run/<模块名>.log` 末尾）定位（常见为 Nacos 连接、数据库表未建、Dubbo/qos 端口冲突）并一次性修复后重跑。
- **single 后端**：只有一个服务，优先执行 `python taybct.py run`（自动停旧、全量构建、解包并以正确 JVM 参数启动 `run` 模块），等待就绪。
- **前端**：只有一个 dev 服务。用 `spring-taybct-init` 的 `frontend_info.py`（找不到时内置轻量探测）获取包管理器、`dev_command`、预期端口；缺 `node_modules` 时先执行 `install`；优先停止本技能此前启动记录的前端进程，再后台启动 dev server 并从日志解析实际访问 URL（如 Vite 端口顺延）。若返回 `candidates`，询问用户选择具体前端应用包后把 `--frontend-root` 指向该子包重跑。

检查结果 JSON（完整 JSON 也会写到 `~/.workbuddy/.cache/spring-taybct-code-maker/last-restart-result.json`）：只有 `ok == true` 且 `backend.ok == true`（以及有前端时 `frontend.ok == true`）才算重启成功；任何失败都要如实展示失败阶段与日志末尾，先修再继续。

## 阶段 6：打开/刷新浏览器让用户预览成果

后端与前端都重启成功后，立即为用户打开或刷新浏览器：

1. **组装预览地址**：
   - 前端首页：`frontend.url`（如 `http://127.0.0.1:<port>/`）。
   - 目标功能直达页：若菜单路由已配置完成（新插入菜单后用户重新登录或强制刷新路由缓存生效），拼接目标路由 URL（**先确认前端 router 是 hash 还是 history 模式**，看 `src/router` 的 `createWebHashHistory` / `createWebHistory`：hash 模式用 `<url>#/...`，history 模式用 `<url>/...`）。
   - 纯后端无前端演示页时：给后端 Swagger/接口文档入口（cloud 网关 `http://localhost:9102/doc.html`，single `http://localhost:9102/doc.html`，以项目实际为准）或直接调用接口验证返回结果。
2. **打开或刷新**（按当前会话可用能力选择）：
   - 会话已有浏览器自动化工具（如 `agent-browser` / `browser-use`）且已打开项目页面：用浏览器工具导航到预览 URL 或执行刷新（`reload`）；若需要登录，用用户提供的账号（`spring-taybct-init` 默认已把 `sys_user` 密码重置为 `123456`，登录名通常是 `admin`，以 init 交付为准）登录后查看页面并截图检查页面是否正常渲染（无白屏/报错/接口 404 或 500）。
   - 无浏览器自动化工具时：用 `present_files` 传入 `http://127.0.0.1:<port>/...` URL 在内置预览面板打开；同时在 Windows 上可用 `cmd /c start "" "<URL>"`（macOS `open <URL>`，Linux `xdg-open <URL>`）帮用户在默认系统浏览器打开。若浏览器原本已开着同一地址，提示用户按 Ctrl+F5 强刷或重新登录以拉取新菜单路由。
3. **验证接口真实可用（强烈建议）**：在条件具备（有 token/浏览器工具）时确认新 CRUD 的列表接口 `/v1/<camel>/page` 经网关/后端返回成功（无 404/500）。若因未登录/未配菜单无法进入页面，如实告诉用户卡在哪一步、如何操作即可看到。

## 阶段 7：交付总结（简洁清单）

按以下要点向用户汇报（不要冗长堆代码）：

- **生成范围与模块划分**：表/实体清单（表名 → 类名）、前端底座与 `src` 路径、本地分支名（各仓库分别列出）；需求来源文件清单。**若做了按大类拆分，用一张简表列出模块划分结果**：大类名称 → 新建还是复用 → 模块目录/`moduleKey` → `serviceName`/`artifactId` → `basePackage` → 本地端口（single 共用 9102）→ 前端 `modulePath` / 权限 `urlPrefix` → 包含的表清单。
- **数据库与测试数据**：实际建表所用的数据源（`dsName` / 类型 / 库名或 SQLite 文件路径）、新建表数量、`--seed` 每张表实际插入的测试数据条数（跳过或失败的表说明原因）、**项目内建表 SQL 代码路径 `projectSqlFile`（如 `sql/business/xxx_schema.sql`）**与种子 JSON 路径。
- **后续需求演进变更（如有）**：增量迁移 SQL 与回滚 SQL 路径（`sql/business/migrations/V...`）、新增/改名/修改/删除列清单、存量数据刷写条数与 `data-rules` 结果、测试数据 upsert 更新/插入条数、自动备份表名（`<tbl>_bak_*` / `<tbl>_old_*`）与代码 `backupDir` 合并说明、未执行的受保护风险项及原因。
- **文件与业务逻辑**：
  - 基础 CRUD 数量（后端每表 12 个文件、前端 gx 每表 5 个 / pure 每表 7 个文件）。
  - **R 编号业务规则完成对照**（逐条列出 R01… 已完成并落在哪个类/方法；未实现项必须如实说明原因，不得隐瞒）。
  - **菜单与接口权限配置结果**：`<名称>_menu.sql` 路径、`sys_menu` 是否已写入/用户界面配置、`sys_permission` 配置的接口权限条数（含自定义接口数）与 `url_perm` 前缀、授权角色（`sys_role_permission` 写给了哪些角色）、Redis 权限缓存 `iniConfig` 刷新是否成功（未刷新须明确提示）。
- **检查与编译结果**：12 条规则检查 PASS 情况、后端模块编译结果、前端类型检查/Prettier 结果、已知限制或人工待办（如字段业务含义微调）。
- **服务重启结果**：cloud 本次重启的全部业务模块（逐个列出模块名、端口与 PID）与未受影响保留运行的其它业务模块、4 个必要服务（gateway/auth/system/websocket）在线确认；single `run` 状态；前端 dev 端口与 PID。
- **预览方式**：前端地址（及直达路由 URL）、后端接口路径前缀、登录账号提示（首次登录后建议改密码）；菜单未配好时明确给出添加方法（组件路径 `<camel>/index`）。
- **停止方式**：
  - 后端：`python taybct.py run --stop`（注意：cloud 下该命令会停止 `run.json` 中记录的全部本 CLI 管理的 java 进程；若只想停 business 可结束对应 PID）。
  - 前端：结束本技能启动的 dev 进程（PID 已在交付中列出，或重跑重启脚本会自动先停旧的）。
  - 不要主动停止用户的 Docker 中间件。

## 故障速查

| 现象 | 处理 |
|---|---|
| 未找到 `spring-taybct-MybatisX-maker` | 让用户安装该技能，或传 `--maker-skill <路径>`；从 Gitee `taybct-skills` 仓库 `skills/spring-taybct-MybatisX-maker` 获取 |
| 后端模板未通过 12 条规则校验 | 属正常自动回退场景：`gen_backend.py` 自动改用 Gitee `main` 官方固化模板缓存，不修改项目模板；若下载失败检查网络/代理后重试 |
| 目标模块冲突退出码 3 | 向用户展示 `conflicts` 列表，确认覆盖才加 `--overwrite`（先备份已有文件） |
| 前端多 `src` 候选退出码 4 | 用 `AskUserQuestion` 把 `candidates` 展示给用户选，加 `--src-dir` 重跑 |
| URL 路径被拦截为盘符路径 | Windows Git Bash 触发了 MSYS 路径转换；在命令前加 `MSYS_NO_PATHCONV=1` 重跑 |
| 生成后接口 404 | ① 后端 Controller 是否在启动类扫描范围内（single 新建非启动 jar 子模块需靠 mica-auto / `AutoConfiguration.imports` 注册且 `RunApplication` `@MapperScan` 覆盖 `<basePackage>.mapper`，用 `module_manager.py ensure` 补齐并确认 `run` 已重编译重启）；② cloud 网关路由前缀是否正确（前端 `modulePath` 与新模块 `spring.application.name=module-<key>` 或网关 `Path=/module-<key>/**` route 匹配，Nacos 服务列表里新服务是否已注册上线）；③ 对应模块服务是否重启生效；④ 权限拦截（菜单权限未授权当前角色） |
| cloud 前端请求打到了 `module-business` 或新模块接口 403 | `gen_frontend.py` 漏传 `--module-path "<g.modulePath>"` 导致默认成 `/module-business`；或 `menu_sql.py` 漏传 `--url-prefix "<g.urlPrefix>"` 导致 `url_perm` 写成了 `/module-business/...`。按该组 `modulePath`/`urlPrefix` 重跑修正并刷新 Redis 权限缓存 |
| cloud 网关配置已写入但仍 404 / knife4j 聚合文档无新模块分组 | 路由与 `knife4j.gateway` 配置在网关启动时加载。确认网关 `application.yml` 已含该模块 `Path=<外部前缀>/**` 路由与 `service-config` 分组，然后用 `restart_services.py ... --restart-gateway` 重启网关（`module-splitting` 执行清单 `restartCommandArgs` 已自动带上） |
| `gen_frontend.py` 返回 `generator: "agent-authoring"`、`files: []` | 不是失败：底座有 `AGENT.md`/`AGENTS.md` 且规范不是内置 `biz-contract` 范式，脚本为避免生成违反底座规范的模板代码刻意未写文件。按输出 `agentRules.files` 全文与 `referencedDocs` 亲手编写前端代码，跑 `checkCommands` 后配菜单即可 |
| single 非 `run` 子模块接口 404（但 `run` 下接口正常） | `module-system` 同级子模块必须配 `application-taybct.yml` 的 `taybct.serve.<serveKey>.context-path`，且 Controller 类级 `@RequestMapping` 带同一前缀。检查 `modulePath`/`urlPrefix`/`url_perm` 是否统一取 `externalPrefix`（如 `/module-erp`），并确认重启的是含该子模块依赖的 `run` 进程 |
| 各拆分模块的建表 SQL 或 `model.json` 互相覆盖 | 手动循环时漏传了每组独立的 `--work-dir` 或 `--sql-name`。严格按 `module-execution-plan.json` 每组的 `workDir`、`sqlName`、`specFile` 传参 |
| 页面打开但左侧没菜单 | 正常：`sys_menu` 未插入菜单/未给当前角色授权（`sys_role_menu`），或前端缓存了旧路由。按阶段 4 配菜单并重新登录/强刷 |
| 页面有菜单但接口报 403（或新增接口 403） | ① `sys_permission` 插了 `url_perm` 但没在 `sys_role_permission` 给当前角色授权（`allow-when-no-match` 默认 true，一旦配了规则未授权非 ROOT 角色就 403）→ 用 `menu_sql.py --apply --role-ids ADMIN...` 补授权；② `url_perm` 路径前缀不对（cloud 应带前端 `modulePath` 网关前缀如 `/module-business`，不是 StripPrefix 后的 `/v1/...`）；③ SQL 写库后未调用 `/system/v1/rolePerm/iniConfig` 刷新 Redis 权限缓存 |
| 按钮权限标识（btn_perm）在前端不生效 | 检查 `sys_permission.btn_perm` 是否非空、是否通过 `sys_role_permission` 授权给了当前角色、是否刷新了权限缓存并重新登录；确认前端按钮指令用的标识与 `btn_perm` 一致 |
| cloud 重启业务模块失败但 4 个基础服务正常 | 脚本设计上只动目标模块列表、不动未参与的业务模块；读返回日志定位（常见为 Nacos 连接、数据库表未建、Dubbo/qos 端口冲突）修复后重跑 `restart_services.py`（多模块记得带 `--module-dirs`） |
| Word `.doc` / Excel `.xls` 提取失败 | 本机需装 Word/WPS/Excel（COM 转换）或 LibreOffice；若失败提示用户另存为 `.docx`/`.xlsx` 或直接贴文字 |
| 扫描 PDF 无文字层 | 脚本会自动回退 WinRT 渲染整页 PNG 到 `allImagesForVision`；AI 必须用 `ViewImage` 逐页查看这些图片（或加 `--pdf-mode pages` 强制每页出图） |
| 接口报“表不存在”或查不到测试数据 | 核对建表用的数据源是否等于后端运行时 `primary`（常见于把表建到了 PG 但后端 primary 是 `sqlite3`）；用 `--ds` / `--sqlite-path` 对准后端配置后重跑 `prepare_database.py` |
| 后端配置数据库密码是 `ENC(...)` 但解密失败 | 确认 `sm4.key` 位置，用 `--sm4-key <路径>` 指定，或直接 `--password` 传数据库真实密码（不必写进项目文件） |
| 测试数据未插入但表已建好 | 非空表默认跳过种子（`dbPrepare.seedSkipped`）；如需重新填充示例数据，经用户同意后加 `--force-seed`；更新已有演示数据用 `migrate_schema.py --sync-seed` |
| 后续需求改了字段但接口报“列不存在” | 只重跑了 `gen_backend.py`（`--apply-ddl` 只 `CREATE TABLE IF NOT EXISTS` 不改已有列）。按“后续需求变更”章节先跑 `migrate_schema.py --apply` 改表再重启 |
| 字段改名后旧数据变空/多出一列 | 在 `spec.json` 里漏了 `"renamedFrom": "旧列名"`。未执行迁移时补上 `renamedFrom` 重跑 dry-run；已执行时利用自动备份表 `<tbl>_bak_*` 或改名前数据 `UPDATE` 回填 |
| 迁移预览有 `riskyChangesSkipped` 或 `extraColumnsKept` | 属安全保护：缩容/跨类型默认跳过、多余列默认不删。确实需要变更时，征得用户同意后加 `--allow-type-change` / `--drop-columns t_xxx.col` 再 `--apply` |
| `--overwrite` 后自己写的业务方法不见了 | 不要回滚数据库；打开返回 JSON 的 `backupDir` 找到覆盖前的旧文件，`diff` 把自定义方法与逻辑合并回新文件后重新编译 |

## 脚本与参考文档

| 路径 | 用途 |
|---|---|
| `scripts/extract_requirements.py` | 多格式需求提取（Word/Excel/PDF/图片/txt/目录 → UTF-8 Markdown + CSV + 待视觉识读图片清单），内置 COM 老格式转换与 WinRT PDF 扫描页渲染回退 |
| `scripts/db_config.py` | 后端数据源配置自动发现（dynamic primary / Nacos zip / yml）、纯 Python SM4 解密 `ENC(...)` 与 PG/SQLite/MySQL 统一执行器 |
| `scripts/prepare_database.py` | 按后端数据库配置执行幂等建表并插入业务测试数据（支持 `--seed-file` 业务样例合并、枚举/外键智能生成与非空表跳过保护） |
| `scripts/migrate_schema.py` | 后续需求表结构与数据增量迁移：对比最新 `spec.json` 与真实库列，加列/改名保数据/改类型必填回填/授权删列前备份/SQLite 安全重建 + `data-rules.json` 刷数据 + `--sync-seed` 测试数据 upsert + 输出迁移与回滚 SQL（默认 dry-run，`--apply` 执行） |
| `scripts/module_manager.py` | 业务模块盘点、复用与按大类拆分（`list` / `ensure` / `split`）：cloud 以项目 `module-business` 为模板克隆新建微服务模块（分配唯一端口组、注册 Maven/Gradle）并检查网关 `routes` 路由与 `knife4j.service-config` OpenAPI 配置及 Nacos `gateway.yml` 覆盖；single 在 `module-system` 同级的 `modules` 目录新建子模块（命名跟随兄弟 `module-system`、挂载 `run` 依赖、补齐 `@MapperScan`、不复制 `bootstrap.yml`）并检查 `application-taybct.yml` 的 `taybct.serve.*.context-path` 前缀；`split` 输出各组独立 `specFile`/`seedFile`/`workDir`/`sqlName`/`modulePath`/`urlPrefix` 及含 `--restart-gateway` 判定的 `restartCommandArgs` |
| `scripts/gen_backend.py` | 后端 CRUD 生成主控：`--tables` 读库或 `--spec` 需求规格 → 建表 SQL 落盘项目 + `--apply-ddl` 建表 + `--seed` 测试数据 → FreeMarker 渲染 → 前缀同步（cloud 检查网关路由/OpenAPI 并回填 `modulePath`；single 非 run 子模块自动读/建 `taybct.serve` 前缀并写入 Controller 类级 `@RequestMapping`）→ 阿里排版 → 12 条规则检查（非启动子模块自动写 `AutoConfiguration.imports`）→ 覆盖保护 → 可选编译 |
| `scripts/spec_to_model.py` | 需求 JSON 表结构 → `model.json` 与幂等建表 DDL（自动补审计字段，支持 decimal `precision/scale`、`indexes` 索引、`renamedFrom`/`defaultValue` 元数据与 `column_ddl_type` 统一类型映射） |
| `scripts/resolve_templates.py` | 本地/缓存/Gitee 模板解析与下载缓存（支持 `--ref` 指定分支/tag） |
| `scripts/gen_frontend.py` | 前端 CRUD 生成：默认优先检测底座 `AGENT.md`/`AGENTS.md`（`--agent-mode auto`：biz 契约架构自动生成契约分层代码，其它自定义规范转 `needAiAuthoring` 输出完整规则由 AI 编写；`off`/`template` 忽略规范文件）；无规范文件时按底座选 `VUE3-TS-Template` 或 `vue-pure-admin-template` 走 FreeMarker，自动修复已知模板缺陷、注入 `modulePath`、Prettier 格式化、`--ts-check` 类型检查、覆盖保护（`--overwrite` 自动备份 `backupDir`） |
| `scripts/agent_rules.py` / `scripts/gen_frontend_biz.py` | 前端底座 `AGENT.md`/`AGENTS.md` 查找与规则上下文提取（引用文档、关联 skill、类型检查命令、架构档案判定），以及 `biz-contract` 契约代码生成器（biz model/api 工厂/桶导出幂等更新/端侧薄壳/模型驱动页面/Controller 自定义接口对齐） |
| `scripts/java/RenderFrontend.java` | 前端 ftl 的 FreeMarker 渲染器（依赖 maker 的 FreeMarker jar 缓存与 `ModelData`） |
| `scripts/restart_services.py` | 精准重启：cloud 保 4 个必要服务只重启本次指定目标模块（`--module-dir` 或 `--module-dirs` 多模块批量构建与精准启停、保留 `run.json` 中其它业务模块进程并精确匹配不误停），可选 `--restart-gateway`（网关路由/OpenAPI 配置变更后重新打包并重启网关）；single 重启 `run`；前端重启唯一 dev 服务并解析实际 URL |
| `references/module-splitting.md` | 业务模块定位（business 放通用小需求）与大需求按标题/语义归类规范、复用 vs 新建决策、cloud/single 新建模块原理、`module-plan.json` 与逐模块生成/权限/重启命令及演进归属 |
| `scripts/menu_sql.py` | 生成幂等菜单 + 接口权限 SQL：`sys_menu`/`sys_role_menu` + `sys_permission`（`url_perm`/`btn_perm`/`menu_id`）+ `sys_role_permission`（+可选 `sys_permission_group`）；支持 `--controller` 扫描全部接口（含自定义接口）、写项目 `sql/business/<名称>_menu.sql`、`--apply` 读后端配置写库与调用 `iniConfig` 刷新 Redis（默认只生成 SQL） |
| `references/menu-and-permission.md` | 框架原生菜单与接口权限模型（`sys_menu`/`sys_permission`/`sys_role_permission`）、`url_perm` 网关/single 路径计算、`allow-when-no-match` 403 陷阱、`iniConfig` 缓存刷新与排障 |
| `references/templates-and-paths.md` | 模板 URL、后端/前端文件落点表、端口与网关路由、`modulePath` 取值、菜单与预览说明 |
| `references/business-customization.md` | 按用户需求扩展 CRUD 的后端/前端风格规范、自检表、编译与类型检查命令、Git 分支规约 |
| `references/requirement-inputs.md` | 多格式需求输入提取与视觉识读规范、spec.json / seed.json / 含 R 编号规则的 requirement-summary.md 模板 |
| `references/database-and-seed.md` | 后端数据源配置自动发现（含 primary 对齐、Nacos zip、SM4 ENC 解密）、自动建表与测试数据规则及排障 |
| `references/schema-evolution.md` | 后续需求同步修改表结构/存量数据/测试数据与前后端代码合并完整规范、`renamedFrom`/`defaultValue`/`indexes` 写法、`data-rules.json` 格式与各方言注意事项 |
