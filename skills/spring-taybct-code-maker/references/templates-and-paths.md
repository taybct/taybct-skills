# 模板来源、落盘路径、端口与已知模板特性

本文件供生成代码或排查模板问题时按需查阅。

## 1. 官方模板来源（Gitee `spring-taybct-cloud` `main` 分支）

| 用途 | 目录名 | URL |
|---|---|---|
| 后端 CRUD | `Controller-Service-Mapper-MP3` | https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3 |
| 前端 `gx-web-monorepo-template` | `VUE3-TS-Template` | https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/VUE3-TS-Template |
| 前端 `vue-pure-admin` | `vue-pure-admin-template` | https://gitee.com/taybct/spring-taybct-cloud/tree/main/spring-taybct-common/src/main/resources/MyBatisX/templates/vue-pure-admin-template |

本地缓存位置：`~/.workbuddy/.cache/spring-taybct-code-maker/templates/<ref>/<模板名>/`。

- **后端模板选择顺序**（`resolve_templates.py`）：
  1. 从目标模块向上查找 `spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3`；若存在且通过 `spring-taybct-MybatisX-maker` 的 `check_template.py`（12 条规则固化标记）校验，直接用项目内模板。
  2. 否则下载/复用 Gitee `main` 官方固化模板缓存（**不修改用户项目里的模板文件**），并用 `--templates` 传给生成流水线。
- **前端模板选择**：始终按底座选择 `VUE3-TS-Template` 或 `vue-pure-admin-template` 的缓存模板（不修改项目内模板）。

## 2. 后端产物与默认落点（每张表 12 个文件）

设基础包 `B`、表类名 `C`（默认去掉 `t_` 前缀转大驼峰）：

| 文件 | 相对模块路径 |
|---|---|
| `C.java` | `src/main/java/<B>/domain/` |
| `CController.java` | `.../controller/` |
| `ICService.java` | `.../service/` |
| `CServiceImpl.java` | `.../service/impl/` |
| `CMapper.java` | `.../mapper/` |
| `CMapper.xml` | `src/main/resources/mapper/` |
| `CAddDTO.java` / `CUpdateDTO.java` | `.../dto/add/` / `.../dto/update/` |
| `CQueryDTO.java` / `CQueryBody.java` | `.../dto/query/dto/` / `.../dto/query/body/` |
| `CImpDTO.java` / `CExpVO.java` | `.../poi/imp/` / `.../poi/exp/` |

默认模块与基础包（**仅通用/单一主题小需求默认落这里；大需求按业务大类复用或新建模块见 `references/module-splitting.md`**）：

- **cloud**：`spring-taybct-modules/spring-taybct-module-business`（目录名带模块前缀时自动 glob `*-modules/*-module-business`）。
  - 启动类 `io.github.taybct.module.business.BusinessApplication`，基础包默认 `io.github.taybct.module.business`。
  - `@MapperScan({"io.github.taybct.**.mapper"})`；`spring.application.name = module-business`。
  - 本地开发端口 `8106`（`application-dev.yml` 中 `server.port: 8106`），Dubbo 协议端口 `28106`（多实例并行时注意 Dubbo 端口冲突）。
  - Controller 默认路由：`/v1/<类名小驼峰>`（如 `/v1/book`）。
  - **新建业务模块（如 `module-erp`）**：由 `module_manager.py` 以 `module-business` 为模板克隆，基础包形如 `<父包>.module.erp`，`spring.application.name = module-erp`，端口按模板规律自动分配唯一组，前端 `modulePath` 与权限 `urlPrefix` 均为 `/module-erp`。
- **single**：默认启动模块 `run/`；按大类拆分时新建**非启动 jar 子模块**（放 `modules/` 或 `<前缀>-modules/` 下，由 `run` 依赖加载，非独立进程）。
  - `run` 启动类 `io.github.taybct.single.RunApplication`，基础包默认 `io.github.taybct.single`（或子包）。
  - `run` 直写代码时 `gen_backend.py` 强制检查 `basePackage` 在 `RunApplication` 的 `@SpringBootApplication` 默认扫描包内；非启动 jar 子模块走 `mica-auto` + `AutoConfiguration.imports` 装配（`gen_backend.py` 会自动写入并检查 `RunApplication` 的 `@MapperScan` 覆盖 `<basePackage>.mapper`）。
  - 所有 single 模块共享访问端口默认 `9102`（`context-path: /`），Controller 同样走 `/v1/<类名小驼峰>`。

