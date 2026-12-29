# 业务模块归类与拆分规范（business 定位、按大类复用或新建模块）

## 1. 模块定位与拆分时机

`module-business`（cloud）/ `run`（single）定位是**通用或小型业务模块**，不再是无条件收纳所有 AI 代码的默认大箩筐。必须按需求规模与业务域边界决定落点：

### 留在默认模块的情况
- 用户明确说“放到 business / 放到 run / 放到指定模块”，或显式给了目标模块路径（**用户指定优先**）。
- 需求属于**单一业务主题**（如只做“图书管理”），通常 **1～4 张强关联表**（主表 + 明细表算同一主题），即使是大文档中的一个小章节且不独立成域，也可放默认模块。

### 必须按大类拆分、复用已有业务模块或新建业务模块的情况
满足任一条件即应拆分（文档清晰时无需为此打断用户确认，简要展示模块划分方案后继续；仅在归类存在严重歧义时问 1 次）：
- 大需求文档包含 **≥2 个独立业务大类/顶层章节/子系统**（如“采购管理”“仓储库存”“销售管理”“财务结算”“生产制造”“人力资源”）。
- 表数量多且跨多个业务域（例如 ≥6 张表且分属 2 个以上明显独立领域），或用户明确要求“新建业务模块 / 按业务大类建模块”。

### 归类原则（先文档结构，后内容语义）
1. **优先看文档标题与目录结构**：一级/二级标题（如 `一、采购管理`、`第3章 仓储库存`）是最直接的大类边界，对应 Markdown 标题层级或 Word 大纲级别。
2. **再看内容语义与领域内聚**：标题不明显时，按核心业务名词/角色/流程聚合（如 `t_purchase_order` + `t_supplier` 归采购域，`t_stock_in` + `t_stock_out` + `t_inventory` 归仓储域）。
3. **强耦合表绝不拆散**：主从表（订单/订单明细）、同一事务内一起写的表、共享同一状态机紧密协作的表**必须放在同一个模块**，避免跨服务/跨模块循环依赖。
4. **先复用已有业务模块，再考虑新建**：
   - 先运行 `module_manager.py list` 获取现有模块（关注 `moduleKey`、`serviceName`、`title`、`basePackage`、`artifactId`、`isBusinessModule`、`isFrameworkModule`）。
   - 语义匹配现有业务模块：不仅看名字完全相等，也看中文标题（`springdoc.info.title`）、包名与已有 domain 含义。例如已有 `module-wms`（仓储模块）且本次有“出入库单”表，应优先放进 `module-wms`，而不是再建一个重复的仓储模块。
   - 框架内置模块（`system`、`scheduling`、`lf` 工作流、`online-doc` 在线文档）标有 `isFrameworkModule=true`，**不要为了放普通业务代码默认塞进去**；只有需求本身就是对该框架能力的扩展（如自定义定时任务扩展放 `scheduling` 或经用户同意）才通过 `existingModule` 指定复用。
   - `module-business` 在 `list` 中是兜底默认模块，只有通用业务、小需求或未明确归类的少量表才落入它。
5. **模块标识命名（`moduleKey`）**：
   - 用简短英文业务域缩写或单词：`erp`、`wms`、`crm`、`scm`、`finance`、`hr`、`order-mgmt`、`product`（允许小写字母/数字/连字符，字母开头）。
   - 不要给 `moduleKey` 加 `module-` 前缀（脚本自动规范并生成服务名 `module-<moduleKey>`）；中文大类名放 `title`（如 `"title": "采购管理"`）。
   - 避开保留字：`system`、`scheduling`、`lf`、`online-doc`、`auth`、`gateway`。

---

## 2. cloud 新建模块的行为（以本项目 `module-business` 为模板）

