---
name: java-doc-checker
description: This skill should be used when the user asks to check, generate, validate, or fix JavaDoc documentation for a Java project（检查/生成/校验/修复 JavaDoc 文档、JavaDoc 生成报错或警告、注释问题、注解问题、doclint 报错、@param/@return/@throws 缺失、HTML 标签不闭合、@link/@see 引用失效、编码或 javadoc 插件配置问题）。执行顺序固定为「只读检查 → 新建修复分支 → 分支内修复与验证 → 同步远端基线 → 合并回基线分支」。适用于 Maven/Gradle 的 Java 项目，尤其是 taybct 系列多仓库项目；不适用于许可证/版权合规（用 license-compliance）、版本发版（用 spring-taybct-release）或纯业务代码重构。
agent_created: true
---

# JavaDoc 生成检查与修复

对 Java 项目执行 JavaDoc 生成检查，定位注释、注解、HTML、引用与构建配置问题；**任何修复都必须在新建的本地修复分支上完成，验证通过后同步远端基线最新代码并合并回原基线分支**。

## 适用范围与边界

- **适用**：JavaDoc 生成检查/校验；doclint 报错与警告；Javadoc 注释标签、HTML 转义、链接引用、注解与文档生成冲突（如 `@Deprecated`、`@Override`、`@param` 与 Lombok/注解处理器）、字符编码与 javadoc 插件配置。
- **不适用**：LICENSE / NOTICE / 版权头合规（用 `license-compliance`）；版本号与发版（用 `spring-taybct-release`）；与文档生成无关的业务逻辑重构。
- **多仓库**：用户一次给出多个仓库时，每个仓库独立建分支、独立验证、独立合并，不跨仓库混在一个 commit。

## 红线（必须遵守，优先级高于流程效率）

1. **禁止直接在基线分支修改项目文件**：只要准备修改任何项目文件（含 `.java`、`pom.xml`、`build.gradle`、配置文件），必须先从基线分支切出新的本地修复分支。只读检查阶段不建分支。
2. **基线分支映射固定**（详见 `references/branch-policy.md`）：`spring-taybct-tools` → `dev`；`spring-taybct-cloud` → `cloud`；`spring-taybct-single` → `single`；其余仓库按各自默认主干分支（`main` 优先，其次 `master`）。不得凭当前 checkout 的任意分支当作基线。
3. **工作区不干净时先确认**：记录 `git status --short`；已有未提交改动时只处理本次相关文件，禁止 `git add -A`，未跟踪文件一律不动（除非用户明确要求）。
4. **修复必须闭环验证**：每个修复分支都必须重新运行 JavaDoc 生成，直到 `[ERROR]` / `error:` 清零；`[WARNING]` / `warning:` 逐项修复或列明不修理由（例如第三方生成代码、历史约定），不得把未通过的结果描述为已通过。
5. **合并回基线前先同步远端**：在本地合并远端仓库对应基线分支的最新代码（`git fetch` + `git merge` 或 `rebase` 远端基线分支），确认无冲突后才合并回基线分支、提交并推送到远端。
6. **推送前确认远端与目标分支**：taybct 系列仓库常有多个远端，推送前先向用户确认推送哪个远端/分支；不擅自 push、不擅自处理冲突中的他人代码。
7. **不改动业务语义**：修 JavaDoc 时只调整注释、文档相关注解与文档生成配置；不得为消除警告而删除业务注解、改变方法签名或屏蔽 doclint（如 `-Xdoclint:none`）掩盖问题。
8. **如实报告**：任何一步失败（构建、生成、合并冲突、推送失败）都说明阶段与原因，保留现场并给出下一步建议。

## 工作流程

### 1. 只读检查与现状确认

1. 记录每个仓库的当前分支、工作区状态、构建工具与远端：
   ```bash
   python scripts/git_flow.py status --repo <repo>
   ```
2. 运行 JavaDoc 生成检查（自动识别 Maven / Gradle / `javadoc`）：
   ```bash
   python scripts/run_javadoc_check.py --repo <repo> \
       --out <工作区>/javadoc-report.md --json-out <工作区>/javadoc-report.json
   ```
   - 支持 `--tool maven|gradle|javadoc`、`--aggregate`（Maven 聚合）、`--offline`、`--log <已有日志>`（仅解析不执行）。
   - 脚本输出问题分类、文件行号、修复建议；仅用 Python 标准库。
