# 阶段 1.5：发布前开源协议与 JavaDoc 门禁

**触发时机**：阶段 1「分支收口」完成后、阶段 2「版本号与双构建同步」之前；**正式发线上与仅本地测试两种模式都执行**。
**定位**：发版门禁，复用 `license-compliance` 与 `java-doc-checker` 两个技能的脚本与判定标准，不重复实现。若需要大规模合规/文档修复，可切到对应技能按完整流程处理，再回到本发版流程。

技能安装路径（换机时按实际路径替换）：

- `LICENSE_SKILL = C:/Users/SuMuYue/.workbuddy/skills/license-compliance`
- `JAVADOC_SKILL = C:/Users/SuMuYue/.workbuddy/skills/java-doc-checker`

## 1. 开源协议合规检查（license-compliance）

### 1.1 只读审计

对本次发布的每个仓库依次执行：

```bash
python "$LICENSE_SKILL/scripts/audit_license.py" --repo <repo> \
    --holder "taybct (https://github.com/taybct)" \
    --out <工作区>/license-audit-report.md \
    --json-out <工作区>/license-audit-report.json \
    [--check-jars]
```

- `--check-jars` 在已构建出 jar 时启用（检查 `META-INF/LICENSE`、`META-INF/NOTICE`）；未构建时可跳过，等阶段 4 产物生成后补跑。
- 归属人从仓库现有文件头 / `NOTICE` 推断，不臆造；用户未指定时用上面的默认值。
- 脚本仅覆盖可自动判定项；复制源码归属、`NOTICE` 内容真伪、许可证兼容性必须按 `$LICENSE_SKILL/references/checklist.md` 人工核对。

### 1.2 必查清单

| 检查项 | 判定标准 | 修复动作 |
|---|---|---|
| `LICENSE` | 根目录全大写、无扩展名、完整 Apache 2.0 全文（含 APPENDIX，约 200 行），APPENDIX 无占位符 | 补全全文 |
| 统一源码文件头 | 所有源码文件有标准 Apache 2.0 版权头，版权归属与链接一致；保留 BOM 与 CRLF/LF | `apply_headers.py --dry-run` 预览后补头；仅给无版权声明的文件加头，已有头不覆盖 |
| `NOTICE` | 版本与根 pom 一致、不写死依赖版本、引用文件存在、措辞符合事实；双许可证写全 | 按 `references/notice-template.md` 修订；涉及隐私信息只提示用户，不擅自删除 |
| `docs/modifications.md` | `NOTICE` 引用了就必须存在；按模板登记修改说明 | 按 `references/modifications-template.md` 建立/更新 |
| 复制源码的原版权头 | 包路径不在本项目 groupId 下的源文件视为疑似复制代码；保留上游原版权与许可头，修改处加一行说明并登记 | 禁止覆盖为本项目头；缺头则补回原头 |
| 许可证兼容性 | 出现 LGPL / GPL / AGPL / EPL / MPL 等与主许可证不一致的文件/依赖 | **立即停下报告清单**，给用户「保留原头并登记 / 重写实现 / 删除」选项，禁止私自改头或删声明 |
| 打包附带许可 | Maven / Gradle 双构建均把 `LICENSE`、`NOTICE` 打进 `META-INF` | Maven 根 pom `<build><resources>` 用 `${maven.multiModuleProjectDirectory}` 映射；Gradle 根 `build.gradle` 的 `subprojects` 中 `tasks.withType(Jar).configureEach { from(rootProject.file('LICENSE')) { into 'META-INF' } ... }`；构建后 `jar tf` 或 `--check-jars` 验证 |
| `THIRD-PARTY.txt` | 第三方依赖声明齐全、版本与实际依赖一致、核对 `Unknown license` 条目；`license-maven-plugin` **不绑定默认构建** | 根 pom 配 `excludedGroups` 为项目自有 groupId，显式执行 `mvn license:aggregate-add-third-party` 重新生成；不要把构建副产物混入提交 |

补头命令示例：

```bash
python "$LICENSE_SKILL/scripts/apply_headers.py" --repo <repo> \
    --holder "taybct (https://github.com/taybct)" --years 2025-2026 --dry-run
```

### 1.3 判定与禁止事项

- **FAIL 清零**才允许进入阶段 2；WARN / INFO 须逐项向用户说明并得到确认。
- 禁止覆盖、删除或改写复制代码的原始版权与许可头；禁止把 LGPL/GPL/AGPL/EPL 头改成 Apache 2.0。
- 禁止对二进制文件（`.db` / `.sqlite` / `.jar` / 图片等）做全局文本替换；误改立即 `git checkout -- <file>` 还原。
- 禁止 `git add -A`，只 `git add` 本次相关文件；每个仓库独立提交，不跨仓库混在一个 commit。

## 2. JavaDoc 检查（java-doc-checker）

### 2.1 只读检查

```bash
python "$JAVADOC_SKILL/scripts/run_javadoc_check.py" --repo <repo> \
    --out <工作区>/javadoc-report.md \
    --json-out <工作区>/javadoc-report.json
```