`module_manager.py ensure` / `split` 在确认模块不存在需要新建时自动完成以下工作（幂等，重跑不重复改）：
- **模板来源**：默认取项目内 `*-modules/*-module-business`（若自定义过模板模块，可传 `--template-module`）。
- **复制范围（防污染）**：只复制 `pom.xml`、`build.gradle`、启动类（`BusinessApplication` → `<Pascal>Application`）、`config/*ModuleConfig.java` 和 `src/main/resources/` **根目录下的 yml/properties**。绝不复制模板里的业务 Controller/domain/Service/Mapper XML，绝不把 business 已有业务代码带进新模块。
- **包名与基础包**：模板基础包如 `com.example.demo.module.business`（或 `io.github.taybct.module.business`），新模块为 `<父包>.module.<字母数字小写包段>`（如 `...module.erp`、`order-mgmt` → `...module.ordermgmt`），并自动替换 Java 文件的 `package` 声明与启动类/Config 类名。
- **服务名与应用配置**：`spring.application.name` 设为 `module-<moduleKey>`（如 `module-erp`），`springdoc.info.title` 设为大类中文名；Nacos 地址、namespace、group、共享 `taybct-*.yml` 导入原样保留。`${spring.application.name}.yml` 在 Nacos 中是 `optional:` 导入，初期没有同名 Nacos 专属配置也能正常启动。
- **端口唯一分配（防冲突）**：沿用 business 模板端口规律（dev/prod 同一组：`s` / `s+20000` / `s+30000`；test 组：`s+10000` / `s+40000` / `s+50000`，分别对应 `server.port`、`dubbo.protocol.port`、`dubbo.application.qos-port`），从已有模块最高端口往后探测，同时校验**全项目 yml 中未占用**且**宿主机当前可绑定**，保证不同新模块端口组互不相交。
- **构建注册**：写入聚合父 `pom.xml` 的 `<modules>`（以及根 `pom.xml` 直接聚合叶子模块时的 `<modules>`），写入根 `settings.gradle` 的 `include`；保持新模块 `<parent>` 指向原聚合父 pom，`<groupId>`/`<version>` 与模板一致。
- **每生成模块都检查网关路由配置与 OpenAPI 配置（新建和复用模块都会执行）**：
  - **路由配置（`spring.cloud.gateway.*.routes`）**：检查网关 `application.yml` 中是否已有 `id == <serviceName>` 或 `uri == lb://<serviceName>` 的路由。
    - 已有路由：沿用其 `Path` 的真实外部前缀（例如 `module-system` 网关路由是 `Path=/system/**`，则外部前缀是 `/system` 而非 `/module-system`），不篡改用户自定义前缀；若未配 `StripPrefix` 会给出告警提示。
    - 缺失路由：幂等插入 `id: <serviceName>`、`uri: lb://<serviceName>`、`Path=/<前缀>/**`、`StripPrefix=1` 路由。优先紧跟 `module-business` 路由块插入；若项目网关本地没有 `module-business` 显式路由（如部分精简工程），自动插入到 `routes:` 列表末尾，不会再因找不到锚点而漏配；若文件尚未声明 `routes:`，会在 `spring.cloud.gateway.server.webflux` 下补建。
  - **OpenAPI 聚合配置（`knife4j.gateway`）**：检查 `knife4j.gateway.*.service-config` 下是否有 `<serviceName>` 节点。缺失时按现有最大 `order + 1` 补齐 `order`、`group-name: "<大类中文名>"`、`context-path: /`；若该服务被误列入 `excluded-services` 会自动移除。若网关本地没有 `service-config`（配置在 Nacos `gateway.yml` 或非 discover 策略），不强行新建结构，而是给出警告并在工作目录落一份 `<serviceName>-openapi-snippet.yml` 供核对合入。同时校验 `knife4j.gateway.enabled`。
  - **Nacos `gateway.yml` 覆盖检查（只读）**：检查项目 `_ini/nacos/nacos-config.zip` 内各分组的 `gateway.yml` 是否声明了非空 `routes` 列表或 `knife4j.gateway` 配置而未包含本模块（Spring 高优先级 list 属性会整体覆盖本地 yml 列表），如有覆盖风险会在 `warnings` 中明确指出，并在工作目录生成 `<serviceName>-nacos-gateway-patch.yml` 建议补丁供发布到 Nacos。
  - **配置备份与幂等**：首次修改网关文件前自动备份到工作目录 `backup/`，重跑时已存在项原样保留、文件内容不变。
