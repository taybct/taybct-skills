---
name: spring-taybct-MybatisX-maker
description: 用 spring-taybct 项目内 MyBatisX 模板（Controller-Service-Mapper-MP3，已固化 12 条规则）从数据库表生成 12 个后端 CRUD 文件（domain、controller、service 接口/实现、mapper 接口/XML、Add/Update/QueryDTO、QueryBody、POI 导入/导出对象），随后自动执行阿里规范排版（JDT 4 空格/120 列/CRLF、Javadoc、import 去重排序、XML 缩进）、12 条规则自动检查，并由 AI 按复核清单逐项检查、修复后交付。当用户说“用 MyBatisX 生成代码”“按模板生成 CRUD”“生成 t_xxx 的 domain/controller/service/mapper/DTO”“MyBatisX 生成后按阿里规范排版”“生成代码并检查”“/mybatisx-maker”时使用。
agent_created: true
---

# Spring-Taybct MyBatisX 代码生成器（生成 → 排版 → 自动检查 → AI 复核）

把「用 MyBatisX 模板生成代码 → 按 12 条规则改造 → 按阿里巴巴 Java 规范排版 → AI 再检查一遍」固化为一条可执行流水线。

## 适用范围

- **适用**：`spring-taybct`（cloud / single）业务模块中，按项目内 `MyBatisX/templates/Controller-Service-Mapper-MP3` 模板从数据库表生成后端 CRUD 全套文件；生成后完成阿里规范排版与规则/排版检查，再由 AI 复核。
- **不适用**：前端模板（`VUE3-TS-Template`、`vue-pure-admin-template`）；非 MyBatisX 的代码生成；表结构对应的领域逻辑（需人工补充）。
- `<skill>` 指本技能目录（如 `~/.workbuddy/skills/spring-taybct-MybatisX-maker`）；`python` 指可用的 Python 3.9+。

## 产物（每张表 12 个文件）

设基础包 `B`、类名 `C`（表名去 `t_` 前缀转大驼峰，如 `t_vue_template` → `VueTemplate`）：

| # | 文件 | 路径（相对模块） |
|---|---|---|
| 1 | `C.java`（domain） | `src/main/java/<B 路径>/domain/` |
| 2 | `CController.java` | `.../controller/` |
| 3 | `ICService.java` | `.../service/` |
| 4 | `CServiceImpl.java` | `.../service/impl/` |
| 5 | `CMapper.java` | `.../mapper/` |
| 6 | `CMapper.xml` | `src/main/resources/mapper/` |
| 7 | `CAddDTO.java` | `.../dto/add/` |
| 8 | `CUpdateDTO.java` | `.../dto/update/` |
| 9 | `CQueryDTO.java` | `.../dto/query/dto/` |
| 10 | `CQueryBody.java` | `.../dto/query/body/` |
| 11 | `CImpDTO.java` | `.../poi/imp/` |
| 12 | `CExpVO.java` | `.../poi/exp/` |

## 红线（优先级高于流程效率）

1. **先建分支再写入**：不得在 `cloud` / `single` 等主干/开发分支上直接写入生成结果（用户强制规约）。写入前先确认当前分支：若是基线分支，按用户规约从基线（cloud 项目从 `cloud`，single 项目从 `single`）新建本地分支并合并远端最新代码；`--dry-run` 只读预览不写项目，可不建分支。不得代为提交/推送，除非用户明确要求。
2. **关键参数必须确认**：目标模块（或项目）、数据库类型/连接/库名、表名（全部要生成的表）、基础包名、作者。用户未给出的用提问工具确认，**不得臆测表名或库**。密码不写入任何文件/交付说明（建议 `DB_PASSWORD` 环境变量或用户现场指定）。
3. **覆盖保护**：目标模块已有同名文件时 `run.py` 会中止（退出码 3）。未经用户确认不得加 `--overwrite`；提示受影响文件后再决定；**已有手工修改的文件禁止直接覆盖**。
4. **模板未固化规则不生成**：`check_template.py` 校验失败时，先按 `references/template-rules.md` 在分支上修复模板并重新校验，再生成。
5. **AI 复核不可跳过**：脚本 0 FAIL 只是门槛。交付前必须按 `references/ai-review.md` 逐项复核；发现 FAIL/语义问题必须修复并重新排版+检查+编译，**不得把未修复结果说成成功**。
6. **如实报告**：失败阶段、原因、修复建议如实说明；未执行的编译验证标为「未验证」。

## 阶段 0：确认参数（只问缺失项）