- 自动识别 Maven / Gradle / `javadoc`；可选 `--tool maven|gradle|javadoc`、`--aggregate`（Maven 聚合）、`--offline`、`--log <已有日志>`（仅解析不执行）。
- 脚本输出问题分类、文件行号与修复建议，仅用 Python 标准库。

### 2.2 必查清单

| 分类 | 典型问题 |
|---|---|
| 注释标签 | 缺失 `@param` / `@return` / `@throws`、标签名与形参不一致、重复标签、空描述、`{@inheritDoc}` 使用不当、过时 `@author` / `@version` |
| HTML 与引用 | HTML 标签未闭合、`<` `>` `&` 未转义、`@link` / `@see` / `@linkplain` 引用失效、非法字符 |
| 注解 | `@Deprecated` 与 `@deprecated` 文档不匹配、`@Override` 与 `@see` 冲突、Lombok 等注解处理器生成的公开 API 缺注释、包级 `package-info.java` 缺失 |
| 构建与编码 | 源码编码与 `docencoding` / `charset` 不一致（Windows 中文注释常见）、`maven-javadoc-plugin` 版本或配置缺失、Gradle `javadoc` 任务 classpath 缺失、多模块聚合失败 |

### 2.3 判定与禁止事项

- 判定顺序：先 error 后 warning；先修注释/注解本身，再最小化调整构建配置。
- **`[ERROR]` / `error:` 必须为 0**；`[WARNING]` / `warning:` 逐项修复或列明不修理由（如第三方生成代码、历史约定），不得把未通过的结果描述为已通过。
- 禁止用 `-Xdoclint:none` 屏蔽，禁止为消除警告删除业务注解、改变方法签名或改动业务语义。
- 每修完一类问题即重跑 `run_javadoc_check.py` 与编译（`mvn -B compile` / `./gradlew compileJava`），避免一次性大改引入回归。

## 3. 修复分支规约（与两个技能的红线一致）

1. 只读检查不需要建分支；**只要准备修改任何项目文件**，必须先从发布基线新建本地修复分支：
   - 基线映射：`spring-taybct-tools` → `dev`；`spring-taybct-cloud` → `cloud`；`spring-taybct-single` → `single`；其余仓库按默认主干分支。
   - 默认分支名：`fix/apache-license-compliance`、`fix/javadoc-docs`（已存在则加 `-2`、`-3`）。
   - JavaDoc 技能提供辅助脚本：`python "$JAVADOC_SKILL/scripts/git_flow.py" status|start|sync|finish --repo <repo> [--branch <name>] [--apply]`；默认 dry-run，只打印命令，加 `--apply` 才执行；脚本**不执行 push**。
2. **同步远端基线后再合并回来**：在修复分支内 `git fetch` 并合并远端对应基线分支最新代码，确认无冲突；同步后再跑一次合规/JavaDoc 检查与编译；然后切回发布基线分支，合并修复分支（推荐 `--no-ff` 保留修复记录），并在基线分支上复验一次。
3. 冲突时保留现场，逐文件判断是否属于本次修复范围；涉及他人代码先向用户报告，禁止 `git checkout --theirs` / `--ours` 粗暴覆盖。
4. **发布期间不推远端**：阶段 1.5 的修复分支只做本地合并，不 push；所有分支/tag 推送统一留到阶段 6，并按红线先询问用户要推哪些项目与远端。
5. **线上发布结束后的分支清理**：阶段 1.5 创建的修复分支属于因分支规约创建的本地临时分支；正式发线上模式走完阶段 9 后，按 `release-steps.md` §9 第 3 步用 `git branch -d` 安全删除并切回 dev / cloud / single（仅本地测试模式不强制清理，保留现场）。
6. 工作区已有未提交改动时只处理本次相关文件，禁止 `git add -A`，未跟踪文件不动（除非用户明确要求）。

## 4. 阶段 1.5 汇报模板

```text
阶段 1.5 合规与文档门禁结论（<版本>）：
- 检查仓库：<tools / cloud / single>
- 开源协议：license-audit-report.md；FAIL=<n>，WARN=<n>，INFO=<n>；已修 / 待用户确认项
- JavaDoc：javadoc-report.md；error=<n>，warning=<n>（修复前 → 修复后）；未修项及理由
- 修复分支：<repo>:<branch> → 已合并回 <基线分支>（远端基线已同步，无冲突）
- 编译验证：<通过 / 失败及原因>
```

## 5. 常见坑

| 现象 | 处理 |
|---|---|
| `apply_headers.py` 给已有版权头的文件重复加头 | 脚本只给无任何版权声明的文件加头；仍先用 `--dry-run` 预览并检查 diff |
| `THIRD-PARTY.txt` 每次构建都被改写 | `license-maven-plugin` 不要配置 `<executions>` 绑定默认构建，改为显式 `mvn license:aggregate-add-third-party` |
| 全局替换版权链接/邮箱后二进制损坏 | 排除 `.git` / `target` / `build` / `.idea` / `node_modules` / `.gradle` 及所有二进制文件，误改立即还原 |
| doclint 因中文注释报编码错误 | 统一源码编码与 `docencoding` / `charset`（通常 UTF-8），不要用 `-Xdoclint:none` |
| 修复分支合回基线后远端基线又更新 | 先 `git fetch` + 合并远端基线并复验，再进入阶段 2；仍不 push |