- **前端 `modulePath` / 权限 `urlPrefix`**：默认等于网关路由的真实外部前缀（cloud 新模块为 `/<spring.application.name>` 即 `/module-<moduleKey>`）。例如前端请求 `/module-erp/v1/purchaseOrder/page`，网关 StripPrefix=1 后转给 `module-erp` 服务的 `/v1/purchaseOrder/page`；`sys_permission.url_perm` 写 `POST:/module-erp/v1/purchaseOrder/page`。
- **网关重启联动**：只要本次检查改动过网关路由或 OpenAPI 配置，执行清单的 `gatewayChanged=true`、`restartGateway=true`，`restartCommandArgs` 中会自动带上 `--restart-gateway`（网关只有重新打包重启后才会加载新的路由表与 knife4j 聚合配置）。

## 3. single 新建子模块的行为（非独立进程 jar 子模块）

single 只有一个后端进程 `run`，新建“业务模块”是 Maven/Gradle **非启动 jar 子模块**，不是另起一个端口的服务：
- **目录位置（严格与 `module-system` 同级）**：新建子模块固定放在 `module-system` 所在的 `modules` 容器目录下（字面 `modules/`，或项目 `<前缀>-modules/` 如 `spring-taybct-modules/`、`demo-single-modules/`），与 `module-system` 同一父目录。目录命名也跟随兄弟 `module-system` 风格：
  - 容器里叫 `module-system`（如 `modules/module-system`）→ 新模块为 `modules/module-<moduleKey>`（如 `modules/module-erp`）；
  - 容器里叫 `<前缀>-module-system`（如 `spring-taybct-modules/spring-taybct-module-system`）→ 新模块为 `spring-taybct-modules/spring-taybct-module-<moduleKey>`。
  - 绝不会建在 `run/` 内部、项目根目录或 `module-system` 内部（代码内有同级断言）。
- **基础包**：取 `RunApplication` 包去掉末尾 `.single` 后的父包 + `.module.<字母数字小写包段>`。例如 `RunApplication` 在 `com.example.demo.single` → 新模块 `basePackage` 为 `com.example.demo.module.erp`；传统包 `io.github.mangocrisp.spring.taybct.single` → `io.github.mangocrisp.spring.taybct.module.erp`。
- **Spring 装配原理（已核实框架源码）**：框架通过 `mica-auto` 注解处理器在编译期把所有 `@RestController`/`@Service`/`@Component` 生成到 `META-INF/spring/.../AutoConfiguration.imports`，因此不需要把包放到 `RunApplication` 包下、也不需要新建 `@SpringBootApplication`。`gen_backend.py` 在非启动子模块还会**兜底写入并合并 `AutoConfiguration.imports`**，双保险保证 Controller/Service 被加载。
- **MapperScan 必须匹配**：`RunApplication` 的 `@MapperScan` 若未覆盖 `<basePackage>.mapper`（例如只配了 `...single.**.mapper`），`module_manager.py` 会自动在 `@MapperScan` 数组中补入精确的 `<basePackage>.mapper` 并把原 `RunApplication.java` 备份到工作目录 `backup/`（不污染项目目录）。
- **不复制 `bootstrap.yml`**：single 子模块共享单体主进程环境，复制模板的 `bootstrap.yml`（含 `spring.application.name: module-system` 等）会污染单体配置，因此只创建空的 `src/main/resources/mapper/` 目录和 pom/build 文件，绝不复制模板 `bootstrap.yml`。
- **依赖与构建挂载**：以项目内非启动模块（优先 `module-scheduling` / `module-lf`）的 pom/build.gradle 为模板（其 `tool-launch` 传递依赖已含 `mybatis-plus`、`easyexcel`、`springdoc`、校验注解等），目录名仍与 `module-system` 兄弟命名风格一致，自动挂载到：
  - `<模块容器>/pom.xml` 的 `<modules>` 与根 `pom.xml` 的 `<modules>`；
  - `run/pom.xml` 的 `<dependencies>`（带 `<version>${project.version}</version>`）；
  - `settings.gradle` 的 `include` 与 `run/build.gradle` 的 `api project(':<容器>:<模块目录>')`。
