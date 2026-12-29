# 菜单与接口访问权限（sys_menu + sys_permission + sys_role_permission）

本文件说明 spring-taybct 原生菜单与接口鉴权模型，以及 `scripts/menu_sql.py` 的正确用法（依据框架源码核实）。

## 1. 为什么不能只插 `sys_menu`

taybct 的“能看到菜单”和“能调用后端接口”是两套数据：

| 表 | 作用 | 关键列与约束 |
|---|---|---|
| `sys_menu` | 左侧菜单与前端动态路由 | `id`、`route_path`、`route_name`、`component`、`menu_type`（M 目录 / C 菜单 / L 外链）、`status`、`hidden`、`is_deleted` |
| `sys_role_menu` | 角色可见菜单关联 | `role_id` + `menu_id`（`menu_sql.py` 默认写 `checked=1`） |
| **`sys_permission`** | **接口访问权限与按钮权限** | `id` 主键、`group_id`（可空，关联 `sys_permission_group.id`）、`name`（权限名，varchar 64，必填）、`menu_id`（关联 `sys_menu.id`，可空）、**`url_perm`**（varchar 128，必填，格式 `METHOD:/path`，如 `POST:/v1/book/page`）、**`btn_perm`**（varchar 64，按钮权限标识，如 `book:add`）。**注意：该表没有 `is_deleted` 列！** |
| `sys_permission_group` | 权限分组 | `id`、`name`（PG 有唯一索引 `uk_permission_group_name`） |
| **`sys_role_permission`** | **角色与接口权限关联** | **`role_id` + `permission_id` 联合主键**（带外键）。只有在这里关联了角色，`url_perm` 和 `btn_perm` 才会授权给该角色 |

**前端按钮权限来源**：`vue-pure-admin/src/router/utils.ts` 中路由 `auths: item.rolePermissions.map(rp => rp.btnPerm)`，即当前角色通过 `sys_role_permission` 关联到的 `sys_permission.btn_perm`。所以按钮权限**不靠** `sys_menu.menu_type='F'`，而靠 **`sys_permission.btn_perm` + `sys_role_permission` 角色授权**（前端按钮若加权限控制可用 `v-auth` / `Auth` 组件配 `book:add` 等标识；基础模板默认未强制加，可保持不强制）。

## 2. `url_perm` 路径匹配规则（最容易写错的地方）

框架 `SingleAuthorizationManager`（single 后端）与 `AuthorizationManager`（cloud 网关）逻辑一致：
- 用 `AntPathMatcher` 匹配 **`请求方法 + ":" + requestURI`**（支持 `{id}` 占位段，如 `DELETE:/v1/book/{id}` 可匹配 `DELETE:/v1/book/123`）。
- **cloud 网关**：Spring Security 的鉴权过滤器链在网关路由 `StripPrefix` **之前**执行，因此网关看到的是 `StripPrefix` 之前的原始路径（浏览器 axios `baseURL=/api` 在本地 vite 代理里会被 rewrite 剥掉 `/api`）：
  - 例：前端 `modulePath = "/module-business"`，Controller 是 `@RequestMapping("/v1/book")` → 网关收到的路径是 `/module-business/v1/book/page` → **`url_perm` 应写 `POST:/module-business/v1/book/page`**（`menu_sql.py --scaffold cloud` 默认 `--url-prefix /module-business`）。
  - **非默认模块（用户指定模块或按大类新建的 `module-erp` 等）必须显式传 `--url-prefix`**（例如 `/module-erp`），**不能依赖 `menu_sql.py` 默认的 `/module-business`**。cloud 的 `url_prefix` 取网关路由真实 `Path` 外部前缀（`module_manager.py` 的 `list`/`ensure`/`split` 会读网关路由回填 `g.urlPrefix`：新模块默认 `/module-<key>`；复用已有模块时可能不是 `/<服务名>`，例如 `module-system` 网关 `Path=/system/**` → 外部前缀为 `/system`）。前端 `gen_frontend.py --module-path` 与这里 `--url-prefix` 始终传同一个 `g.modulePath` / `g.urlPrefix`。
  - 若项目网关自定义了业务路由前缀（如 `/business/**`），前端 `modulePath` 也是 `/business`，则传 `--url-prefix /business` 保持一致。若网关配了 `RewritePath` 导致鉴权看到的是 `/api/...`，按 `AuthorizationManager` 实际看到的 `getURI().getPath()` 传 `--url-prefix`。
