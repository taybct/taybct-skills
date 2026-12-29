# 生成后 AI 复核清单

脚本（`check_rules.py`）只能验证 12 条规则与基础排版；**AI 必须在交付前再逐项复核一遍**，因为模板渲染存在语义盲区（主键类型、模块路由、注释质量、WARN 项等）。复核必须基于实际读到的生成文件，不得凭"检查 PASS"直接交付。

## 输入物

- `check-report.md`：位于 run.py 输出的 `work-dir`（默认 `~/.workbuddy/.cache/spring-taybct-mybatisx-maker/work/<模块名>/check-report.md`），run.py 执行结束时会打印绝对路径。
- `model.json`：同目录，记录表结构、字段类型、主键、注释。
- 目标模块中刚生成的 12 个文件（每表一套）。

## 第一步：处理脚本报告（硬性门槛）

1. 报告 `FAIL` 条数必须为 **0**；有 FAIL 时：
   - 先读 FAIL 描述定位（规则号 → 见 `rules.md`）；若为规则类 FAIL，优先检查模板是否被改动或表格结构超出模板预期（如主键列被规则排除导致 R1 跳过属正常），必要时修复模板/生成文件。
   - 修复后重新执行排版与检查（见第四步命令），直到 0 FAIL。不得只改报告不改代码。
2. `WARN` 逐条判断并在最终交付中说明结论：
   - **长行（声明/表达式 > 120）**：通常是 Controller 类声明 `implements LongKeyConvertibleController<...>` 与 Service 接口/实现的泛型方法签名。处理方式二选一：
     - 按阿里规范手工折行（推荐，示例见下文"常见修复示例"）；
     - 若用户接受现状，交付时明确列出未处理的长行。
   - **通配符 import**（`lombok.*`、`com.alibaba.excel.annotation.write.style.*`、`org.springframework.web.bind.annotation.*`）：模板自带。默认保留并在交付中说明；仅当用户明确要求严格规范时改为显式 import（同时应评估是否回写模板）。
   - **QueryDTO 缺少主键字段**：通常是审计字段规则把 `id` 当作基础字段移除后的正常现象，确认 Controller/XML 中的按 id 查询走 `params.id` 而不是 `QueryDTO.id` 即可。
   - **文件非 CRLF 换行**：项目约定 CRLF；若出现说明排版未成功，重跑 `format.py`。

## 第二步：语义复核清单（逐项执行）

- [ ] **主键类型与 Controller 模板匹配**
  - 从 `model.json` 看主键列的 `shortTypeName`：只有 `Long`（BIGINT）时 `LongKeyConvertibleController`、`@PathVariable Long id`、`JSONObject.of("id", id)` 才匹配。
  - 主键为 String/Integer/UUID 或**联合主键**时，Controller/Mapper/Service 的 `Long` 泛型需人工改造（改为对应 `XxxKeyConvertibleController`/主键类型），并在交付中说明为手工调整项。
- [ ] **继承与 @EqualsAndHashCode**
  - 打开 domain：`public class C extends BaseEntity<Long, Long>` / `DeleteLogicEntity` / `UniqueDeleteLogic` 或 `implements Serializable`，与规则 7/8/9 的判定一致；`@EqualsAndHashCode(callSuper = true)` 存在；基础字段（id/createUser/.../uniqueKey）若出现在 domain 应报错修复。
- [ ] **Object（json/jsonb）字段四处一致性**
  - domain：字段保留且带 `@TableFieldJSON`；
  - QueryDTO：无该字段、无 `xxxSelection`；
  - ExpVO：无该字段；
  - Mapper XML 的 `DTO_Condition`：无该字段的 `<if>`/`<foreach>` 条件（`BaseResultMap`、`Base_Column_List` 保留 json 列属正常）。
- [ ] **DTO 基础字段与校验**
  - AddDTO/UpdateDTO/ImpDTO 不含 7 个基础字段；
  - 非空（NOT NULL）varchar 字段有 `@NotBlank` + `@Size`/`@Length`；非空其他类型有 `@NotNull`；字段长度来自 varchar 定义；
  - `serialVersionUID` 为 `private static final long`，`convertedBean` 等模板固定成员仍在。
- [ ] **QueryDTO / QueryBody / Mapper XML 参数一致性**
  - QueryDTO 字段名与 XML 中 `mo.params.xxxQueryDTO.<field>` 一致；日期/时间字段成对出现 `_ge`/`_le`；`isDeleted` 默认值 `= 0` 仍存在；
  - `<if test>` 中字符串字段带 `!= ''` 判断；`<foreach>` 的 collection 与 `xxxSelection` 对应；
  - `namespace` 等于 Mapper 接口全限定名；`BaseResultMap` 的 property/column 与 domain 字段一致。