## 3. 前端产物与落盘布局（相对 `src/`）

**跳过 `domain.ftl`**：两套前端模板的 `domain.ftl` 都是 Java 实体代码（MyBatisX 插件要求 `domain` 配置始终生成），前端只渲染非 `domain` 模板。

### `gx-web-monorepo-template` → `VUE3-TS-Template`（每表 5 个文件）

| 模板 | 落盘（相对 `src/`） |
|---|---|
| `types.ftl` | `types/<camel>-types.d.ts`（声明全局 namespace `<Cls>Type`，含 `Page/Total/Get/Add/Update` 等类型） |
| `api.ftl` | `api/<camel>/<camel>.ts`（默认导出 `<Cls>Api`，基于 `@base-lib/hooks/core/useAxios`） |
| `selectionExport.ftl` | `views/<camel>/selectionExport.vue` |
| `edit.ftl` | `views/<camel>/edit.vue`（暴露 `initUpdateForm`，模板引用 `@/api/<camel>/<camel>`） |
| `index.ftl` | `views/<camel>/index.vue`（Element Plus 风格，`usePageTable`/`useForm`/`useTableSelection`） |

### `vue-pure-admin` → `vue-pure-admin-template`（每表 7 个文件）

| 模板 | 落盘（相对 `src/`） |
|---|---|
| `types.d.ftl` | `types/<camel>-types.d.ts`（全局 namespace `<Cls>Type`，含 `Domain/AddDTO/UpdateDTO/QueryDTO/QueryBody`） |
| `api.ftl` | `api/<camel>/<camel>.ts`（基于 `@/hooks/core/useAxios`） |
| `form.ftl` | `views/<camel>/form.vue`（弹窗表单，校验引用 `./utils/rule`） |
| `index.ftl` | `views/<camel>/index.vue`（`pure-table` 列表页，组合 `use<Cls>()` hook） |
| `hook.ftl` | `views/<camel>/utils/hook.tsx`（`export function use<Cls>()`，含分页、查询、新增/编辑弹窗、导入导出） |
| `rule.ftl` | `views/<camel>/utils/rule.ts`（表单校验规则） |
| `types.ftl` | `views/<camel>/utils/types.ts`（`EditFormDTO` 等局部类型） |

## 4. 已修复的上游模板缺陷（脚本自动处理 + AI 仍需复核的点）

实测 Gitee `main` 前端模板存在以下已知问题，`gen_frontend.py` 已做确定性修复：

1. `VUE3-TS-Template/index.ftl` 的 import 被换行拆碎：`import Xxx\n\n Api\n from\n '@/api/'` → 已修复为 `import XxxApi from '@/api/<camel>/<camel>'`。
2. `vue-pure-admin-template/index.ftl` 的 `import {use$ { tableClass.shortClassName } }` 未插值 → 已修复为 `import { useXxx } from "./utils/hook";`。
3. `vue-pure-admin-template/index.ftl` 残留 `name: "permission"` → 已改为 `name: "<Cls>List"`。
4. `vue-pure-admin-template/hook.ftl` 导入 `@/api/<camel>` 与落盘 `api/<camel>/<camel>.ts` 不一致 → 已统一为 `@/api/<camel>/<camel>`。
5. `modulePath`：`api.ftl` 默认是空字符串或 `"/"`，`gen_frontend.py` 统一替换为 `--module-path`：
   - cloud 默认 `/module-business`（网关 `application.yml` 有 `/module-business/**` 显式路由 StripPrefix=1；部分模块有自定义外部前缀如 `/system`）。**按大类拆分或指定非 business 模块时，必须传 `module_manager.py split` 输出的 `g.modulePath`**（取自网关真实路由 `Path` 外部前缀，如 `/module-erp`），不要依赖默认 `/module-business`。
   - single 默认空字符串（`run` 模块请求 `/v1/<camel>/...` 代理到 `9102`）；**新建或复用带 `taybct.serve` 前缀的非 `run` 子模块时必须传 `g.modulePath`**（如 `/module-erp`，与 Controller 映射前缀一致）。
   - **注意**：若网关 `application.yml` 或 Nacos 自定义了业务路由前缀（例如 `/business/**`），或前端 axios `baseURL` 已带 `/api`（网关有 `/api/**` RewritePath 转发），要核对现有 `src/api` 其它模块写法，用 `--module-path` 传准确值（例如 `/api/module-business` 或 `/business`），不要盲目依赖默认值。