- **single 单体**：`server.servlet.context-path` 默认 `/`，此时 Controller 收到什么 URI，`url_perm` 就写什么路径：
  - **放默认启动模块 `run` 的通用代码**：Controller 是 `/v1/book` → **`url_perm` 写 `POST:/v1/book/page`**（`--url-prefix ""` 或默认）。
  - **放在 `modules` 下与 `module-system` 同级的新建/已有非 `run` 业务子模块**：按 `application-taybct.yml` 中 `taybct.serve.<key>.context-path` 请求前缀（框架原生的前缀兼容机制，如 `taybct-system` 配 `/system/`）。脚本对该类子模块默认 `context-path` 为 `"/module-<key>/"`，`gen_backend.py` 会把外部前缀同步写入新 Controller 类级 `@RequestMapping`（如 `/module-erp/v1/book`）。此时前端 `modulePath` 和 `--url-prefix` 都传执行清单的 `g.urlPrefix`（如 `/module-erp`，或直接传 Controller 解析出的完整前缀）。`menu_sql.py` 已实现**前缀防重复拼接**：Controller 的 `base_path` 已包含 `url_prefix` 时不会重复叠加，所以传 `--url-prefix "<g.urlPrefix>"` 或 `""` 都会生成 `POST:/module-erp/v1/book/page` 而不会变成 `/module-erp/module-erp/...`。

### `allow-when-no-match` 与 403 陷阱（红线须知）

- 框架 `secure.allow-when-no-match` 默认是 **`true`**（cloud Nacos `gateway.yml` 也是 `true`）：**没有匹配到任何 `url_perm` 规则的接口，任何已登录用户都能访问**。
- **一旦某个 URL 写进了 `sys_permission` 并刷入 Redis 权限缓存，就只有 `sys_role_permission` 里绑定的角色（以及默认租户 `000000:root`）才能访问，其它非 ROOT 角色会收到 403！**
- 因此配接口权限时**必须同时给需要的角色授权**（`--role-ids`）：推荐传当前需要访问的角色编码或 ID，例如 `"ADMIN"`（编码自动查 `sys_role`）或数字角色 ID（可逗号分隔多个，如 `"ADMIN,1001"`）。脚本会校验角色存在，不存在的角色 ID 自动跳过不触发外键报错。ROOT（默认角色 id=1，编码 ROOT）本身框架放行，不强制绑定。

## 3. Redis 权限缓存刷新（SQL 写库后必做）

- 运行时鉴权读的是 **Redis Hash `CacheConstants.Perm.URL`**（`url_perm -> 角色编码集合`），不是实时查数据库！
- 只有调用 `ISysRolePermissionService.iniConfig()` 才会重建该缓存（框架定时任务 `iniPermissionConfig` 若配置了调度也会跑）。
- 直接 SQL 执行 `sys_permission` / `sys_role_permission` 后，必须触发缓存重建，三选一：
  1. **HTTP 接口触发（推荐）**：调用 `POST /system/v1/rolePerm/iniConfig`（注意：single 的 `taybct-system.context-path=/system/`，cloud 网关 `/system/**` 路由 `StripPrefix=1` 且模块 `context-path=/`，所以 **single 直连后端端口与 cloud 经网关的外部路径都是 `/system/v1/rolePerm/iniConfig`**）。
     - 用 `menu_sql.py` 时传 `--gateway-url http://127.0.0.1:<网关或后端端口> --refresh-token <有效JWT>` 自动调用并验证返回。
     - 或 AI 在已登录的前端浏览器控制台执行：
       `fetch('/api/system/v1/rolePerm/iniConfig', {method:'POST', headers:{Authorization:'Bearer '+<token>}}).then(r=>r.text()).then(console.log)`（token 取当前登录存储中的 Authorization，注意不带重复 `bearer` 前缀）。
     - 若该接口本身已配置了 URL 权限规则，需使用拥有该权限或 ADMIN/ROOT 角色的 token 调用（返回 403 就换 ROOT/ADMIN token 或在后台界面操作）。
  2. **后台界面触发**：登录后台 → 系统管理 → 角色管理/权限管理，给角色重新保存一次权限（`saveBatch` 内部会自动调用 `iniConfig()`）。
  3. **界面手动配置替代 SQL**：若不执行 SQL，也可登录后台在「菜单管理」新增菜单（组件路径 `<camel>/index`），在菜单下添加接口权限（`url_perm`、`btn_perm`）并给角色勾选权限保存（界面保存会自动刷 Redis）。
- 菜单路由生效：插入 `sys_menu` 和 `sys_role_menu` 后，让用户重新登录或 Ctrl+F5 强刷前端拉取最新动态路由。

## 4. `menu_sql.py` 标准用法

