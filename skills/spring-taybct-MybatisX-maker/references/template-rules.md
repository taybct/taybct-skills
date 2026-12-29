# 模板固化说明（MyBatisX Controller-Service-Mapper-MP3）

`run.py` 生成前会调用 `scripts/check_template.py` 校验模板是否已固化 12 条规则。校验不通过时**不要生成**，先按本文件修复模板（在新建的本地分支上修改，改动完成后按用户规约合远端基线分支）。

模板默认路径（从目标模块向上查找）：

```
spring-taybct-common/src/main/resources/MyBatisX/templates/Controller-Service-Mapper-MP3/
```

12 个 ftl：`domain.ftl`、`controller.ftl`、`serviceInterface.ftl`、`serviceImpl.ftl`、`mapperInterface.ftl`、`mapperXml.ftl`、`addDTO.ftl`、`updateDTO.ftl`、`queryDTO.ftl`、`queryBody.ftl`、`poiDTO.ftl`、`poiVO.ftl`。模板文件保持 **CRLF** 换行。

## 1. domain.ftl（规则 1/2/3/7/8/9/10）

文件开头（`package`、`import` 之前）加入判定块：

```ftl
<#assign allColumns = []>
<#list tableClass.pkFields as f><#assign allColumns = allColumns + [f.columnName]></#list>
<#list tableClass.baseBlobFields as f><#assign allColumns = allColumns + [f.columnName]></#list>
<#assign auditComplete = allColumns?seq_contains("id") && allColumns?seq_contains("create_user") && allColumns?seq_contains("create_time") && allColumns?seq_contains("update_user") && allColumns?seq_contains("update_time")>
<#assign hasDeleteLogic = auditComplete && allColumns?seq_contains("is_deleted")>
<#assign hasUniqueDelete = hasDeleteLogic && allColumns?seq_contains("unique_key")>
<#assign entityBaseClass = "">
<#if hasUniqueDelete>
    <#assign entityBaseClass = "UniqueDeleteLogic">
<#elseif hasDeleteLogic>
    <#assign entityBaseClass = "DeleteLogicEntity">
<#elseif auditComplete>
    <#assign entityBaseClass = "BaseEntity">
</#if>
<#assign excludeBaseColumns = ["id", "create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key"]>
<#assign domainPkFields = tableClass.pkFields>
<#assign domainBaseBlobFields = tableClass.baseBlobFields>
<#if entityBaseClass != "">
    <#assign domainPkFields = []>
    <#list tableClass.pkFields as field>
        <#if !excludeBaseColumns?seq_contains(field.columnName)>
            <#assign domainPkFields = domainPkFields + [field]>
        </#if>
    </#list>
    <#assign domainBaseBlobFields = []>
    <#list tableClass.baseBlobFields as field>
        <#if !excludeBaseColumns?seq_contains(field.columnName)>
            <#assign domainBaseBlobFields = domainBaseBlobFields + [field]>
        </#if>
    </#list>
<#else>
import java.io.Serializable;
</#if>
```

- 类声明：`entityBaseClass != ""` 时输出 `public class ${tableClass.shortClassName} extends ${entityBaseClass}<${pkType}, ${pkType}>`（`pkType` 取 `tableClass.pkFields[0].shortTypeName`，缺省 `Long`），并加 `@EqualsAndHashCode(callSuper = true)` 与 `import io.github.taybct.tool.core.bean.${entityBaseClass};`。
- 字段循环改用 `domainPkFields` / `domainBaseBlobFields`（继承时已剔除基础字段）。
- 主键字段注解末尾无条件追加 `@TableFieldDefault(handler = TableFieldDefaultPKHandler.class)`（按 `hasPkHandler` 条件 import `TableFieldDefault` 与 `TableFieldDefaultPKHandler`）。
- 普通字段注解：`columnName == "is_deleted"` 追加 `@TableFieldDefault("0")`；`columnName == "unique_key"` 追加 `@TableFieldDefault(handler = TableFieldDefaultUKHandler.class)`（条件 import `TableFieldDefaultUKHandler`）；`shortTypeName == "Object"` 追加 `@TableFieldJSON`（条件 import `io.github.taybct.tool.core.annotation.TableFieldJSON`）。

## 2. addDTO.ftl / poiDTO.ftl（规则 4/6，以及 POI 导入对象去基础字段）

在字段循环前过滤：

```ftl
<#assign excludeBaseColumns = ["id", "create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key"]>
<#assign addFields = []>
<#list tableClass.baseBlobFields as field>
    <#if !excludeBaseColumns?seq_contains(field.columnName)>
        <#assign addFields = addFields + [field]>
    </#if>
</#list>
```

`addDTO.ftl` 循环 `addFields`；`poiDTO.ftl` 同样处理（变量名 `impFields`）。

## 3. updateDTO.ftl（规则 5）

主键与非主键字段分别过滤：

```ftl
<#assign updatePkFields = []>
<#list tableClass.pkFields as field>
    <#if !excludeBaseColumns?seq_contains(field.columnName)><#assign updatePkFields = updatePkFields + [field]></#if>
</#list>
<#assign updateFields = []>
<#list tableClass.baseBlobFields as field>
    <#if !excludeBaseColumns?seq_contains(field.columnName)><#assign updateFields = updateFields + [field]></#if>
</#list>
```

## 4. queryDTO.ftl / poiVO.ftl（规则 11/12）

```ftl
<#-- queryDTO.ftl：主键与非主键均过滤 Object；poiVO.ftl 变量为 expPkFields / expFields -->
<#assign queryPkFields = []>
<#list tableClass.pkFields as field>
    <#if field.shortTypeName != "Object"><#assign queryPkFields = queryPkFields + [field]></#if>
</#list>
<#assign queryFields = []>
<#list tableClass.baseBlobFields as field>
    <#if field.shortTypeName != "Object"><#assign queryFields = queryFields + [field]></#if>
</#list>
```

## 5. mapperXml.ftl（规则 11 + 批量更新排除基础字段）

1. `<mapper>` 标签后声明：`<#assign excludeBaseColumns = ["id", "create_user", "create_time", "update_user", "update_time", "is_deleted", "unique_key"]>`。
2. `updateBatchByCondition` 的 `baseBlobFields` 循环外加 `<#if !excludeBaseColumns?seq_contains(field.columnName)> ... </#if>`（避免引用 domain 已删除的基础字段）。
3. `DTO_Condition` 中主键循环与普通字段循环各加 `<#if field.shortTypeName != "Object"> ... </#if>`。

## 6. 其他模板

`controller.ftl`、`serviceInterface.ftl`、`serviceImpl.ftl`、`mapperInterface.ftl`、`queryBody.ftl` 不需要为规则 1-12 做改动；若其中引用了 `ImpDTO.class`/`ExpVO.class` 等类名，注意模板换行不要拆断类名（曾出现过 `VueTemplateImpDTO.class` 被换行拆断的问题）。

## 7. 校验

```bash
python <skill>/scripts/check_template.py --templates <模板目录>
```

通过后（退出码 0）再执行 `run.py`。若修改了模板，重新生成一遍并确认 `check_rules.py` 为 0 FAIL。
