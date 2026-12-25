# JavaDoc 问题分类与修复手册

按「注释问题 → 注解问题 → 编码/构建配置」的顺序排查与修复；先清 error，再处理 warning。所有修复只改文档与文档生成配置，不改变业务语义。

## 1. 注释问题（doclint 最常见）

| 典型报错 | 原因 | 修复方式 |
|---|---|---|
| `no @param` / `no @return` / `no @throws` | 公开方法缺少对应标签 | 补全 `@param <name> <描述>`、`@return <描述>`；受检异常补 `@throws <Exception> <说明>`。返回 `void` 不写 `@return`；无参方法不写 `@param` |
| `@param xxx is not found` / `parameter not found` | 标签名与形参不一致（常见重命名后漏改） | 按方法签名改回正确形参名，或修正文档描述 |
| `unknown tag: @xxx` | 自定义/拼错标签 | 改用标准标签（`@param` `@return` `@throws` `@see` `@since` `@deprecated` `@link` `@inheritDoc`）；确需自定义标签则配置 `-tag` |
| `bad use of '>'` / `malformed HTML` / `unclosed tag` / `self-closing element not allowed` | 注释里出现 `<T>`、`<br/>`、`list<T>` 等未转义 HTML | 用 `{@code List<String>}` / `{@literal <T>}` 包裹，或转义为 `&lt;` `&gt;` `&amp;`；换行用 `<br>`（非 `<br/>`）；列表用 `<ul><li>...</li></ul>` |
| `reference not found` / `cannot find symbol` (`@link` / `@see` / `@throws`) | 链接目标类、方法或字段不存在/未导入 | 使用全限定名或正确导入；链接重载方法需写完整签名如 `{@link #foo(String, int)}`；`@link` 到外部类需保证 javadoc classpath 可见 |
| `no comment` / `missing documentation` | 公开类或成员缺注释 | 补简洁准确的中文/英文描述，避免复制粘贴空话；`package-info.java` 缺失时补包说明 |
| `@throws` 与 `throws` 声明不符 | 补了未声明的受检异常或漏写运行时异常说明 | 受检异常必须与 `throws` 一致；运行时异常可写但须与实现一致 |
| `{@inheritDoc}` 报错 | 父接口/父类无对应文档或目标不可见 | 在父级补文档，或改为直接描述，不强行使用 `{@inheritDoc}` |

### 注释修复模板

```java
/**
 * 根据主键查询用户，不存在时返回 {@code null}。
 *
 * @param id 用户主键，不能为 {@code null}
 * @return 用户对象；不存在时返回 {@code null}
 * @throws IllegalArgumentException 当 {@code id} 小于等于 0 时抛出
 * @since 1.0.0
 */
public User getById(Long id) { ... }
```

要点：
- 第一句是摘要，句末带句号；标签按 `@param` → `@return` → `@throws` → `@see` / `@since` 顺序。
- 类型参数、泛型、`<`、`>` 统一用 `{@code ...}` 或 `{@literal ...}`，不要裸写 HTML 敏感字符。
- 不要在 JavaDoc 里写未闭合的 `<p>`（可用 `<p>描述` 或闭合 `</p>`），不要写自闭合标签 `<br/>`、`<img .../>`。
- 方法注释中的 `@param` 数量与形参一一对应；构造函数同理。

## 2. 注解相关问题

