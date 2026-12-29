---
name: spring-taybct-code-maker
description: spring-taybct 项目的组合代码生成与演示闭环技能（衔接 spring-taybct-init 之后使用）：AI 接收用户业务需求，先按官方 MyBatisX ftl 模板（Controller-Service-Mapper-MP3 生成后端基础增删改查；按前端底座选 VUE3-TS-Template 或 vue-pure-admin-template 生成前端基础增删改查），以生成的 CRUD 为代码风格基准再编写用户要求的业务逻辑，然后重启前后端服务并打开/刷新浏览器预览。后端 cloud 默认生成到 module-business（用户指定其它模块则从用户）、single 默认生成到 run 启动模块；cloud 重启时确保 gateway、auth、system（module-system）、websocket（admin-websocket）4 个必要服务在线，只重启 business 业务模块。当用户说“在 taybct 项目里生成业务代码/功能并跑起来”“生成增删改查页面并演示”“根据需求写后端和前端代码”“用 spring-taybct-code-maker”“/spring-taybct-code-maker”“接着 spring-taybct-init 初始化好的项目做功能”时使用。不适用于全新项目初始化（先用 spring-taybct-init）或单独的纯后端 MyBatisX 规则排版流水线（用 spring-taybct-MybatisX-maker）。
agent_created: true
---

# Spring-Taybct 业务代码生成与运行演示（code-maker）

本技能承接 `spring-taybct-init` 初始化并启动的项目，完成一条完整闭环：

**确认环境与需求 →（分支保护）→ 生成后端基础 CRUD → 生成前端基础 CRUD → 按用户需求编写业务代码并编译/检查 → 重启前后端服务 → 打开/刷新浏览器交付预览。**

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
     - `gx-web-monorepo-template`（**默认选中，放在第一位**，标注“默认”）→ 使用 `VUE3-TS-Template`
     - `vue-pure-admin`（第二项）→ 使用 `vue-pure-admin-template`
     用户已在对话中明确指定底座时直接采用，不再重复询问。用户不需要前端时确认“仅后端”。
2. **落点默认规则（不得擅自偏离）**：
   - 后端底座 `cloud`：**所有 AI 生成的后端代码默认放 `module-business` 业务模块**（`spring-taybct-modules/*-module-business`）；只有用户明确提出“放到 xxx 模块”时才用 `--module` 放到用户指定模块，并用 `--module-dir` 同步给重启脚本。
   - 后端底座 `single`：默认直接生成到启动模块 `run` 下（`--module <项目根>/run`），且 `basePackage` 必须在 `RunApplication` 包或子包内（脚本已强制检查组件扫描）。
3. **先建本地分支再改项目文件**：向 git 仓库项目写入任何生成代码或业务代码前，先按 `references/business-customization.md` 第 3 节确认并新建本地分支（如 `feat/<功能名>`），不得在 `main`/`cloud`/`single`/`dev` 等主干/开发分支上直接写入。遵守用户全局规约：cloud 基线分支 `cloud`、single 基线分支 `single`（若本地只有 `main` 等其它分支，从当前 HEAD 建分支并说明）。**不自动 git commit / push**，除非用户明确要求（提交推送前先合并远端对应基线最新代码并确认无冲突）。
4. **覆盖保护**：`gen_backend.py` 与 `gen_frontend.py` 发现目标同名文件已存在时会中止并返回退出码 3 与冲突列表。向用户展示受影响文件、征得明确同意后，才加 `--overwrite` 重跑；**已有手工修改的文件禁止未经确认直接覆盖**。推荐先用 `--dry-run` 预览。
5. **数据库与密码安全**：
   - 建表只用 `CREATE TABLE IF NOT EXISTS`（`--apply-ddl`），绝不自动 DROP/TRUNCATE 已有表或删除数据。
   - 数据库密码优先从 `.taybct/ports.json`、环境变量 `DB_PASSWORD` 或 `spring-taybct-init` 默认本地开发值获取；密码不写入项目源码文件、不回显到交付总结。
   - `sys_menu` 菜单 SQL（`menu_sql.py`）只生成 SQL，**执行写库前必须征得用户同意**；也可引导用户在菜单管理界面配置。
6. **生成后 AI 复核不可跳过**：ftl 模板生成的是基础骨架，脚本已修复已知断行 import 等缺陷并做 Prettier 格式化，但 AI 仍须阅读生成结果并按需求改好业务代码、确认 import/路由/类型无误、确认编译或类型检查结果；不得把“脚本退出码 0”等同于“演示可用”。
7. **重启与预览如实报告**：后端重启必须等端口/进程就绪，前端 dev 服务必须确认端口可访问；浏览器打开或刷新后要说明实际访问的 URL、账号与是否需要登录/配菜单。未验证通过不得说“演示已跑通”。
8. **保持服务运行**：演示完成后保持后端服务与前端 dev 服务运行，交付停止方式；不要擅自停掉中间件（Docker）或用户其它进程。禁止强杀非本项目的 java/node 进程（`restart_services.py` 已限定只处理目标模块与跟踪过的前端进程）。