- **请求前缀配置检查（每生成模块必查 `application-taybct.yml`）**：
  - 框架原理：`module-system`、`module-scheduling` 等模块 Controller 用 `@RequestMapping("${taybct.serve.<key>.context-path}...")` 通过单体配置实现与网关路由一致的外部请求前缀（配置位于 `run/src/main/resources/application-taybct.yml` 的 `taybct.serve` 下，如 `taybct-system.context-path: "/system/"`）。
  - 每次新建或复用 **single 非 `run` 业务模块**时，`module_manager.py` 会检查 `application-taybct.yml` 的 `taybct.serve` 下是否已有该模块条目（优先按 `service-id` 匹配目录/artifactId，其次按 serveKey `taybct-<moduleKey>` 匹配）：
    - **已有条目**：保留原 `context-path` 不改（保证已上线接口路径稳定）。
    - **缺失条目**：在 `taybct.serve` 下幂等插入 `<serveKey>:\n  context-path: "/module-<moduleKey>/"`（写前自动备份原 yml 到工作目录 `backup/`；默认外部前缀 `/module-<moduleKey>` 与 cloud 网关默认外部前缀一致，方便同一套前端跨架构使用）。检查逻辑为文本级缩进插入，保留原文件全部注释。
  - **Controller 与前端、权限前缀三方一致**：`gen_backend.py` 对 single 非 `run` 子模块会自动读取上述 `context-path` 的外部前缀（如 `/module-erp`），把生成 Controller 的类级 `@RequestMapping("/v1/<camel>")` 在排版与规则检查前改写为 `@RequestMapping("/module-erp/v1/<camel>")`（可用 `--controller-prefix` 显式指定；若指定值与 yml 中已有前缀不一致会打印告警）。因此：
    - 前端 `--module-path` 与 `url_perm` 前缀 `--url-prefix` 都等于该外部前缀（执行清单的 `g.modulePath`、`g.urlPrefix`，如 `/module-erp`；`context-path` 原值如 `/module-erp/` 记录在 `g.contextPath`）。
    - `menu_sql.py` 已加防重复拼接保护：Controller 映射里已带 `/module-erp` 前缀时，即使传了 `--url-prefix /module-erp` 也不会生成 `/module-erp/module-erp/...`，不传或传 `""` 也正确。
  - **`run` 默认模块例外**：放在 `run` 下的通用小需求不做前缀改写，Controller 仍为 `/v1/<camel>`，`modulePath` 和 `urlPrefix` 为 `""`；同样会做只读检查确认 `application-taybct.yml` 存在且 `taybct.serve` 可解析。
  - 所有 single 子模块共享 `9102` 后端端口，`restart_services.py` 重启一次 `run` 即加载全部子模块及新前缀。

---

## 4. 标准操作流程与命令

### 4.1 盘点现有模块
```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/module_manager.py list \
  --project-root "<后端项目根>" --scaffold <cloud|single> --json
```
读返回 JSON 中的 `defaultModule` 与 `businessModules`，确定哪些大类复用已有模块、哪些新建模块、哪些落默认模块。

### 4.2 编写 `module-plan.json` 并执行分组拆分
把 `module-plan.json` 写到需求工作目录，结构如下：

```json
{
  "modules": [
    {
      "moduleKey": "erp",
      "title": "采购管理",
      "tableNames": ["t_purchase_order", "t_purchase_order_item", "t_supplier"]
    },
    {
      "moduleKey": "wms",
      "title": "仓储库存",
      "existingModule": "<已有仓储模块绝对路径或 artifactId；若写 moduleKey 且该模块不存在则会按名新建>",
      "tableNames": ["t_stock_in", "t_stock_out"]
    }
  ],
  "unassignedModuleKey": "business"
}
```