### 方式 A：只生成 SQL 文件并审阅（默认，不写数据库）

脚本会把 SQL 同时写入 `<后端项目根>/sql/business/<sql-name>_menu.sql`（作为功能 SQL 产物纳入当前特性分支，不篡改官方 `taybct.sql`）以及 `--out` 指定的文件（可选）：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
  --name "<菜单中文名>" \
  --route-path "/<业务路由前缀>/<camel>" \
  --component "<camel>/index" \
  --route-name "<页面 defineOptions 的 name>" \
  --icon "ri:menu-line" \
  --scaffold <single|cloud> \
  --url-prefix "<前端实际 modulePath：single run 组传 ''；single 非 run 子模块传 g.urlPrefix（如 /module-erp）；cloud 默认模块传 /module-business，非默认/新建模块传网关真实外部前缀>" \
  --controller "<目标模块/src/main/java/.../XxxController.java>" \
  --perm-group "<菜单中文名>" \
  --role-ids "ADMIN" \
  --project-root "<后端项目根>" \
  --out "<工作目录>/menu-preview.sql"
```

- `--controller`：强烈建议传阶段 4 改完业务代码后的 Controller 文件，脚本会解析 `@RequestMapping` + 各方法的 `@GetMapping/@PostMapping/@PutMapping/@DeleteMapping`（含自定义业务接口），并读取 `@Operation(summary)` 或 Javadoc 中文作为权限名后缀。若 Controller 不存在或解析不到接口，回退使用内置 16 个标准 CRUD 接口。
- **前端底座含 `AGENT.md` / `AGENTS.md` 时的对齐规则**：`--component` 不要硬写 `<camel>/index`——`gen_frontend.py` 的 biz 契约模式返回 `menuComponentHints`（如 `purchase-order/index`，相对 `src/views` 且无扩展名），直接传该值；`--route-name` 传页面 `defineOptions` 的 `name`（biz 模式为 `<Cls>List`）。`--btn-prefix` 必须与 `gen_frontend.py --btn-prefix` 一致（两者默认都是 `<camel>`，默认即能让 `sys_permission.btn_perm` 与页面 `v-perm` 精确对应；若 `AGENT.md` 要求其它按钮权限指令，阶段 4 同步修改页面按钮）。
- 若 `--route-path` 菜单在库里**已存在**：`menu_sql.py` 不会重复插菜单，而是自动复用其 `id` 写入 `sys_permission.menu_id`，并把新权限授权给 `--role-ids`。
- 已存在的 `sys_permission`（按 `url_perm` + `btn_perm` 判断）不会重复插入；若原记录 `menu_id` 为空会自动补上当前菜单关联（不覆盖人工改过的菜单关联）。

### 方式 B：用户同意写库后执行（加 `--apply`）

向用户展示将写入的菜单、`sys_permission` 条数与 `url_perm` 示例、授权角色（`--role-ids`），明确征得同意后执行：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
  --name "<菜单中文名>" --route-path "/<路由前缀>/<camel>" \
  --component "<camel>/index" --route-name "<路由name>" \
  --scaffold <single|cloud> --controller "<XxxController.java>" \
  --perm-group "<菜单中文名>" --role-ids "<ADMIN或用户指定角色>" \
  --project-root "<后端项目根>" \
  --apply \
  [--ds <数据源节点>] [--sm4-key <sm4.key路径>] [--sqlite-path <SQLite文件路径>] \
  [--gateway-url "http://127.0.0.1:<网关或后端端口>" --refresh-token "<有效JWT>"]
```

- 数据库连接自动读取后端 `primary` 数据源配置（支持 `ENC(...)` SM4 解密）；当后端数据库配置在另一个目录时可传 `--config-root <真实后端根>`。
- 若未传 `--refresh-token`，脚本返回的 `cacheRefreshHint` 会给出刷新命令，AI 必须继续完成缓存刷新（见第 3 节），**不能只写库就说权限已生效**。

### 后续需求追加自定义接口权限

只追加个别新接口（不重复动菜单）：
```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
  --name "<菜单中文名>" --route-path "<已有菜单route_path>" \
  --component "<camel>/index" --route-name "<原路由name>" \
  --perms-only --no-default-crud \
  --extra-perms '[{"name":"审核图书","urlPerm":"POST:/module-business/v1/book/audit/{id}","btnPerm":"book:audit"}]' \
  --role-ids "ADMIN" --project-root "<后端项目根>" --apply
```
（注意 `urlPerm` 里的网关前缀按实际 `--scaffold` 对应环境写；也可以直接传更新后的 `--controller` 让它全量幂等补齐新接口。）
