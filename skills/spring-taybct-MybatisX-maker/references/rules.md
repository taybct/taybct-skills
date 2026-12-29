# 规则清单（12 条固化规则 + 类型映射）

本文件记录「用 MyBatisX 模板生成 spring-taybct 业务代码」固化下来的全部规则、判定逻辑和检查项。模板层面已固化（见 `template-rules.md`），`scripts/check_rules.py` 负责生成后的自动校验。

## 一、12 条规则

| 编号 | 规则 | 模板落点 | 自动检查项 |
|---|---|---|---|
| 1 | domain 主键字段加 `@TableFieldDefault(handler = TableFieldDefaultPKHandler.class)` | `domain.ftl` 主键循环 | `R1` |
| 2 | `is_deleted` 字段加 `@TableFieldDefault("0")` | `domain.ftl` 普通字段循环（columnName == is_deleted） | `R2` |
| 3 | `unique_key` 字段加 `@TableFieldDefault(handler = TableFieldDefaultUKHandler.class)` | `domain.ftl` 普通字段循环（columnName == unique_key） | `R3` |
| 4 | `XxxAddDTO` 移除 `id、createUser、createTime、updateUser、updateTime、isDeleted、uniqueKey` | `addDTO.ftl` `excludeBaseColumns` 过滤 | `R4` |
| 5 | `XxxUpdateDTO` 移除上述 7 个基础字段 | `updateDTO.ftl` `excludeBaseColumns` 过滤 `updatePkFields`/`updateFields` | `R5` |
| 6 | `XxxImpDTO` 移除上述 7 个基础字段 | `poiDTO.ftl` `excludeBaseColumns` 过滤 | `R6` |
| 7 | domain 含全部 5 个审计字段（id/create_user/create_time/update_user/update_time）→ `extends BaseEntity<T, T>`，删除基础字段并加 `@EqualsAndHashCode(callSuper = true)` | `domain.ftl` `entityBaseClass` 判定 | `R7` |
| 8 | 审计字段齐全 + `is_deleted` → `extends DeleteLogicEntity<T, T>` | 同上 | `R8` |
| 9 | 审计字段齐全 + `is_deleted` + `unique_key` → `extends UniqueDeleteLogic<T, T>` | 同上 | `R9` |
| 10 | domain 中 Java 类型为 `Object` 的字段（数据库 json/jsonb）加 `@TableFieldJSON` | `domain.ftl` 字段注解（shortTypeName == "Object"） | `R10` |
| 11 | `XxxQueryDTO` 不包含 Object 类型字段（json/jsonb）；`XxxMapper.xml` 的 `DTO_Condition` 同步删除这些字段的查询条件 | `queryDTO.ftl`、`mapperXml.ftl` 过滤 `shortTypeName != "Object"` | `R11-DTO`、`R11-XML` |
| 12 | `XxxExpVO`（POI 导出对象）不包含 Object 类型字段（json/jsonb） | `poiVO.ftl` 过滤 `shortTypeName != "Object"` | `R12` |

### 继承判定细节（规则 7/8/9）

- 判定所用列集合 = 主键列 ∪ 非主键列（`pkFields + baseBlobFields`），即表的全部列。
- 5 个审计字段：`id`、`create_user`、`create_time`、`update_user`、`update_time`。缺任意一个都不继承，domain 用 `implements Serializable` 并保留全部字段（此时 1/2/3/10 的字段级注解仍然生效）。
- 继承时基础字段从 domain 中移除（规则 4 的 7 个列名集合：`id, create_user, create_time, update_user, update_time, is_deleted, unique_key`）。
- 继承泛型实参取主键 Java 类型：`${entityBaseClass}<pkType, pkType>`（`pkType` 取第一个主键列的 shortTypeName，缺省 `Long`）。
- 规则 12 之后，Add/Update/Imp DTO **仍保留** Object 字段（规则只要求 QueryDTO / ExpVO / Mapper 条件剔除）。
- QueryDTO 仍保留基础字段（如 id、createTime 等）供查询使用，仅剔除 Object 类型字段；被剔除的主键/字段也不再生成 `xxxSelection`。
- 规则 11 的 XML 处理只影响 `DTO_Condition`；`Base_Column_List`、`BaseResultMap` 仍保留 json 列（查询返回需要）。