字段说明：
- `moduleKey`：目标模块英文短标识（cloud 服务名将为 `module-<moduleKey>`；single 将创建/复用 `*module-<moduleKey>` 子模块）。默认模块可写 `"business"`（cloud）或 `"run"`/`"business"`（single）。
- `existingModule`（可选，强烈推荐在明确复用某个已有模块时传）：填已有模块的**绝对路径**、`artifactId`、`serviceName` 或目录名，直接锁定复用该模块，绝不新建。未传时脚本按 `moduleKey` 匹配已有模块，匹配不到才新建。
- `tableNames`：归属该大类的表名列表（必须与 `spec.json` 中 `tables[].tableName` 一致，不能一张表同时进两个显式分组）。
- `routePrefix`（可选）：前端左侧菜单路由前缀建议，默认 `/<moduleKey>`（默认 `business` 组为 `/business`）。也可以不给，由阶段 4 按菜单层级自行决定。
- `modulePath` / `urlPrefix`（可选覆盖）：默认 cloud 为 `/<serviceName>`（即 `/module-xxx`）、single 为 `""`。只有确认网关另有自定义 Rewrite/StripPrefix 规则或前端 `baseURL` 特殊时才覆盖。
- `unassignedModuleKey`（可选）：没有被任何分组 `tableNames` 收录、且表对象里也没写 `"module"` 字段的表落入哪个模块。cloud 默认 `business`，single 默认 `run`。**若 `unassignedModuleKey` 组被合并了表，执行清单里该组 `hasUnassignedMerged=true`**，提醒 AI 确认未分配表归类是否合理。
- 简易方式：也可以不写 `module-plan.json`，直接在 `spec.json` 的每个表对象上加 `"module": "erp"`（或 `"module": "business"`）字段，`split` 会按它自动分组；两者同时存在时以 `plan.modules[].tableNames` 显式分配优先。

执行拆分（创建新模块骨架 + 按大类拆出每组独立 `spec.json` 和 `seed.json`）：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/module_manager.py split \
  --project-root "<后端项目根>" --scaffold <cloud|single> \
  --spec "<完整 spec.json>" --plan "<module-plan.json>" \
  --seed-file "<完整 seed.json>" \
  --work-dir "<工作目录>/module-split" --json
# 只想预览不创建模块、不往目标写新模块文件时：暂用 module_manager.py ensure --dry-run 逐个预览模块与端口分配
```

成功后读取 `<工作目录>/module-split/module-execution-plan.json`（stdout 末尾也直接输出了同样 JSON），关注：
- `modules[]`：每个模块批次一项，包含 `moduleKey`、`groupTitle`、`created`（是否本次新建）、`reused`（是否复用）、`moduleDir`、`moduleDirName`、`basePackage`、`serviceName`、`port`、`modulePath`、`urlPrefix`（cloud 取网关真实路由外部前缀；single 非 run 取 `taybct.serve` context-path 外部前缀，single `run` 为 `""`）、`contextPath`（single `application-taybct.yml` 中的 `context-path` 原值）、`serveKey`、`routePrefix`、`sqlName`、`specFile`、`seedFile`、`workDir`、`tables`。
- `gatewayChanged` / `restartGateway`：cloud 本次是否有模块的路由或 OpenAPI 配置被补齐修改。
- `restartModuleDirs` 与 `restartCommandArgs`（cloud 为 `["--module-dirs", "dir1,dir2,..."]`；若本次修改了网关配置则自动追加 `"--restart-gateway"`）：阶段 5 重启直接复用，保证本次涉及的所有业务模块（以及需要更新的网关）都被重启，而漏掉任何新建模块。
- 不同组的 `workDir` 和 `sqlName` 已被脚本设计成互不相同，因此各组 `model.json`、`last-model.json`、`backupDir` 以及项目 `sql/business/<sqlName>_schema.sql` **绝不会互相覆盖**。分组与目标模块的映射保持 1 模块 = 1 生成批次（同模块的多个小类已被合并）。

### 4.3 逐模块批次生成后端（循环 `modules[]`）
对每个分组项 `g` 执行（`--module` 与 `--base-package` 都用执行清单给的值）：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root "<后端项目根>" --scaffold <cloud|single> \
  --module "<g.moduleDir>" --base-package "<g.basePackage>" \
  --spec "<g.specFile>" --sql-name "<g.sqlName>" \
  --apply-ddl --seed --seed-file "<g.seedFile>" --seed-count 10 \
  --work-dir "<g.workDir>" --json
# 批次代码与业务规则（阶段 4）写完后，单独对该模块跑编译验证（见下）
```

