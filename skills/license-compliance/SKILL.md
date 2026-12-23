---
name: license-compliance
description: This skill should be used when the user asks to audit, check, or fix a project's LICENSE, copyright notices, or open-source license compliance（检查/修复 LICENSE、版权声明、开源许可证合规、Apache 2.0 规范、NOTICE、THIRD-PARTY 依赖许可清单、源码文件头统一、版权链接/开发者邮箱替换、jar 打包附带许可文件、LGPL/GPL 等许可证兼容性排查；用户把许可证/版权问题称为“版本问题”“license 问题”时也按此处理；若实际是依赖版本升级、Spring Boot 版本号调整等纯版本问题，则不使用本技能）。适用于 Maven/Gradle 的 Java 多仓库项目：审计 → 新建修复分支 → 补全与统一 → 打包/编译验证 → 逐仓库提交。
agent_created: true
---

# License & Copyright Compliance

对项目做开源许可证合规审计与修复，重点覆盖 Apache License 2.0 项目的 LICENSE、NOTICE、源码文件头、复制源码归属、THIRD-PARTY 清单、打包产物许可文件。

## 适用范围与边界

- **适用**：检查或修复 LICENSE / NOTICE / 版权头 / 开源合规 / 打包附带许可 / 许可证兼容性 / 版权链接与开发者邮箱统一。
- **不适用**：依赖版本升级、框架版本号调整、CVE 升级等纯版本问题。遇到这类请求直接说明不属于许可证合规范围，不要套用本流程。
- **多仓库**：用户一次给出多个仓库时，每个仓库独立建分支、独立提交，不要跨仓库混在一个 commit。

## 工作流程

### 1. 确认现状

1. 对每个仓库记录：当前分支、工作区状态、项目版本、groupId、是否 Maven/Gradle 双构建。
   ```bash
   git -C <repo> branch --show-current
   git -C <repo> status --short
   ```
2. 工作区已有未提交改动时，只提交本次相关文件，禁止 `git add -A`；未跟踪文件一律不动（除非用户明确要求）。
3. 只读审计可以不建分支；**只要准备修改，先从当前分支切出修复分支**，默认名为 `fix/apache-license-compliance`：
   ```bash
   git -C <repo> checkout -b fix/apache-license-compliance
   ```

### 2. 运行审计

```bash
python scripts/audit_license.py --repo <repo1> [--repo <repo2> ...] \
    --holder "taybct (https://github.com/taybct)" \
    --out <工作区>/license-audit-report.md --json-out <工作区>/license-audit-report.json \
    [--check-jars]
```

- 脚本仅用 Python 标准库；FAIL 项必须修复，WARN 项逐项确认并说明，INFO 项人工判断。
- 脚本只做自动可判定项；复制源码识别、NOTICE 内容真伪、许可证兼容性需按 `references/checklist.md` 人工核对。
- 用户未指定归属时，从仓库现有文件头 / NOTICE 推断，不要臆造。

### 3. 按优先级修复

按 `references/checklist.md` 的顺序处理，核心规则：

1. **LICENSE**：根目录 `LICENSE` 全大写、无扩展名、完整 Apache 2.0 全文（含 APPENDIX，约 200 行），APPENDIX 版权行不留占位符。
2. **复制源码的原版权头（最高风险）**：包路径不在本项目 groupId 下的源文件视为疑似复制代码。必须保留上游原版权与许可头，不得覆盖为本项目头；修改过的加一行修改说明，并在 `docs/modifications.md` 与 `NOTICE` 登记。上游文件缺头的补回原头。
3. **许可证兼容性**：发现 LGPL / GPL / AGPL / EPL / MPL 等与主许可证不一致的文件，**立即停下向用户报告清单**，给出“保留原头并登记 / 重写实现 / 删除”选项，禁止私自改头或删声明。
4. **NOTICE**：按 `references/notice-template.md`。版本与根 pom 一致，不写死依赖版本，引用文件必须存在，措辞符合事实（Maven 依赖不打包进源码仓），双许可证写全。发现手机号等隐私信息只提示，是否保留由用户决定。
5. **docs/modifications.md**：按 `references/modifications-template.md` 建立或更新；NOTICE 引用了它就一定要存在。
6. **源码文件头统一**：先用 `scripts/apply_headers.py --dry-run` 预览，再执行：
   ```bash
   python scripts/apply_headers.py --repo <repo> \
       --holder "taybct (https://github.com/taybct)" --years 2025-2026 --dry-run
   ```
   仅给没有任何版权声明的文件加头（脚本自动跳过已有头的文件），保留 BOM 与 CRLF/LF，模板见 `references/file-header.txt`。