仍需 AI 在生成后人工复核并处理：

- `VUE3 index.vue` 使用了 `useToggle` / `ElMessage`：检查项目 `auto-imports.d.ts` 或 vite `AutoImport` 配置是否已自动导入；没有则补 `import { useToggle } from '@vueuse/core'` 与 `ElMessage` 引入。
- `selectionExport.vue` 里示例中的 `useState`、类型断言与列宽/字段勾选默认项是否符合项目组件库约定。
- `types.d.ts` 中模板把多数字段类型写成 `string`（ID 防精度丢失设计），日期范围 `_ge/_le` 与后端 `QueryDTO` 字段保持一致即可。
- 若目标前端已装依赖，脚本自动调用项目本地 `node_modules/.bin/prettier` 只格式化本次生成的文件；未装依赖时按 `gen_frontend.py` 的 WARN 提示，可在依赖就绪后补跑。

## 5. 本地环境连接默认值（来自 `spring-taybct-init`）

- PostgreSQL：`host=127.0.0.1`，默认 `port=5432`（若 `init` 自动换过端口，以项目 `.taybct/ports.json` 的 `postgres` 键为准，`gen_backend.py` 自动读取），库名 `taybct`，用户 `postgres`，默认密码 `password`（若用户 `init` 时改过则用用户的，或用环境变量 `DB_PASSWORD` 传入，**密码不要写入项目文件或交付总结**）。
- cloud 4 个必要服务与默认端口：
  | 用户叫法 | `taybct.py` 模块键 | 默认端口 | 目录模式 |
  |---|---|---|---|
  | gateway | `gateway` | 9102 | `*-gateway` |
  | auth | `auth` | 9000 | `*-auth` |
  | system | `module-system` | 8101 | `*-modules/*-module-system` |
  | websocket | `admin-websocket` | 8003 | `*-admin/*-admin-websocket` |
- 为什么 cloud 重启业务模块（含 business 及新建模块）不能直接用 `python taybct.py run --modules business`：
  - `taybct.py` 的 `CLOUD_MODULES` 只注册了上述 4 个键，`business` 或新建模块 key 不在其中，`--modules business` 会报 `未知模块: business`。
  - 且 `taybct.py run` 启动前会调用 `stop_processes` 停掉 `.taybct/run.json` 里记录的所有进程，然后只启动本次指定模块并覆盖 `run.json`。
  - 因此必须用本技能 `scripts/restart_services.py`：先构建目标业务模块（支持 `--module-dir` / `--module-dirs` 多目标）→ 补齐缺失的 4 个必要服务 → 只精准停并重启目标模块 java 进程 → 合并更新 `run.json`（保留其它业务模块进程记录）→ 复核 4 个必要服务端口在线。
  - single 只有 `run` 一个后端服务，用 `python taybct.py run` 重启最稳妥（它会正确处理 single 的 tools 解包与 `SINGLE_JVM_FLAGS`）。

## 6. 菜单、接口权限与浏览器预览

taybct 管理后台菜单和动态路由由数据库 `sys_menu` 驱动，而接口访问权限由 **`sys_permission`（`url_perm`/`btn_perm`）+ `sys_role_permission`（角色授权）** 驱动。只生成 `src/views/<camel>/index.vue` 文件**不会自动出现左侧菜单**，只配菜单也**不等于接口已授权**。详细模型与 `url_perm` 计算规则见 **`references/menu-and-permission.md`**。