- **建议先不加 `--verify` 跑完 CRUD 渲染，完成阶段 4 业务代码编写后再统一编译**：因为阶段 4 会在生成骨架上写业务逻辑，最后一次性编译/重启更省时。
- **`gen_backend.py` 单模块直跑时同样执行前缀与网关检查**：即使不走 `split` 而手动给 `--module` 调 `gen_backend.py`，cloud 也会检查目标服务网关路由与 knife4j 配置（summary 返回 `gatewayCheck`，并按网关真实路由前缀回填 `modulePath`）；single 非 `run` 子模块也会检查/补齐 `application-taybct.yml` 前缀并注入 Controller 类级映射（summary 返回 `modulePath`、`contextPath`、`controllerPrefix`）。因此直跑时前端 `--module-path` 和权限 `--url-prefix` 以 `gen_backend` 返回的 `summary.modulePath` 为准最稳妥。
- **各模块编译验证（小步快跑）**：
  - cloud 单模块：`mvn -B -DskipTests -pl <模块相对根路径> -am compile`（多模块也可合并为 `-pl modA,modB`）。
  - **single 特别注意**：新建子模块后必须额外验证 `run` 模块整体编译通过：`mvn -B -DskipTests -pl run -am compile`（在 single 后端根目录执行；Gradle 用 `./gradlew :run:compileJava`）。只编译子模块本身不能证明 `run` 依赖挂载正确。
  - `migrate_schema.py` 后续演进时同样给 `--module "<该表所在模块 moduleDir>"`。

### 4.4 逐模块批次生成前端（循环 `modules[]`）
前端代码都生成在同一个前端项目 `src/` 下，但接口请求前缀 `modulePath` 随后端模块而变：

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_frontend.py \
  --frontend-root "<前端项目根或应用包目录>" --base <前端底座> \
  --model "<该组 gen_backend 输出的 modelJson>" --scaffold <cloud|single> \
  --module-path "<g.modulePath>" --biz-domain "<g.moduleKey>" \
  --work-dir "<g.workDir>/frontend" --json