7. **打包附带 LICENSE/NOTICE**：Maven 在根 pom `<build><resources>` 增加 `${maven.multiModuleProjectDirectory}` → `META-INF` 的 LICENSE/NOTICE 资源；Gradle 在根 `build.gradle` 的 `subprojects` 增加 `tasks.withType(Jar).configureEach { from(rootProject.file('LICENSE')) { into 'META-INF' } ... }`。双构建两套都要改，打包后用 `jar tf` 或 `--check-jars` 验证。
8. **THIRD-PARTY.txt**：根 pom 配置 `license-maven-plugin`，**不写 `<executions>` 绑定默认构建**，改为显式执行 `mvn license:aggregate-add-third-party`；`excludedGroups` 填项目自有 groupId；重新生成并核对版本、`Unknown license` 条目。
9. **清理与统一**：确认无引用后删除过期 `license.txt`；版权链接、开发者邮箱全局替换要排除 `.git/target/build/.idea/node_modules/.gradle` 与**所有二进制文件**（`.db`/`.sqlite`/`.jar`/图片等，直接替换会损坏文件；误改立即 `git checkout -- <file>` 还原）。替换后检查 diff 新增行只含预期变更。
10. **构建验证**：按项目实际命令编译/打包。构建失败先判断是否既有问题，不要为跑通改无关文件；临时绕过（如缺 pom 的模块）必须备份、操作后原样还原并确认 `git diff` 干净。构建副产物（被改写的 `THIRD-PARTY.txt` 等）不要提交。

### 4. 验证

- 重新运行 `audit_license.py --check-jars`：FAIL 清零；WARN/INFO 已向用户说明。
- 核对所有改动仓库的 `git diff --stat`、`git status --short`，确认没有二进制误改、没有构建副产物。
- 提交前逐项对照 `references/checklist.md` 第 12 节。

### 5. 提交与汇报

- 只 `git add` 本次相关文件（如 `git add NOTICE README.md docs/modifications.md "*.java"` 或 `git add -u -- <paths>`），每仓库一个 commit。
- 提交信息格式：`docs(license): ...`、`chore(license): ...`、`build(license): ...`、`refactor: ...`。
- 汇报时给出仓库 / 分支 / commit / 改动文件数，以及未处理项和原因（如既有构建问题、隐私项待用户决定）。

## 禁止事项

- 禁止覆盖、删除或改写复制代码的原始版权与许可头。
- 禁止把 LGPL/GPL/AGPL/EPL 文件头改成 Apache 2.0 或许可证声明。
- 禁止在未确认时删除别人代码的许可声明、伪造第三方版权或许可证信息。
- 禁止对二进制文件做文本替换；禁止 `git add -A` 带入未跟踪文件和构建副产物。
- 禁止擅自替用户决定个人隐私信息（手机号、邮箱）的去留。
- 禁止把纯依赖版本升级任务当成本技能处理。

## 资源索引

- `references/checklist.md` — 12 类审计与修复项的判定标准、修复动作、验证方式。
- `references/apache-2.0-obligations.md` — Apache 2.0 四项核心义务、NOTICE 边界、许可证兼容性与常见误区。
- `references/file-header.txt` — 源码文件头模板（`{years}` / `{holder}` 占位）。
- `references/notice-template.md` — NOTICE 模板与自检项。
- `references/modifications-template.md` — `docs/modifications.md` 模板与登记规则。
- `scripts/audit_license.py` — 多仓库许可证合规审计（Markdown/JSON 报告，可选 jar 检查）。
- `scripts/apply_headers.py` — 给缺版权头的源文件补标准 Apache 2.0 头（支持 dry-run，保留原格式）。
