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