| 现象 | 原因 | 修复方式 |
|---|---|---|
| `@Deprecated` 但缺少 `@deprecated` 文档（或提示 deprecated item not documented） | Java 9+ doclint 要求 `@Deprecated` 注解配套 `@deprecated` 标签 | 同时保留 `@Deprecated` 注解并补 `/** @deprecated 改用 {@link #newMethod()}，将于 x.y 移除 */`；不要把注解删掉 |
| `@deprecated` 标签存在但缺 `@Deprecated` 注解 | 文档与注解不一致 | 补 `@Deprecated` 注解（或按项目约定移除孤立标签），二者保持同步 |
| `@Override` 方法报错 `no comment` / `@see` 冲突 | 若父类有文档，javadoc 默认继承；父类无文档或被 `-Xdoclint` 严格检查时会报缺注释 | 在父接口/父类补文档，或在子类补完整注释；`@Override` 与 `@see` 同时指向父方法时避免重复矛盾描述 |
| Lombok（`@Getter` / `@Setter` / `@Builder` / `@Data`）生成的公开方法缺文档或 `@param` 不匹配 | 注解处理器生成代码不携带源码注释 | 优先配置 `lombok.config` 的 `lombok.addJavadocGeneratedBy` / 或使用 `delombok` 生成 javadoc 源；对关键公开 API 显式书写方法而非依赖生成；不要为消警关闭 doclint |
| `@param` 与 Kotlin/记录类（record）组件、`@NonNull` 等注解冲突 | 注解与形参名之间插入注解导致标签解析偏差 | 按实际形参名核对标签；record 用 `@param` 对应组件名 |
| `@see` / `@link` 指向被 `@Deprecated` 或包私有元素 | 可见性不足 | 改为可见的公开 API 或补正确引用 |
| `@FunctionalInterface`、`@SafeVarargs` 等注解导致文档警告 | 注解与文档描述矛盾（如未说明泛型可变参） | 补 `@param` 说明与 `@SafeVarargs` 语义一致的文档 |

原则：**注解只做同步与补齐，不删除业务注解**（如 `@Deprecated`、`@Override`、`@Transactional`、`@Nullable`），不通过删注解来「让检查通过」。

## 3. 编码、HTML 与构建配置

### 3.1 中文注释乱码 / 非法字符

Windows 下常见问题：`unmappable character for encoding GBK`、`illegal character: '\uXXXX'`、生成的 HTML 中文乱码。

- 源码文件统一 UTF-8；不要批量转码二进制文件。
- Maven `maven-javadoc-plugin` 明确编码：

```xml
<plugin>
    <groupId>org.apache.maven.plugins</groupId>
    <artifactId>maven-javadoc-plugin</artifactId>
    <version>3.6.3</version>
    <configuration>
        <encoding>UTF-8</encoding>
        <docencoding>UTF-8</docencoding>
        <charset>UTF-8</charset>
        <source>8</source>
    </configuration>
</plugin>
```

- `run_javadoc_check.py` 默认传 `-Ddoclint=all -Dcharset=UTF-8 -Ddocencoding=UTF-8`；如项目源码本身非 UTF-8，用 `--encoding` 指定实际编码。

### 3.2 Gradle

```groovy
tasks.withType(Javadoc).configureEach {
    options.encoding = 'UTF-8'
    options.charSet = 'UTF-8'
    options.docEncoding = 'UTF-8'
    options.addStringOption('Xdoclint:all', '-quiet')
}
```

- 多模块或依赖项目报 `package xxx does not exist` 时，先检查 `javadoc.classpath` 是否包含所需依赖，而不是忽略错误。
- 不要使用 `-Xdoclint:none` / `failOnError = false` 掩盖问题。

### 3.3 其他构建相关坑

- **JDK 版本差异**：JDK 8 的 doclint 默认严格；JDK 9+ 对 `@Deprecated` / HTML 检查更严；按项目实际 JDK 修复，不降低标准。
- **多模块聚合**：Maven 用 `mvn javadoc:aggregate` 检查跨模块引用；单模块 `mvn javadoc:javadoc` 通过不代表聚合通过。
- **生成代码/target 目录**：`target/generated-sources` 中的自动生成代码报错时，先判断是否应排除该目录或修正生成模板；不要手改生成产物。
- **包信息**：需要包级文档时在对应包下新建 `package-info.java`，写 `/** 包职责说明 */ package com.example.xxx;`。

## 4. 修复验收标准

1. `run_javadoc_check.py` 报告 `error = 0`；warning 已逐项修复或有明确、可汇报的豁免理由。
2. Maven `mvn -B compile` / Gradle `gradle compileJava` 编译通过。
3. `git diff` 只包含与 JavaDoc 相关的注释、文档注解或 javadoc 构建配置改动，无业务代码逻辑变更、无二进制或构建副产物。
4. 合并远端基线最新代码并合并回基线分支后，在基线分支上再次验证 `error = 0`。