| 参数 | 如何确定 |
|---|---|
| 模块路径 `--module` | 用户给出或从项目定位业务模块，如 `spring-taybct-cloud/spring-taybct-modules/spring-taybct-module-business`（需含 `src/main/java`） |
| 模板目录 `--templates` | 默认自动查找，无需询问：从模块向上找 `spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3` |
| 数据库 | `--db-type pg|mysql`、`--host`、`--port`、`--database`、`--schema`(PG)、`--user`、`--password`/`DB_PASSWORD` |
| 表名 `--tables` | 必填，逗号分隔 |
| 基础包 `--base-package` | 默认自动从模块 `*Application.java` 的 `package` 探测（如 `io.github.taybct.module.business`） |
| 作者 `--author` | 用户指定，默认框架作者 `xijieyin` |
| 类名前缀 `--strip-prefix` | 默认 `t_`（按项目表命名约定调整） |

- 询问用提问工具（如 AskUserQuestion）；用户已明确给出的值直接采用，不复问。
- 可先查表是否存在与字段概况（`dump_model.py` 会报错提示）；不要读取无关表。

## 阶段 1：执行生成流水线

推荐先 `--dry-run` 预览（只渲染+排版+检查到缓存预览目录，不写项目），确认无误后去掉 `--dry-run` 写入模块。

```bash
python <skill>/scripts/run.py \
  --module   <模块绝对路径> \
  --tables   t_vue_template \
  --db-type  pg --host 127.0.0.1 --port 5432 --database taybct \
  --schema   public --user postgres --password <密码或走 DB_PASSWORD> \
  --author   xijieyin \
  --work-dir <可选：中间产物目录> \
  --verify   # 可选：生成后执行 Gradle compileJava
```

- Windows 下建议先把密码放进环境变量：`DB_PASSWORD=*** python ...`（不传 `--password` 时脚本读取 `DB_PASSWORD`）。
- `run.py` 依次执行：

| 步骤 | 脚本 | 说明 |
|---|---|---|
| 1 | `check_template.py` | 校验 12 个 ftl 存在且含规则 1-12 固化标记，失败即中止（退出码 2） |
| 2 | `dump_model.py` | 读 PG/MySQL 元数据（列、类型、长度、非空、注释、主键）→ `model.json` |
| 3 | `emit_model.py` + `javac` | 生成 `ModelData.java` 并编译 `Render.java` |
| 4 | `Render`（Java/FreeMarker） | 按 12 个 ftl 渲染 12 个文件（`--dry-run` 时输出到 `<work-dir>/preview`） |
| 5 | `format.py` | 阿里规范排版（Javadoc、import 整理、JDT 4 空格/120 列/CRLF、超长注解折行、XML 缩进） |
| 6 | `check_rules.py` | 12 条规则 + 排版检查 → `check-report.md` |
| 7 | 可选 `--verify` | `gradlew :spring-taybct-modules:<模块>:compileJava --offline` |

- 中间产物位置：`--work-dir`，默认 `~/.workbuddy/.cache/spring-taybct-mybatisx-maker/work/<模块名>/`（`model.json`、`files.txt`、`check-report.md`、预览/编译产物）。
- 依赖：首次运行自动由 `prepare_deps.py` 下载 FreeMarker 2.3.33 + JDT 3.33.0 依赖到 `~/.workbuddy/.cache/spring-taybct-mybatisx-maker/`（优先阿里云镜像，回退 Maven Central）。需要环境：Python 3.9+、`pg8000`（PG）或 `pymysql`（MySQL）、JDK（`java`/`javac` 在 PATH）、Gradle 项目（编译验证）。
- 退出码：`0` 成功；`1` 规则/排版检查有 FAIL（修复后重跑）；`2` 环境/模板/渲染/排版错误；`3` 目标模块存在同名文件（需 `--overwrite`，且须用户确认）。

## 阶段 2：AI 复核（必须执行）

`run.py` 完成后，**先读** `<work-dir>/check-report.md`（run.py 输出末尾会打印路径），然后严格按 `references/ai-review.md` 逐项执行：