```

- cloud 组：`<g.modulePath>` 为 `/module-erp` 这类值；若项目前端 axios `baseURL` 或网关前缀另有约定（参考 `templates-and-paths.md` 第 4 节核对其它 `src/api`），按实际调整。
- single 组：按 `split` 执行清单给的 `<g.modulePath>` 传参——`run` 组为 `""`（传 `--module-path ""`）；新建或复用的非 `run` 子模块（配置了 `taybct.serve` 前缀）为 `/module-<key>` 或该模块原 `context-path` 前缀（如 `/module-erp`），**必须显式传 `--module-path "<g.modulePath>"`**，因为 `gen_frontend.py` 的 single 默认值是 `""`。
- **前端底座 `AGENT.md` / `AGENTS.md` 优先（每组同样生效）**：若前端底座有 `AGENT.md`/`AGENTS.md`，上面命令默认 `--agent-mode auto` 会逐组读取规范——`biz-contract` 架构时把各组 model/api 生成到 `packages/biz/src/{model,api}/<g.moduleKey>/`（`--biz-domain` 用 `<g.moduleKey>` 隔离不同大类的契约目录），薄壳写到 `<appSrc>/api/<g.moduleKey>/`，页面写到 `views/<kebab>/`；此时 `menu_sql.py --component` 必须传该组 `gen_frontend` 输出的 `menuComponentHints[i]`（默认路由名 `<Cls>List`），不要硬写 `<camel>/index`。若底座是其它自定义 `AGENT.md` 规范（返回 `needAiAuthoring: true`），AI 须按该组返回的 `agentRules` 亲手为该组编写前端文件，严禁直接照搬旧模板目录。
- 未启用 AGENT.md 模板模式时：前端 `src/api/<camel>` 与 `src/views/<camel>` 按表类名命名，不同业务域之间只要表类名不重复就不会互相冲突；如两个模块有同名表类，生成前在 `spec` 中调整表名/类名前缀，避免前端文件冲突。

### 4.5 逐模块编写业务规则并配置菜单与接口权限
- 阶段 4 写业务代码时，按各组表的归属模块定位后端文件（`g.moduleDir` + `g.basePackage` 包目录），**跨模块共享的常量/工具放在各自模块内或按用户约定，不跨模块乱 import 其它未依赖模块的 ServiceImpl**（若 A 模块需要调 B 模块能力：cloud 优先 Dubbo/Feign API 或经用户确认加依赖，single 同一 Spring 上下文内可直接调用已注册 Service 接口，但需保证 pom/gradle 依赖关系不循环）。
- **菜单目录按大类组织（可选增强体验）**：
  - 若希望左侧菜单按大类收拢，可用 `menu_sql.py --menu-type M --no-perms --name "<大类中文名>" --route-path "<g.routePrefix>" --component "" --route-name "<PascalCategory>" ...` 先生成/插入目录菜单，查出其 `id` 后在子菜单调用中传 `--parent-id <目录菜单id>`（同样经用户同意后写库）；或者简单使用平级路由 `<g.routePrefix>/<camel>`，不强制建目录菜单。
- 每张表的 `menu_sql.py` **必须传对 `--url-prefix`**：
  ```bash
  MSYS_NO_PATHCONV=1 python <skill>/scripts/menu_sql.py \
    --name "<菜单中文名>" --route-path "<菜单完整路由如 /erp/purchaseOrder>" \
    --component "<camel>/index" --route-name "<页面 defineOptions name>" \
    --scaffold <cloud|single> --url-prefix "<g.urlPrefix>" \
    --controller "<g.moduleDir 下该表的 XxxController.java>" \
    --role-ids "ADMIN" --project-root "<后端项目根>" ...
  ```
  - cloud `<g.urlPrefix>` 即该组后端模块在网关的真实外部前缀（新模块默认 `/module-erp`，若复用的网关路由 `Path` 不同则取网关实际前缀），与前端 `modulePath` 一致；传错成 `/module-business` 会导致新模块接口在 `sys_permission` 里全部 403 或 404。
  - single `<g.urlPrefix>`：对 `run` 组为 `""`（`POST:/v1/...`）；对配置了 `taybct.serve` 前缀的非 `run` 子模块为该模块外部前缀（如 `/module-erp`，`url_perm` 为 `POST:/module-erp/v1/...`），与 Controller 映射和前端 `modulePath` 完全一致。

### 4.6 重启服务（多模块）
- **cloud**：把 `split` 输出的 `restartCommandArgs`（`--module-dirs <本次所有模块目录逗号拼接>`，若本次网关路由/OpenAPI 有改动还包含 `--restart-gateway`）传给 `restart_services.py`：
  ```bash
  python <skill>/scripts/restart_services.py \
    --backend-root "<后端项目根>" \
    --module-dirs "<dir1,dir2,...>" \
    --restart-gateway \
    --frontend-root "<前端项目根>"
  ```
  - 脚本会用 Maven 一次 `-pl a,b -am package` 批量构建所有目标模块（失败不中断任何旧进程），确保 gateway/auth/module-system/admin-websocket 4 个必要服务在线，只精准重启列表内的目标模块，并保留 `run.json` 中其它未参与本次生成的业务模块进程。
  - `--restart-gateway`（仅当 `restartCommandArgs` 带它、或确认本次改了网关配置时传）：在目标业务模块全部端口就绪后，重新构建网关 jar、停止旧网关进程并启动新网关等待端口就绪，使新插入的路由和 knife4j OpenAPI 聚合配置真正生效。若网关配置未变（`gatewayChanged=false`），无需重启网关。
- **single**：正常调用 `restart_services.py --backend-root <后端根>`（不带 `--module-dir`），它会重启唯一的 `run` 进程并加载所有新子模块。

---

## 5. 后续需求变更时的模块归属规则

1. **已有表的字段/约束/数据规则变更**：一律回到**该表当前所在的模块**（`gen_backend.py --module <原模块>` / `migrate_schema.py --module <原模块>`），不要因为这次需求只改一个字段就给它另建新模块。若记不清原表在哪个模块，先按表名在 `<后端项目根>` 下 `Grep` `*Controller.java` 或查 `sql/business/*_schema.sql` 所在命名与 `TableName` 注解定位。
2. **后续需求新增了全新大类表**：重新走本文档 `list` → `module-plan.json`（把新表分配给已有模块或新模块，老表不要重复放进 `tableNames` 生成）→ `split` 只针对新表增量拆组生成。
3. **后续需求给已有模块加了新表**：在 `module-plan.json` 对应分组中写 `"existingModule": "<已有模块路径>"`，`module_manager` 直接复用该模块（不新建、不改端口配置），只生成新表的代码与表结构，前端 `modulePath` 沿用该模块原有 `modulePath`。

## 6. 常见坑与排查

| 现象 | 原因与处理 |
|---|---|
| cloud 新建模块启动报 Dubbo 端口或 810x 端口占用 | 手动改过模块端口导致与别的服务冲突。运行 `module_manager.py list` 查看各模块端口，改冲突模块的 `application-*.yml` 中 `server.port` / `dubbo.protocol.port` / `dubbo.application.qos-port`（保持偏移关系） |
| cloud 前端请求新模块 404 | ① 新模块未重启或未注册到 Nacos（看 `logs/run/<模块名>.log` 与 Nacos 服务列表）；② 前端 `modulePath` 与网关路由 `Path` 外部前缀不一致（以 `list`/`split` 返回的 `modulePath` 为准，不要手猜 `/<服务名>`）；③ 网关配置本次改过但没重启网关（检查路由/knife4j 变更后用 `--restart-gateway` 重启网关）；④ Nacos `gateway.yml` 覆盖了 `routes` 列表且未加新模块（按 `warnings` 提示合入 Nacos `gateway.yml` 后发布并刷新网关） |
| single 新建子模块后接口 404（Mapper 注入报错或 Controller 未注册） | ① 没有重启 `run`；② `RunApplication` 的 `@MapperScan` 没覆盖新子模块 Mapper 包（运行 `module_manager.py ensure --module-key <key> --project-root <single根>` 自动补齐后重编译重启）；③ `run/pom.xml` 未加该子模块依赖（运行 `list` 看 `registeredInRunPom` 应为 true） |
| single 前端调新子模块接口 404 或权限 403 | 新子模块请求前缀没对齐：确认模块在 `application-taybct.yml` 的 `taybct.serve.<key>.context-path`（默认 `/module-<key>/`），前端 `gen_frontend.py --module-path` 与 `menu_sql.py --url-prefix` 都传了执行清单的 `g.modulePath` / `g.urlPrefix`（`run` 组才是空字符串）；已生成旧 api 或旧权限时改前缀重生成并刷 Redis 权限缓存 |
| knife4j 文档页看不到新模块接口分组 | 检查网关 `knife4j.gateway.*.service-config` 是否已含该 `serviceName`（脚本已自动补齐则确认网关已重启加载配置）、服务是否已在 Nacos 上线、或网关文档配置是否放在 Nacos `gateway.yml`（按 `<serviceName>-openapi-snippet.yml` 合入并发布） |
| 各模块的 `model.json` 或建表 SQL 互相覆盖 | 手动循环调用时漏传了 `--work-dir` 或 `--sql-name`。务必按 `split` 输出的每组 `workDir` 与 `sqlName` 传参（或 `gen_backend.py` 已内置对通用 `spec.json` 文件名自动用模块 key 命名 SQL 的兜底） |
| 前端接口调到了 `module-business` 而不是新模块 | `gen_frontend.py` 没传 `--module-path "<g.modulePath>"`，或传了 `cloud` 但没指定模块路径导致默认成 `/module-business`。按该组 `modulePath` 重新生成 api 文件（或改 `src/api/<camel>/<camel>.ts` 里的 `modulePath`） |
