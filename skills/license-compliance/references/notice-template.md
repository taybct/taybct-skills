# NOTICE 模板

文件名必须为 `NOTICE`（全大写、无扩展名），放在仓库根目录并随 jar 打入 `META-INF/NOTICE`。下面方括号内容按项目实际替换。

```markdown
# NOTICE file for [Project Name] (v[版本，与 pom 一致])

## Copyright Information
Copyright (c) [年份，如 2025-2026], [归属名称] ([归属链接，如 https://github.com/taybct]).

This software is licensed under the Apache License, Version 2.0.
See the LICENSE file for details.

## Source Code Derived from Third-Party Projects
[没有复制源码时整段可省略；有则逐条登记]
- [文件名]
  - Source: [上游项目名] ([URL])
  - Copyright [原版权年份] [原版权人]
  - License: [许可证名，如 Apache License 2.0]
  - Modifications: [一句话修改点]
  - See docs/modifications.md for details.

## Dependencies
This project declares third-party dependencies via Maven (or Gradle).
Dependencies are declared and resolved by the build tool; their source code is not
bundled into this source repository.
Exact dependency names, versions, and licenses are listed in THIRD-PARTY.txt,
which is regenerated explicitly with:
    mvn license:aggregate-add-third-party

## Modifications to Included Components
Modifications to included components (if any) are documented in ./docs/modifications.md.

## Trademarks
[可选] All third-party names, trademarks, and product names are the property of
their respective owners.
```

## 填写规则（自检）

- [ ] 版本号与根 `pom.xml` 的 `<version>` 一致，且不写死依赖版本号（依赖版本交给 `THIRD-PARTY.txt`）。
- [ ] 版权链接域名与 pom 的 `<url>` / `<scm>` 一致（全仓库统一，不要一半 Gitee 一半 GitHub）。
- [ ] 提及的 `docs/modifications.md` 文件真实存在。
- [ ] 双许可证写全（如 Logback：EPL 1.0 / LGPL 2.1）。
- [ ] 不写“dependencies are included in the distribution”，除非确实打 fat jar 分发依赖。
- [ ] 不包含个人手机号、手机号邮箱；开发者联系方式放在 pom `<developers>`，是否公开由本人决定。
- [ ] 不用 `NOTICE` 替代 `LICENSE` 全文。