1. **报告门槛**：FAIL 必须为 0；有 FAIL 先修复再重跑 `format.py` + `check_rules.py`。
2. **WARN 处理**：按 `ai-review.md` 分类判断（长行声明折行、模板自带通配符 import 的保留说明、QueryDTO 主键缺失说明等），在交付中写明处理结论。
3. **语义复核清单**（重点，脚本查不到）：
   - 主键类型是否为 Long（Controller 模板固定 `LongKeyConvertibleController`/`Long id`）；非 Long 或联合主键需人工改造并说明；
   - domain 继承结果（`BaseEntity` / `DeleteLogicEntity` / `UniqueDeleteLogic` / `implements Serializable`）与规则 7-9 一致、带 `@EqualsAndHashCode(callSuper = true)`；
   - Object（json/jsonb）字段在 domain 带 `@TableFieldJSON`，在 QueryDTO/ExpVO/Mapper XML `DTO_Condition` 已剔除，在 `BaseResultMap`/`Base_Column_List` 保留；
   - QueryDTO 字段名与 XML 中 `mo.params.xxxQueryDTO.*`、`xxxSelection`、`_ge/_le` 完全对应；
   - Controller 路由 `/v1/<类名小驼峰>` 是否符合当前模块网关/前端路径约定；
   - 模块装配（`@AutoConfiguration`+`@Service` 是否在启动类扫描包；模块若用 `AutoConfiguration.imports` 显式注册则检查是否需补登记）；
   - 注释/`remark` 质量（空注释 fallback 为列名时提示补数据库注释）、`@Excel` 中文列名、`@author`/`@since`；
   - `git status` 仅包含预期新增/修改文件；覆盖旧文件时人工核对 diff。
4. **编译验证**：`--verify` 未执行或失败时，在项目根运行
   `./gradlew :spring-taybct-modules:spring-taybct-module-business:compileJava --offline`（Windows 用 `gradlew.bat`）；只允许模板自带的 unchecked 提示。
5. **复查**：手工修改后必须重新执行排版与检查直到 0 FAIL（命令见 `ai-review.md` 第四步）。

## 阶段 3：交付

输出简洁的交付清单：

```
📦 生成结果（表：t_xxx → Xxx，基础包 io.github.taybct.module.business）
- [x] 12 个文件已生成（列出或按目录归类）
- [x] 阿里规范排版完成（JDT 4 空格/120 列/CRLF、Javadoc、import、XML）
- [x] 规则检查：PASS a / FAIL 0 / WARN b（WARN 处理结论：...）
- [x] AI 复核：语义清单已逐项确认（异常项及处理：...）
- [x] 编译验证：成功 / 未验证（原因）
- 已知限制/手工调整：...（如非 Long 主键改造、未折行的长声明行、模板自带通配符 import、需补的注释与路由前缀）
- 后续建议：补充菜单/权限、完善业务逻辑、前端页面可用 VUE3-TS 模板
```

## 故障排查

| 现象 | 处理 |
|---|---|
| `模板校验未通过` | 按 `references/template-rules.md` 在分支上补齐 ftl 标记；校验 `python <skill>/scripts/check_template.py --templates <目录>` |
| `未找到模板目录` | 用 `--templates` 指定 `Controller-Service-Mapper-MP3` 目录（确认模块能向上找到 `spring-taybct-common`） |
| 依赖下载失败 | 重跑 `python <skill>/scripts/prepare_deps.py`；确认可访问 `maven.aliyun.com` 或 `repo1.maven.org`；可用 `--cache-dir` 指定缓存目录 |
| `dump_model` 连接失败 | 确认数据库已启动、库名/账号/密码/端口正确；PG 默认 5432、schema `public`；MySQL 需 `pip install pymysql` |
| `未支持的数据库类型` 警告 | 该列被跳过，生成后需人工在 domain/DTO/XML 补字段（或扩展 `dump_model.py` 的类型映射） |
| 目标模块同名文件冲突（退出码 3） | 向用户列出冲突文件并确认；确认覆盖才加 `--overwrite`；已有手工修改的文件先备份/合并 |
| 排版后代码异常/格式未生效 | 确认 `java`/`javac` 可用；重跑 `format.py --files <work-dir>/files.txt`；JDT 失败信息会打印在 stderr |
| 编译失败 | 按 gradle 报错定位；常见原因为非 Long 主键、缺少依赖模块、表字段名与 Java 关键字冲突 |
| 规则检查 FAIL | 看 `check-report.md` 的规则编号 → 对照 `references/rules.md` 修复；规则类问题优先检查模板/表结构是否超出模板预期 |

## 参考文件

- `references/rules.md`：12 条规则、继承判定、类型映射、12 个产物路径、模板变量约定。
- `references/ai-review.md`：生成后 AI 复核清单、WARN/语义问题处理方式、常见修复示例、复查命令。
- `references/template-rules.md`：模板固化要求（`check_template.py` 校验失败时按此修复 ftl）。
- `references/alibaba-format.md`：阿里规范排版流水线、JDT 配置、STYLE 校验项、缓存与依赖。
- `scripts/`：`run.py`（总控）、`dump_model.py`、`emit_model.py`、`java/Render.java`、`format.py`、`java/JdtFmt.java`、`check_rules.py`、`check_template.py`、`prepare_deps.py`。
