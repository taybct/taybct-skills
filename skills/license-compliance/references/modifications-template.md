# docs/modifications.md 模板

用途：逐条登记复制或改编自第三方的文件，满足 Apache 2.0 第 4(b)、4(c) 条的“显著标明已修改”和归属保留要求。NOTICE 会引用该文件，因此必须建立。

```markdown
# 修改说明（Modifications）

本文件记录 `[Project Name]` 中复制或改编自第三方开源项目的源码文件及其修改内容，
以遵守 Apache License 2.0 第 4(b)、4(c) 条关于保留版权声明与标注修改的要求。

## [序号]. [源项目名称]（[许可证]）

- 源项目：[Project Name]（[URL]）
- 原版权：[原文件头中的完整版权行]
- 许可证：[许可证名]（保留原始版权与许可声明）
- 文件与修改：
  - `[相对仓库根的路径]`
    - 修改内容：[一句话说明改了什么]
  - `[路径]`
    - 修改内容：[一句话]

## 当前无复制源码
[若确实没有复制/改编代码，保留本行并删除上面的条目；同时保留下面的登记模板]

## 登记模板（新增复制代码时使用）

### [序号]. [源项目名称]（[许可证]）

- 源项目：[URL]
- 原版权：[版权行]
- 许可证：[许可证]
- 文件与修改：
  - `[路径]`
    - 修改内容：[说明]
```

## 填写规则

- 只登记**复制 / 改编**的源码；通过 Maven / Gradle 引入的依赖不写进这里（依赖清单见 `THIRD-PARTY.txt`）。
- 每个文件都要能对应到真实存在的路径；文件删除后同步删除条目。
- 原版权行从上游源文件头**原样抄录**，不要重写或加工。
- 判断是否“复制”：包名/类名与上游一致、代码结构高度相似、包含上游特有私有方法或注解处理逻辑。
- 如果文件已被完全重写（上游代码已全部删除、仅剩自己的实现），不登记，但需确认确实没有残留复制片段。

## 示例条目

```markdown
## 1. Spring Framework（Apache License 2.0）

- 源项目：Spring Framework（https://github.com/spring-projects/spring-framework）
- 原版权：Copyright 2002-2024 the original author or authors.
- 许可证：Apache License 2.0（保留原始文件头）
- 文件与修改：
  - `module-core/src/main/java/org/springframework/core/codec/AbstractDataBufferDecoder.java`
    - 修改内容：maxInMemorySize 调整为 static 字段；包名保持上游路径。
```