## 阶段 0：需求与路径确认（使用 AskUserQuestion 等提问工具）

整理并向用户确认（已给出的直接采用）：

1. **业务需求**：要做什么功能？包含哪些表/字段/校验规则/特殊业务逻辑（如状态流转、导出、联动查询）？
   - 若用户只描述了业务功能没有给表名 → 由 AI 设计表名（`t_` 前缀 snake_case）与字段规格 JSON（`--spec` 模式），给 AI 建好表结构（`--apply-ddl` 创建表，幂等不删表）。
   - 若表已在数据库存在且需直接读取真实表结构 → 用 `--tables t_xxx` 模式从库中读元数据生成。
2. **后端信息**：
   - 后端代码位置（后端项目根目录，含 `taybct.py` / `pom.xml` / `spec/`）。用户刚跑完 `spring-taybct-init` 时优先从当前会话上下文或最近创建的项目路径获取并确认。
   - 底座 `cloud` 还是 `single`。
   - 目标后端模块：cloud 默认 `module-business`（除非用户指定其它模块）；single 默认 `run`。
3. **前端信息**：
   - 前端代码位置（前端根目录或 monorepo 根目录）。不知道就问用户。
   - 前端底座：`gx-web-monorepo-template`（默认第一项）或 `vue-pure-admin`。纯后端需求时跳过前端并说明。
   - 若前端是 monorepo 且含多个应用包，`gen_frontend.py` 无法唯一确定 `src` 时返回退出码 4 和 `candidates`，把候选路径给用户选择后传 `--src-dir`。
4. **环境探测（只读）**：确认项目已 `init` 且中间件/基础服务运行正常（`docker ps`、`.taybct/run.json`、端口 9102 是否在线）；若还没初始化或未启动，先引导用户用 `spring-taybct-init` 完成初始化。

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

执行：

```bash
# cloud（默认 module-business）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold cloud \
  --spec <spec.json 路径> --apply-ddl --verify --json

# single（默认 run 启动模块）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold single \
  --spec <spec.json 路径> --apply-ddl --verify --json
```

- `--apply-ddl` 会先用 `CREATE TABLE IF NOT EXISTS` 建表再生成代码，保证演示时接口有真实表可查（默认连接 `.taybct/ports.json` 对应的本地 PG `taybct` 库、`postgres`/`password`；密码不一致时用环境变量 `DB_PASSWORD=<密码>` 传入，或用 `--password` 指定；MySQL 传 `--db-type mysql`）。
- `--verify` 用 Maven `mvn -B -DskipTests -pl <模块> -am compile`（无 Maven 则 Gradle）编译模块；若首次 `-am` 编译较慢属正常。
- **用户指定生成到非默认模块时**：追加 `--module <用户指定的模块绝对路径>`（basePackage 默认取该模块启动类 package，也可用 `--base-package` 显式指定，必须能通过启动类包扫描检查）。

### 方式 B：数据库已有表，直接读表元数据

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold <cloud|single> \
  --tables t_xxx,t_yyy --verify --json
# 数据库密码非默认时：DB_PASSWORD=xxx python ... 或追加 --password <密码>
```

### 生成结果处理

- 脚本末尾 JSON 汇总里有：`module`、`basePackage`、`modelJson`、`files`（12×N 个文件）、`ruleCheckPass`、`compileVerified`、`checkReport`、`ddlSql`（建表 SQL，交付给用户查看）。
- **记录 `modelJson` 绝对路径**（下一阶段前端生成直接传 `--model <modelJson>`，保证前端字段/类型与后端完全一致）。
- 若返回 `ruleCheckPass=false`（退出码 1）或编译失败（`compileVerified=false`）：读 `checkReport` 与编译报错，定位修复（参考 `spring-taybct-MybatisX-maker` 的 `references/ai-review.md`）并重新排版检查，修不好先如实报告，不继续往下走。
- 若返回退出码 3（同名文件冲突）：列出冲突文件让用户确认是否覆盖或换个表/类名；确认覆盖后追加 `--overwrite`（模块原有同名类被覆盖时，AI 在覆盖前先备份原文件到缓存目录以便 diff 合并手工逻辑）。

## 阶段 3：生成前端基础增删改查（用户未要求纯后端时）

模板对应关系（自动从 Gitee 下载/缓存，无需手工下载）：

- 底座 `gx-web-monorepo-template` → `VUE3-TS-Template`
  `https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/VUE3-TS-Template`
- 底座 `vue-pure-admin` → `vue-pure-admin-template`
  `https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/vue-pure-admin-template`

执行：

```bash
# gx-web-monorepo-template（默认底座）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_frontend.py \
  --frontend-root <前端项目根或应用包目录> --base gx-web-monorepo-template \
  --model <阶段2的modelJson> --scaffold <cloud|single> \
  [--module-path <网关到业务模块的前缀>] [--src-dir <monorepo中具体src目录>]