1. **SQL 脚本（默认生成到项目 `sql/business/`，用户同意后才 `--apply` 写库）**：用 `scripts/menu_sql.py` 同时生成幂等的 `sys_menu`（按 `route_path` 去重，可选 `--parent-id` 指定父菜单、`--role-ids` 写 `sys_role_menu`）与 `sys_permission`（自动关联菜单 `menu_id`，`url_perm` 按 `--controller` 扫描全部接口生成 `METHOD:<url-prefix>/v1/<camel>/...`，`btn_perm` 生成 `<camel>:xxx`）以及 `sys_role_permission` 角色授权。用户同意 `--apply` 写库后还须触发 `POST /system/v1/rolePerm/iniConfig` 刷新 Redis 权限缓存，并让用户重新登录或 Ctrl+F5 刷新浏览器（拉取新动态路由）。
2. **界面手动配置（无需改库）**：若用户选择界面手动添加：
   - 登录后台 → 系统管理 → 菜单管理，新增菜单：组件路径（`component`）`<camel>/index`、路由地址 `route_path`（如 `/business/book`）、路由名称 `route_name` 与页面 `defineOptions({ name })` 一致（如 `BookList`）。
   - 在该菜单下添加接口权限（`url_perm` 填 `METHOD:外部请求路径`，如 `POST:/module-business/v1/book/page`；按钮权限 `btn_perm` 如 `book:add`），或在「权限管理」添加后关联到该菜单。
   - 给当前角色同时授权**菜单**（`sys_role_menu`）与**权限**（`sys_role_permission`，后台角色权限弹窗保存时会自动刷新 Redis 权限缓存），再重新登录/刷新浏览器。
3. **直接预览**：若项目允许访问静态路由或临时路由，可用浏览器工具直接打开前端 `http://127.0.0.1:<port>/` 并导航到目标页面；无路由时如实说明“页面已生成但需先配菜单路由才能通过 URL 访问”，不要谎称已看到业务页面。

---

## 7. 前端底座 `AGENT.md` / `AGENTS.md` 优先规则（目录与产物映射）

### 7.1 检测范围与优先级

- 识别文件名：`AGENT.md`、`AGENTS.md`（同时兼容 `agent.md` / `Agents.md` 等大小写变体）。
- 查找目录（由外到内收集、去重，内层规范冲突时覆盖外层）：
  1. 前端项目所属 git 根目录；
  2. 含 `pnpm-workspace.yaml` 或 `packages/biz` 的 monorepo 祖先目录；
  3. `--frontend-root`；
  4. `--src-dir` 到前端根之间的各级应用包目录；
  5. 显式 `--agent-md <路径>` 传入的文件（找不到时脚本直接报错退出，不静默忽略）。
- 优先级：**`AGENT.md` / `AGENTS.md` > 默认 FreeMarker 模板（`VUE3-TS-Template` / `vue-pure-admin-template`）**。
  原因：新版前端底座规范可能已把 model/api 收敛到契约包（如 `packages/biz`），禁止页面层自建裸 `request` 或 `types` 文件；若继续跑旧模板往 `src/types`、`src/api/<camel>/<camel>.ts` 塞文件就会直接违背底座架构。
- 开关（`gen_frontend.py --agent-mode`）：
  - `auto`（默认）：有规范文件时，按识别出的架构档案自动选择 `biz` 或 `authoring`；无规范文件走旧 FreeMarker。
  - `biz`：强制使用 biz 契约生成器（适用于 `packages/biz` 已存在、但规范文字未命中关键词的场景）。
  - `authoring`：强制只输出规范上下文，不写前端文件，交给 AI 编写。
  - `off` / `template`：完全忽略 `AGENT.md` / `AGENTS.md`，强制走旧 FreeMarker 模板。

### 7.2 架构档案 `profile` 判定规则（`agent_rules.py`）

- `profile = "biz-contract"`（`auto` 下走确定性生成器）需同时满足：
  1. monorepo 下存在 `packages/biz/package.json` 与 `packages/biz/src/`（monorepo 根取 git 根、`--frontend-root` 或其祖先中满足该结构者）；
  2. 收集到的规范文本包含 gx-web 契约架构特征（如 `@gx-web/biz`、`GxPaginationTable`、`generateFormItems`、`api 工厂` + `create` 等关键词）。