- [ ] **Controller 路由与注解**
  - `@RequestMapping("/v1/{类名小驼峰}")` 是否符合当前模块网关/前端的路径约定（例如 system 模块是 `/v1/system/...` 之类；不一致时向用户确认是否需要加模块前缀）。
  - `@Tag`、`@Operation`、`@ApiLog` 描述中 `tableClass.remark` 是否可读（备注为空时 fallback 成了列名/类名）。
- [ ] **Spring 装配与扫描**
  - `ServiceImpl` 同时有 `@AutoConfiguration` 与 `@Service`，且位于启动类扫描包下（如 `io.github.taybct.module.business`）；模块若使用 `AutoConfiguration.imports` 显式注册，检查新 ServiceImpl 是否需要补登记；
  - Controller 依赖 `final IExcelService excelService` 由 `@RequiredArgsConstructor` 注入，确认模块内存在 `IExcelService` Bean（`BusinessModuleConfig` 已提供则无需处理）。
- [ ] **注释与可读性**
  - 字段/表注释为空时 fallback 为列名（如 `@Schema(description = "json_type")`）——提示用户补充数据库注释后重新生成，或手工改 remark；
  - 类 Javadoc 的 `@author` 与 `@since` 符合用户指定的作者/时间；
  - `@Excel(name = ...)` 的列名是否为业务期望的中文名。
- [ ] **Java 命名与保留字**
  - 列名转驼峰后与 Java 关键字/模板成员冲突（如列名 `class`、`serial_version_uid`）时必须人工改名；`string`、`date` 等作为字段名合法（`String string`、`LocalDate date` 可编译）。
- [ ] **文件数量与范围**
  - 每张表 12 个文件，`git status` 只应包含预期新增文件；不得误改模块已有文件。
  - 覆盖了旧文件（`--overwrite`）时需人工核对 diff，确认丢失的定制逻辑已恢复。

## 第三步：编译验证

- 若 run.py 已带 `--verify`：核对输出中「编译结果: 成功」，失败时按 gradle 报错定位修复。
- 未带 `--verify` 时，由 AI 在项目根执行（Gradle 离线）：
  ```bash
  ./gradlew :spring-taybct-modules:spring-taybct-module-business:compileJava --offline
  ```
  （Windows cmd：`gradlew.bat :spring-taybct-modules:spring-taybct-module-business:compileJava --offline`）
- 编译通过只允许模板自带的 unchecked 警告（如 `ServiceImpl` 的泛型强转）；其他警告/错误需修复或说明。

## 第四步：复查命令

修复生成文件或手工调整后，必须重新排版 + 检查（work-dir 用本次 run.py 的目录）：

```bash
python <skill>/scripts/format.py --files <work-dir>/files.txt
python <skill>/scripts/check_rules.py --model <work-dir>/model.json \
    --java-root <模块>/src/main/java --xml-root <模块>/src/main/resources
```

或直接重跑（会重新渲染覆盖，`--overwrite` 需用户确认）：

```bash
python <skill>/scripts/run.py --module <模块> --tables <表> ... --overwrite --verify
```

## 常见修复示例

**长行折行（Controller 类声明）**

```java
public class VueTemplateController implements
        LongKeyConvertibleController<VueTemplate, IVueTemplateService, VueTemplateQueryBody,
                VueTemplateAddDTO, VueTemplateUpdateDTO> {
```

**长行折行（Service 接口/实现泛型方法）**

```java
<UM extends ModelConvertible<? extends VueTemplate>,
        QM extends ModelConvertible<? extends VueTemplate>>
boolean update(UpdateModel<VueTemplate, UM, QM> model);
```

**主键非 Long 时**：Controller 改实现 `StringKeyConvertibleController`（或项目提供的对应主键控制器），`delete`/`detail` 的 `Long id` 改为对应主键类型；`@TableFieldDefault(PKHandler)` 与 `@JsonSerialize(ToStringSerializer)` 保留由模板/框架处理。

**字段注释 fallback**：优先在数据库补 `COMMENT` 后重新执行 `dump_model`/生成；临时可手工改 domain/DTO 的 `@Schema`、`@Excel` 与 Javadoc 描述（改完后需再跑一次 check 确认未引入规则问题）。