## 二、类型映射

| 数据库类型（PG / MySQL 常见） | jdbcType | Java 类型 | 备注 |
|---|---|---|---|
| bigint / int8 | BIGINT | Long | 加 `@JsonSerialize(using = ToStringSerializer.class)` |
| integer / int / int4 / serial | INTEGER | Integer | |
| smallint / int2 / tinyint / mediumint | SMALLINT | Integer | |
| numeric / decimal | DECIMAL | BigDecimal | import `java.math.BigDecimal` |
| real / float / float4 | REAL | Float | |
| double precision / double / float8 | DOUBLE | Double | |
| varchar / char / bpchar | VARCHAR / CHAR | String | varchar 带长度 → `@Size`/`@Length` 校验 |
| text / longtext 等 | VARCHAR | String | 长度 0，不生成 `@Size` |
| json / jsonb | OTHER | Object | domain 加 `@TableFieldJSON`；Query/Exp/XML 条件剔除 |
| boolean / bool | BOOLEAN | Boolean | |
| date | DATE | LocalDate | `@DateTimeFormat`/`@JsonFormat`（YYYY_MM_DD） |
| timestamp / datetime / timestamptz | TIMESTAMP | LocalDateTime | 同上（YYYY_MM_DD_HH_mm_ss） |
| time | TIME | LocalTime | |
| bytea / blob / binary | BINARY | byte[] | |
| uuid | VARCHAR | String | |

- 字段名：下划线转小驼峰（`create_user` → `createUser`，`json_type` → `jsonType`）。
- 类名：表名去掉 `--strip-prefix`（默认 `t_`）后转大驼峰（`t_vue_template` → `VueTemplate`）。
- 列注释为空时 fallback 为列名（`@Schema`/`@Excel`/Javadoc 会显示列名，复核时提示补注释）。
- 未识别的数据库类型会被跳过并打印 `[warn] table.col: 未支持的类型`，生成后需人工补字段。

## 三、生成的 12 个文件（基础包 `B`，类名 `C`）

| 模板 | 输出位置 | 类名 |
|---|---|---|
| domain.ftl | `src/main/java/<B 路径>/domain/` | `C.java` |
| controller.ftl | `.../controller/` | `CController.java` |
| serviceInterface.ftl | `.../service/` | `ICService.java` |
| serviceImpl.ftl | `.../service/impl/` | `CServiceImpl.java` |
| mapperInterface.ftl | `.../mapper/` | `CMapper.java` |
| mapperXml.ftl | `src/main/resources/mapper/` | `CMapper.xml` |
| addDTO.ftl | `.../dto/add/` | `CAddDTO.java` |
| updateDTO.ftl | `.../dto/update/` | `CUpdateDTO.java` |
| queryDTO.ftl | `.../dto/query/dto/` | `CQueryDTO.java` |
| queryBody.ftl | `.../dto/query/body/` | `CQueryBody.java` |
| poiDTO.ftl | `.../poi/imp/` | `CImpDTO.java` |
| poiVO.ftl | `.../poi/exp/` | `CExpVO.java` |

## 四、模板变量约定（Render.java 的模型）

- `tableClass`：`tableName / shortClassName / fullClassName / remark / pkFields / baseFields / baseBlobFields / allFields / importList`。
  - `pkFields` = 主键列；`baseFields` 与 `baseBlobFields` 约定为「全部非主键列」（模板 DTO 循环与 `allColumns` 判定依赖此约定）；`allFields` = 主键 + 非主键（按表原始列顺序）。
  - 字段属性：`columnName / fieldName / jdbcType / shortTypeName / nullable / columnLength / remark`。
- 包引用对象 `{packageName, fileName}`：`domain`、`poiVO`、`poiDTO`、`addDTO`、`updateDTO`、`queryDTO`、`queryBody`、`mapperInterface`、`serviceInterface`，以及各模板自己的 `baseInfo`。
- `author`、`baseService`（空串表示不额外继承）。
