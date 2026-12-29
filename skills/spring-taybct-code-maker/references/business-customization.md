# 基础 CRUD 生成后：按用户需求编写业务代码与 Git 规约

原则：**先生成基础增删改查 → 再以生成的这批代码为唯一风格基准写业务代码**，不要在同一模块混用别的架构风格或自造命名。

## 1. 后端风格基准（以刚生成的 Controller / Service / DTO / XML 为准）

生成后先读以下文件，模仿它们的注解、包名、返回类型、分页参数与命名：

- `CController.java`：类上的 `@RestController` / `@RequestMapping("/v1/<camel>")` 前缀、Swagger `@Tag`/`@Operation`、入参校验 `@Validated`/`@Valid`、返回包装 `R`、权限注解（如项目里有 `@PreAuthorize` 或 `@SaCheckPermission`，跟随生成代码）。
- `ICService.java` 与 `CServiceImpl.java`：继承的 MyBatis-Plus / 框架 Service 基类（如 `IService`/`ServiceImpl` 或框架 `BaseService`），自定义方法放在接口声明 + `impl` 实现，事务方法加 `@Transactional(rollbackFor = Exception.class)`。
- `CQueryBody.java` / `CQueryDTO.java`：分页与查询参数结构（前端 `types.ftl` 生成的是 `<xxxQueryDTO: {...}>` 嵌套结构，扩展复杂查询条件时保持同一层级结构，后端 DTO 字段与前端 `form.<xxx>QueryDTO` 对应）。
- `CMapper.xml`：动态条件 `DTO_Condition` 的写法（`_ge`/`_le` 区间、`Selection` 多值条件），新增自定义 SQL 时参数统一 `#{}` 预编译绑定，严禁字符串拼接 `${}` 拼接用户输入（防 SQL 注入）。
- 实体扩展注意：如果 `domain` 继承了 `BaseEntity` / `DeleteLogicEntity` / `UniqueDeleteLogic`，审计字段和 `id` 已在父类中，**不要在子类重复声明**；主键默认 `Long`（Controller 使用 `Long id`），若业务表用了非 Long 主键要按 `spring-taybct-MybatisX-maker` 的 `references/ai-review.md` 调整。

### 常见需求落地清单（AI 自检）

| 用户需求类型 | 改动位置 |
|---|---|
| 新增/修改字段、校验规则 | `domain` + `AddDTO`/`UpdateDTO`（含 jakarta validation 注解与 `@Schema`）+ `QueryDTO`（如需按此查询）+ `Mapper.xml`（`Base_Column_List`/`resultMap`/条件块）+ 数据库表列（`ALTER TABLE`，先向用户说明）+ 前端 `types`/`edit`/`form`/`hook.tsx` |
| 自定义查询/分页/统计 | `ICService` 声明 → `CServiceImpl` 实现 → `CMapper` 接口 + `CMapper.xml` SQL → `CController` 新增接口方法 → 前端 `api.ts` + 列表页查询表单/按钮 |
| 状态流转 / 业务规则（如上下架、审批、库存扣减） | 写在 `ServiceImpl` 内做参数非空/状态前置校验（用项目统一的业务异常或 `R.fail`，参照同项目 system 模块），Controller 只做参数接收与结果包装 |
| Excel 导入导出 | 已自带 `CImpDTO`/`CExpVO` 与 `/imp`、`/exp`、`/exportSelectedField` 接口，按需调整 `@Excel` 列名与导入校验 |
| 自定义业务接口 / 按钮权限标识 | Controller 新增接口必须同步在 `sys_permission` 配 `url_perm`（`METHOD:外部路径`）与 `btn_perm`（按钮权限标识，如 `book:audit`），并写 `sys_role_permission` 授权角色（用 `menu_sql.py --controller <最新Controller>` 扫描生成，写库需用户确认并刷新权限缓存；详见 `references/menu-and-permission.md`）。前端按钮如需按标识隐藏，用项目现有权限指令绑定对应 `btn_perm`（不要用 `sys_menu menu_type='F'` 代替）。Controller 权限注解（如 `@PreAuthorize`）仅当项目其它业务 Controller 有同样写法时跟随添加 |

