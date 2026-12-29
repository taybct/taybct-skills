# 阿里规范排版说明

`scripts/format.py` 负责把模板渲染出的原始文件整理为符合阿里巴巴 Java 开发规范（核心排版要求）与项目风格（CRLF、import 分组）的代码；`scripts/check_rules.py` 的 `STYLE-*` 项负责校验。

## 排版流水线（按顺序执行）

| 步骤 | 处理 | 说明 |
|---|---|---|
| 1 | 文本规范化 | 统一 CRLF、去行尾空白、去文件头尾空行、连续空行压缩为 1 行 |
| 2 | Javadoc 规范化 | 星号后补空格（`*文字` → `* 文字`），同一 Javadoc 块内 `@param` 名称列按最长名称对齐 |
| 3 | import 整理 | 去重；删除未使用 import（非通配符、正文无 simple name 引用）；分组排序：`import static`（若有）→ 第三方（非 `java.`/`javax.`，字母序）→ 空行 → `java.*`/`javax.*`（字母序）；通配符 import 保留 |
| 4 | Eclipse JDT Formatter | 4 空格缩进（禁止 Tab）、行宽 120、CRLF、空行最多 1 行、不重排注释、单行 if/for/while 强制换行 |
| 5 | 超长注解换行 | 单行注解超过 120 字符时按顶层逗号拆参数，续行相对注解缩进 8 空格 |
| 6 | 收尾 | 再次去尾空白/压缩空行，保证文件末尾单个换行 |
| 7 | Mapper XML | 标签行按层级 4 空格重排；DOCTYPE 与纯文本行（SQL 片段）保持原缩进；统一 CRLF、无 Tab |

> 实现注意：所有文件读写均使用字节方式（`read_bytes/write_bytes`），避免 Python 文本模式在 Windows 上把 `\n` 再次翻译为 `\r\n` 产生 `\r\r\n`；JdtFmt 内部对 JDT 输入统一使用 LF 并把 `Document` 行分隔符显式设为 `\n`，输出再转回 CRLF。

## JDT 关键配置（`scripts/java/JdtFmt.java`）

- `FORMATTER_TAB_CHAR = JavaCore.SPACE`、`TAB_SIZE=4`、`INDENTATION_SIZE=4`
- `FORMATTER_LINE_SPLIT = 120`
- `FORMATTER_NUMBER_OF_EMPTY_LINES_TO_PRESERVE = 1`
- `FORMATTER_BLANK_LINES_AFTER_PACKAGE = 1`、`BEFORE_IMPORTS = 1`、`AFTER_IMPORTS = 1`
- 注释格式化全部 `DISABLED`（Javadoc 由脚本处理）
- `KEEP_SIMPLE_IF/FOR/WHILE/DO_WHILE/GETTER_SETTER_ON_ONE_LINE = "false"`（无大括号单行代码强制展开）
- 依赖与编译产物缓存在 `~/.workbuddy/.cache/spring-taybct-mybatisx-maker/`（`jars/`、`classpath.txt`、`classes/`），由 `prepare_deps.py` 自动下载（FreeMarker 2.3.33 + JDT 3.33.0 及其运行时依赖，优先阿里云镜像，回退 Maven Central）

## 校验项（check_rules.py 的 STYLE-*）

FAIL 级（必须修复）：

- 存在 Tab 字符
- 存在 `\r\r\n` 重复回车（换行被二次翻译）
- 行缩进空格数不是 4 的倍数（Javadoc 星号行除外）
- 存在连续 2 个以上空行
- 存在重复 import / 未使用 import
- 文件末尾缺少换行
- 缺少类级 Javadoc 或 `@author`
- 单行 `if (...)` 无大括号
- XML 存在 Tab 或标签缩进不是 4 的倍数

WARN 级（AI 复核时判断，交付时说明）：

- 非 import/package 行超过 120 字符（`@Excel`/`@ApiLog` 等注解已自动折行；剩余为 Controller 类声明、Service 泛型方法签名等声明行，建议人工折行，示例见 `ai-review.md`）
- 模板自带通配符 import（`lombok.*`、`com.alibaba.excel.annotation.write.style.*`、`org.springframework.web.bind.annotation.*`）
- 文件非 CRLF 换行（正常排版后不应出现）

## 与旧流程的差异（已修复的坑）

| 旧问题 | 现状 |
|---|---|
| 模板输出 `= #` 换行 `{mo.params...}`（21 处）、`<foreach>`/`<id>` 跨行 | 用户已更新模板；`check_rules.py` 的 `XML-WELLFORMED` 与 `R11-XML` 兜底校验 |
| Windows 下排版后每行之间出现空行（`\r\r\n`） | 字节读写 + JdtFmt LF 归一化修复 |
| JDT 不拆分超长注解 | `wrap_long_annotations` 处理 |
| 未使用 import 残留（模板固定 import 全部类型） | `reorder_imports` 自动剔除 |
| XML DOCTYPE 与 SQL 子查询缩进被抹平 | `format_xml` 保留 DOCTYPE 与文本行原缩进 |