- 其余含 `AGENT.md` / `AGENTS.md` 的情况 `profile = "custom"`，`auto` 下进入 `authoring`（AI 主导编写模式）。

### 7.3 `biz-contract` 模式产物清单与约定

设：
- `monorepoRoot` = `packages/biz` 所在仓库根；
- `domain` = `--biz-domain`（默认取 `modulePath` 末段去掉 `module-` 前缀，如 `/module-erp` → `erp`；推不出为 `business`）；
- `fileStem` = 类名转 kebab-case（如 `PurchaseOrder` → `purchase-order`）；
- `viewDir` = `to_kebab(Cls)`（如 `views/purchase-order/`，按底座“文件/目录 kebab-case”约定命名，与 `index.vue` 组合后 `--component` 传 `purchase-order/index`）；
- `btnPrefix` = `--btn-prefix`（默认 `<camel>`，如 `purchaseOrder`）。

产物文件（相对各自根目录）：

| 文件 | 内容约定 |
| --- | --- |
| `packages/biz/src/model/<domain>/<fileStem>.ts` | `<Cls>Entity`（`@ClassName('<remark>')`、字段 `@FieldName('<字段注释>')`，**不继承**已遗弃的 `BaseEntity`/`BaseModel`）、`<Cls>SearchModel`（字段全可选，排除审计列）、`<Cls>TableModel extends <Cls>Entity`（补 `createUser/createTime/updateTime`）、`<Cls>FormModel`（`id?: string` + 全部非审计业务字段可选） |
| `packages/biz/src/api/<domain>/<fileStem>.ts` | `export const create<Cls>Api = (request: ApiRequest) => ({...})`；`URL` 取模块外部前缀（见 7.4）；标准方法 `page/list/detail/add/update/remove/batchRemove`；传入 `--controller` 时额外生成 Controller 非标准 CRUD 的自定义方法 |
| `packages/biz/src/model/index.ts` 与 `model/<domain>/index.ts` | 幂等追加 `export * from './<domain>'` / `export * from './<fileStem>'`（已存在则不动，不重复追加） |
| `packages/biz/src/api/index.ts` 与 `api/<domain>/index.ts` | 同上，幂等追加导出 |
| `<appSrc>/api/<domain>/<fileStem>.ts` | 端侧薄壳：`import { create<Cls>Api } from '@gx-web/biz'` + `import request from '<requestImport>'`（`requestImport` 自动从现有 `src/api` 薄壳扫描，默认 `@/plugins/axios`）+ `export const <Cls>Api = create<Cls>Api(request)` |
| `<appSrc>/views/<viewDir>/index.vue` | `<script setup lang="ts">` + `defineOptions({ name: '<Cls>List' })`；`useStateRef(() => getModelFromJson(<Cls>SearchModel, {}))`、`generateFormItems`、`generateTableColumns`、`useTablePage`、`useTableSelection`、`useTemplateRef`；`GxSearch` + `GxPaginationTable`；按钮 `v-perm="['<btnPrefix>:add']"` / `delBatch` / `edit` / `del` |
| `<appSrc>/views/<viewDir>/components/add.vue` | `GxDialog` + `GxForm` + `generateFormItems`；`useToggle` 管理 `visible`/`loading`；`init`/`initEdit` 通过 `defineExpose` 暴露；`date-time`/`date` 控件、数值字段 `ElInputNumber` 插槽、长文本 `textarea`、非空字段 `FormRules` |