完成后：

1. 运行模块编译：`mvn -B -DskipTests -pl <模块相对路径> -am compile`（或 `./gradlew :<模块路径>:compileJava`）。
2. 若修改了 `--tables` 生成代码，注意 `format.py` + `check_rules.py` 不要破坏 12 条规则；自定义新增的业务方法不强制套模板格式，但代码排版遵循 4 空格缩进、import 不冲突、注释简洁。

## 2. 前端风格基准（按用户所选底座）

### 底座 A：`gx-web-monorepo-template`（`VUE3-TS-Template`）

- HTTP 调用统一走 `api/<camel>/<camel>.ts` 里的 `<Cls>Api`（内部 `useAxios()`），不要在 `.vue` 里直接裸写 `axios`。
- 列表页用 `@base-lib/hooks/web/usePageTable`、`useForm`、`useTableSelection`；弹窗编辑用 `edit.vue` 暴露的 `initUpdateForm`（在生成代码基础上扩展，保持 `edit.vue` 与 `index.vue` 的 ref 调用方式一致）。
- 表单字段增删时同步改 4 处：`types/<camel>-types.d.ts` 对应 DTO、`edit.vue` 的 `addDTO` 初始值与表单项、`index.vue` 查询条件（如支持查询）、列表 `<ElTableColumn>` 列。

### 底座 B：`vue-pure-admin`（`vue-pure-admin-template`）

- 页面逻辑集中在 `views/<camel>/utils/hook.tsx` 的 `use<Cls>()`，`.vue` 模板只负责展示与绑定 `hook` 返回值；新增交互函数记得加进 `hook.tsx` 末尾 `return { ... }` 与 `index.vue` 顶部解构。
- 表单弹窗组件为 `form.vue`，校验规则在 `utils/rule.ts`，局部类型在 `utils/types.ts`。
- HTTP 调用统一走 `<Cls>Api`（`api/<camel>/<camel>.ts`）。
- 修改后建议做类型检查（依赖已安装时）：在对应前端包目录运行 `pnpm exec vue-tsc --noEmit -p tsconfig.json`（或项目 `package.json` 的 `typecheck` 脚本）；报错若来自项目其它未改动文件，如实区分说明。

## 3. Git 分支规约（用户强制规则，优先级高）

修改用户项目文件（后端仓库、前端仓库）前必须执行：

1. **检查是否 git 仓库与当前分支**：
   ```bash
   git -C <repo> rev-parse --is-inside-work-tree
   git -C <repo> branch --show-current
   git -C <repo> status --short
   ```
2. **先新建本地分支再写入代码**：不得直接在主干/开发分支（`main`、`master`、`cloud`、`single`、`dev`）上改代码。
   - 按用户全局规约：cloud 项目基线分支为 `cloud`、single 项目基线分支为 `single`；若本地/远端存在该基线分支且与当前工作区版本一致（或用户明确要求以基线为准），先 `git fetch origin` 再从对应远端基线建分支，如：
     `git -C <repo> fetch origin && git -C <repo> switch -c feat/<功能名>-<日期> origin/<基线分支>`
   - 若项目是由 `spring-taybct-init` 从 `main` 克隆或 archetype 生成的非 git 目录：git 仓库则从当前 HEAD 新建分支 `git switch -c feat/<功能名>` 并告知用户基线是 `main`；archetype 目录无 `.git` 时不强制 `git init`（可向用户说明），不要擅自初始化或提交。
3. **不自动提交 / 推送**：代码改完保持工作区状态交付用户检查；只有用户明确要求提交推送时，才先合并远端对应基线分支最新代码确认无冲突后再操作。
4. **合并冲突/脏工作区处理**：若切分支前工作区已有用户未提交改动，不要 `reset --hard` 或丢弃，直接基于当前工作区新建分支保留改动（`git switch -c feat/...` 会携带工作区改动），并在交付中提醒。