3. 若 `0 error / 0 warning`，直接汇报检查结果，不建分支、不改文件。

### 2. 问题分类与修复方案

按 `references/javadoc-diagnostics.md` 将问题归类并制定逐项修复方案：

- **注释问题**：缺失 `@param` / `@return` / `@throws`、`@param` 名称与形参不一致、重复标签、空描述、HTML 标签未闭合或 `<` `>` `&` 未转义、`@link` / `@see` / `@linkplain` 引用失效、`{@inheritDoc}` 使用不当、非法字符、过时 `@author` / `@version`。
- **注解问题**：`@Deprecated` 与 `@deprecated` 文档不匹配、`@Override` 与 `@see` 冲突、注解处理器（如 Lombok）生成的公开 API 缺注释、文档标签与注解语义矛盾、包级 `package-info.java` 缺失。
- **构建与配置问题**：源码编码与 `docencoding` / `charset` 不一致（Windows 下中文注释常见）、`maven-javadoc-plugin` 版本或配置缺失、Gradle `javadoc` 任务 classpath 缺失、多模块聚合失败。
- **判定顺序**：先修 error，再修 warning；先修注释/注解本身，再调整构建配置；构建配置只做最小化必要修改。

### 3. 新建修复分支并修复

1. 按红线 2 确定基线分支，从基线分支创建本地修复分支，默认名 `fix/javadoc-docs`（已存在则加 `-2`、`-3`；可用 `--branch` 指定）：
   ```bash
   python scripts/git_flow.py start --repo <repo> --branch fix/javadoc-docs --apply
   ```
   `git_flow.py` 默认 dry-run 只打印命令，加 `--apply` 才执行；不允许直接把改动提交到基线分支。
2. 在修复分支上按第 2 步方案逐项修复，只改与 JavaDoc 相关的文件；保持原有缩进、换行符与编码。
3. 每完成一类问题即运行一次 `run_javadoc_check.py`，避免一次性大改引入回归。

### 4. 分支内验证

1. 重新运行 JavaDoc 生成检查：`[ERROR]` / `error:` 必须为 0，warning 已按第 2 步逐项处理或说明。
2. 按项目实际构建命令执行编译验证（Maven `mvn -B compile` / Gradle `gradle compileJava`），确认注释与注解调整未影响编译。
3. 核对 `git diff --stat` 与 `git status --short`，确认无无关文件、无构建副产物、无二进制误改。

### 5. 同步远端基线并合并回来

1. 先在本地合并远端基线分支最新代码，确认无冲突：
   ```bash
   python scripts/git_flow.py sync --repo <repo> --apply
   ```
   - 若出现冲突：保留冲突现场，逐文件判断是否与 JavaDoc 修复相关；只解决本次范围内的冲突，涉及他人代码改动先向用户报告；禁止 `git checkout --theirs` / `--ours` 粗暴覆盖。
   - 同步后再次运行 JavaDoc 检查与编译验证。
2. 切回基线分支，将修复分支合并回来（推荐 `--no-ff` 保留修复记录）：
   ```bash
   python scripts/git_flow.py finish --repo <repo> --branch fix/javadoc-docs --apply
   ```
3. 合并后在基线分支上再跑一次 JavaDoc 检查，确认最终产物无 error。
4. 只 `git add` 本次相关文件（或合并产生的改动），提交信息格式：`docs(javadoc): ...`、`fix(javadoc): ...`、`chore(javadoc): ...`。
5. 向用户确认目标远端与分支后推送；推送前再次确认已合并远端最新代码且无冲突。

## 汇报格式

交付时给出：仓库与基线分支、修复分支名、检查命令与 error/warning 前后数量、问题分类与逐项修复摘要、远端同步与合并结果（含冲突处理情况）、commit 与推送状态、未处理项及原因。

## 资源索引

- `references/javadoc-diagnostics.md` — JavaDoc 问题分类、典型报错与修复模板、注释/注解/编码/构建配置要点。
- `references/branch-policy.md` — 基线分支映射、修复分支命名、同步与合并命令、红线与冲突处理规范。
- `scripts/run_javadoc_check.py` — 自动探测构建工具、执行 JavaDoc 生成、解析诊断并输出 Markdown/JSON 报告。
- `scripts/git_flow.py` — 分支状态检查、基线推断、建分支/同步远端/合并回基线的 dry-run 与执行辅助。