# vue-pure-admin
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_frontend.py \
  --frontend-root <前端项目根或应用包目录> --base vue-pure-admin \
  --model <阶段2的modelJson> --scaffold <cloud|single> \
  [--module-path <网关到业务模块的前缀>]
```

参数与退出码说明：

- `--module-path`：cloud 默认 `/module-business`（走网关 discovery locator 按服务名 `module-business` 路由），single 默认 `""`（空字符串）。生成后**必须检查**目标前端 `src/api` 里其它业务模块（如 system）的请求前缀写法：若前端 axios `baseURL` 或代理带 `/api`，或网关自定义了路由前缀（如 `/business`），按实际项目约定调整生成文件里 `api/<camel>/<camel>.ts` 的 `modulePath`（或传对应 `--module-path` 重新生成）。
- 退出码 4：monorepo 存在多个 `src` 候选 → 用 `--src-dir` 指定用户选择的应用包 `src` 目录后重跑。
- 退出码 3：同名文件冲突 → 经用户确认后加 `--overwrite` 重跑（覆盖前对已有同名文件先备份到缓存目录）。
- 已自动完成：跳过 Java `domain.ftl`、修复上游模板断行 import / 未插值 `use$` / `permission` 残留名 / hook API 引用路径不一致，并在项目已装依赖时运行本地 `prettier --write` 格式化生成文件。
- 生成后立即检查输出 `warnings` 列表，并用阅读工具核对生成文件（特别是 `index.vue`、`edit.vue`/`form.vue`、`hook.tsx`、`api.ts`、`types.d.ts`）：确认 `useToggle`/`ElMessage` 等是否需补 import、组件 props/事件名是否与项目实际组件库版本匹配。详细参考 `references/templates-and-paths.md` 第 4 节。

## 阶段 4：按用户需求编写业务代码（以生成的 CRUD 为风格基准）

严格遵守“先生成基础 CRUD，再基于它写业务代码”的顺序，不要跳过模板直接手写全套。

1. 先阅读刚生成的 `CController.java`、`ICService.java`、`CServiceImpl.java`、`CMapper.xml` 和前端 `index.vue` / `edit.vue`（或 `form.vue` + `hook.tsx`），提取代码风格基准。
2. 在生成文件基础上修改或新增文件实现需求（具体规则与自检表见 `references/business-customization.md`）：
   - 后端：字段校验、自定义查询 SQL（参数用 `#{}` 防注入）、Service 业务规则与事务、Controller 新接口（保持 `/v1/...` 前缀与统一返回结构）、权限注解跟随项目惯例。
   - 前端：查询表单、列表列、编辑表单项、自定义按钮与 API 方法、TS 类型同步。
3. 验证（小步快跑，改完即验）：
   - 后端编译：`mvn -B -DskipTests -pl <后端模块相对路径> -am compile`（在对应后端根目录执行；或 Gradle 等价命令）。失败则读报错一次性定位修好再编译。
   - 前端类型/构建检查：依赖已装时，在对应前端包目录执行项目的 `typecheck`（或 `pnpm exec vue-tsc --noEmit`）/ lint 检查本次生成文件；把项目其它历史文件报错与本次新增文件报错区分开，本次新增代码引入的报错必须清零。
4. 菜单与访问路径准备（为了让浏览器能看到页面）：
   - 检查目标前端是后端动态菜单路由还是本地静态路由（看 `src/router` 与 `src/api` 中菜单来源）：
     - 动态菜单路由：向用户说明需要新增菜单（组件路径 `<camel>/index`），询问“由我生成菜单 SQL 并执行（执行前经你确认）还是你在界面手动添加”。若用户同意 SQL 方式：
       ```bash
       MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
         --name "<菜单中文名>" --route-path "/<业务路由前缀>/<camel>" \
         --component "<camel>/index" --route-name "<页面defineOptions的name>" \
         [--parent-id <父菜单id>] [--role-id <角色id>] --out <临时目录>/menu.sql
       ```
       经用户确认后用数据库客户端/pg8000 执行 `<临时目录>/menu.sql`（绝不未经同意直接写库）。
     - 本地静态路由：按项目路由配置文件的格式在合适模块路由文件中登记（同样保持项目风格，不破坏其它路由）。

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