接口契约细节（与 `spring-taybct` 官方 `controller.ftl` 严格对齐）：
- 分页 `POST ${URL}/page`：分页参数（`pageNum`、`pageSize`、`pageOrder`）放在 query `params`；业务查询条件放在 JSON body 的 `{ <camel>QueryDTO: query }` 下（对应后端 `XxxQueryBody` 的内部字段 `<camel>QueryDTO`），与 `SqlPageParams` 的形参绑定方式一致。
- 新增 `POST URL`（body `FormModel`）、编辑 `PUT URL`（body `FormModel` 含 `id`）、详情 `GET URL/${id}`、删除 `DELETE URL/${id}`、批量删除 `DELETE URL/batch`（body 为 `string[]` 对应 `@RequestBody Set<Long>`）。
- 类型映射：`id` 与 `Long` → `string`（框架 `ToStringSerializer` 序列化为字符串，避免雪花 ID 精度丢失）；`Integer`/`BigDecimal`/`Double`/`Float` → `number`；`LocalDate`/`LocalDateTime` → `string`；`Boolean` → `boolean`。

### 7.4 `URL`（api 工厂里的 `const URL`）计算规则

- 不传 `--controller`：`URL = <modulePath 去尾斜杠>/v1/<camel>`（如 `modulePath=/module-erp` → `/module-erp/v1/purchaseOrder`；single `run` `modulePath=""` → `/v1/book`）。
- 传 `--controller` 时先解析类级 `@RequestMapping basePath`：
  - 若 `basePath` 已带 `modulePath` 前缀（single 子模块 Controller 已注入 `/module-erp/v1/...`），直接用 `basePath`，避免重复拼接；
  - 否则拼接 `<modulePath> + basePath`（如 `/module-business` + `/v1/book` → `/module-business/v1/book`）。

### 7.5 `authoring` 模式输出与 AI 编写要求

`authoring` 模式返回退出码 0、`ok: true`、`needAiAuthoring: true`、`files: []`、`generator: "agent-authoring"`，并额外输出：
- `agentRules.files[]`：所有收集到的 `AGENT.md`/`AGENTS.md` 完整原文与路径；
- `agentRules.referencedDocs`：规范里用反引号引用且在本机真实存在的文档绝对路径（如 `CONTEXT.md`、`docs/architecture.md`），以及 `mentionedOnlyDocs`（规范提及但本地不存在的路径，可能为可选文档）；
- `agentRules.referencedSkills`：规范中提及需配合使用的 skill 名称（如 `gx-conventions`），AI 应优先通过 Skill 机制加载阅读；
- `agentRules.checkCommands`：从规范与 `package.json` 提取的类型检查命令（如 `pnpm web:ts-check`）；
- `agentRules.sampleFiles` / `requestImport`：底座现有 model/api/页面薄壳样板路径与 `request` import 路径；
- `modulePath`、`tables[].suggestedApiUrl`、`controllerEndpoints`、`modelJson`（脚本已写入 `--work-dir/model.json` 供直接读取）、`menuSqlAlignment`。

AI 必须基于这些上下文亲手编写前端文件，然后执行 `checkCommands` 确认类型检查全绿，最后按真实落盘页面路径调用 `menu_sql.py`。

### 7.6 菜单与按钮权限对齐（AGENT 模式）

- `menu_sql.py --component`：传 `gen_frontend.py` 返回的 `menuComponentHints[i]`（如 `purchase-order/index`，不带 `views/` 前缀与 `.vue` 扩展名）；`authoring` 模式传 AI 实际生成的 `src/views` 相对无扩展路径。
- `menu_sql.py --route-name`：与页面 `defineOptions({ name })` 保持一致（`biz` 模式默认 `<Cls>List`）。
- `btn_perm` 与页面按钮指令：`biz` 模式默认用 `v-perm="['<btnPrefix>:<action>']"`（底座 `v-perm` 接收字符串数组匹配 `permissionStore` 的 `btnPerm` 权限键）。默认 `btnPrefix` 为 `<camel>`，与 `menu_sql.py` 默认 `btn_perm`（`<camel>:add`、`edit`、`del`、`delBatch` 等）完全一致。如果 `AGENT.md` 指定了其它权限指令或编码风格，阶段 4 编写时同步修改页面指令与 `--btn-prefix`/`--extra-perms`。
- 覆盖保护：`biz` 模式下已存在且内容不同的目标文件未加 `--overwrite` 会整体中止并返回退出码 3（不会半写文件）；加 `--overwrite` 会把被覆盖文件和被改动的桶文件一并备份到 `backupDir`。内容完全相同的文件视为幂等跳过。