cloud 重启非默认业务模块时，给后端重启加上 `--module-dir <该业务模块绝对路径>`（也可加 `--module-port`）。

脚本行为（务必了解，便于排障与向用户解释）：

- **cloud 后端**（`restart_cloud_backend`）：
  - **不会**调用 `taybct.py run --modules business`（因为 `taybct.py` 不支持 `business` 参数且会停掉 `run.json` 里全部进程）。
  - 先单独构建目标业务模块（默认 `*-module-business`）——**若构建失败，保留旧进程不动并报错返回**。
  - 检查并确保 **gateway（9102）、auth（9000）、system 即 module-system（8101）、websocket 即 admin-websocket（8003）** 4 个必要服务在线，缺哪个自动拉起哪个。
  - 只停止并重启 business 模块的 java 进程（端口默认读 `application-dev.yml` 的 8106，也可 `--module-port` 指定），等待端口就绪后合并更新 `.taybct/run.json`，最后复核 4 个必要服务端口仍全部在线。
  - 注意：business 启动依赖 Nacos 配置与数据库；若 business 端口 8106 超时就绪失败，读返回的 `error`（含 `logs/run/<模块名>.log` 末尾）定位并一次性修复后重跑。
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

- **生成范围**：表/实体清单（表名 → 类名）、后端模块路径与基础包、前端底座与 `src` 路径、本地分支名（各仓库分别列出）。
- **文件与业务逻辑**：
  - 基础 CRUD 数量（后端每表 12 个文件、前端 gx 每表 5 个 / pure 每表 7 个文件）。
  - 额外编写的业务功能点、建表 DDL 文件位置、菜单 SQL 是否已执行。
- **检查与编译结果**：12 条规则检查 PASS 情况、后端模块编译结果、前端类型检查/Prettier 结果、已知限制或人工待办（如字段业务含义微调）。
- **服务重启结果**：cloud 业务模块端口与 PID、4 个必要服务（gateway/auth/system/websocket）在线确认；single `run` 状态；前端 dev 端口与 PID。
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
| 生成后接口 404 | ① 后端 Controller 是否在启动类包扫描范围内；② cloud 网关路由前缀是否正确（前端 `modulePath` 与服务名/网关 route 匹配）；③ 服务是否重启生效；④ 权限拦截（菜单权限未授权当前角色） |
| 页面打开但左侧没菜单 | 正常：`sys_menu` 未插入菜单/未给当前角色授权，或前端缓存了旧路由。按阶段 4 配菜单并重新登录/强刷 |
| cloud 重启 business 失败但 4 个基础服务正常 | 脚本设计上只动 business；读返回日志定位（常见为 Nacos 连接、数据库表未建、Dubbo 端口 28106 冲突）修复后重跑 `restart_services.py` |

## 脚本与参考文档

| 路径 | 用途 |
|---|---|
| `scripts/gen_backend.py` | 后端 CRUD 生成主控：`--tables` 读库或 `--spec` 需求规格 + `--apply-ddl` 建表 → FreeMarker 渲染 → 阿里排版 → 12 条规则检查 → 覆盖保护 → 可选编译 |
| `scripts/spec_to_model.py` | 需求 JSON 表结构 → `model.json` 与幂等建表 DDL（自动补审计字段） |
| `scripts/resolve_templates.py` | 本地/缓存/Gitee 模板解析与下载缓存（支持 `--ref` 指定分支/tag） |
| `scripts/gen_frontend.py` | 前端 CRUD 生成：按底座选 `VUE3-TS-Template` 或 `vue-pure-admin-template`，跳过 Java domain.ftl，自动修复已知模板缺陷、注入 `modulePath`、Prettier 格式化、覆盖保护 |
| `scripts/java/RenderFrontend.java` | 前端 ftl 的 FreeMarker 渲染器（依赖 maker 的 FreeMarker jar 缓存与 `ModelData`） |
| `scripts/restart_services.py` | 精准重启：cloud 保 4 个必要服务只重启 business（同步维护 `run.json`）；single 重启 `run`；前端重启唯一 dev 服务并解析实际 URL |
| `scripts/menu_sql.py` | 生成幂等 `sys_menu`（可选 `sys_role_menu`）菜单 SQL（只生成不自动执行） |
| `references/templates-and-paths.md` | 模板 URL、后端/前端文件落点表、端口与网关路由、`modulePath` 取值、菜单与预览说明 |
| `references/business-customization.md` | 按用户需求扩展 CRUD 的后端/前端风格规范、自检表、编译与类型检查命令、Git 分支规约 |
