# 许可证合规审计与修复清单

按优先级从高到低排列。每一项给出判定标准、修复动作和验证方式。审计脚本 `scripts/audit_license.py` 覆盖其中可自动判定的部分，标注为 **手工** 的项需人工核对。

## 1. LICENSE 全文（合规硬性要求）

- **判定**：仓库根目录存在名为 `LICENSE` 的文件（全大写、无扩展名），内容为所用许可证的完整原文。Apache 2.0 约 200 行，必须包含 `APPENDIX`；APPENDIX 中的 `Copyright` 行应填写项目归属与年份，不应残留 `[yyyy]` / `[name of copyright owner]` 占位符。
- **修复**：从 <https://www.apache.org/licenses/LICENSE-2.0.txt> 取全文；只把 APPENDIX 的示例行替换为项目版权行。
- **验证**：行数 ≥ 170 且含 `APPENDIX`；文件编码 UTF-8。

## 2. 复制 / 改编源码的原始版权头（高风险，必须手工核对）

- **判定**：源文件包名或类名沿用上游（如 `org.springframework.*`、`com.baomidou.*`、`com.alibaba.*`、`feign.*`）但文件头缺失或被替换为本项目版权头，即属违规再分发——Apache 2.0 第 4(b)、4(c) 条要求保留原版权与许可声明，修改过的文件须显著标明已修改。
- **识别**：用包路径反查：源文件路径在 `src/main/java` 下且不在本项目 groupId 对应路径（`io/github/taybct/...`）内，即为疑似复制代码。
- **修复**：
  1. 补回上游原版权与许可头（不要改成自己的版权）。
  2. 文件头后附一行修改说明，如 `// Modified by taybct: maxInMemorySize changed to a static field; see docs/modifications.md.`。
  3. 在 `docs/modifications.md` 登记：文件、来源 URL、原版权、许可、修改点。
  4. 在 `NOTICE` 的源码复制清单中同步登记。
- **禁止**：把第三方原头覆盖为本项目文件头；删除原头中的版权行。
- **特殊情况**：上游文件已重写（旧代码全部删除、只剩自己实现）时，可按自有代码处理，但需在修改说明或提交记录里可追溯。

## 3. 许可证兼容性（发现即停下报告）

- **判定**：源码头部出现 `GNU Lesser General Public License` / `LGPL` / `GPL` / `AGPL` / `EPL` / `MPL` / `CDDL` 等与项目主许可证（Apache 2.0）不同的许可证。
- **处理**：向用户列出文件清单，说明冲突风险，并给出三个选项由用户决定：
  - 保留原文件并保留原始许可能声明，在 `NOTICE` 与 `docs/modifications.md` 如实登记；
  - 重写为不依赖原实现的版本（删除原代码后按自己思路实现）；
  - 删除该文件并替换为替代实现或依赖。
- **禁止**：私自把这些文件的头部改成 Apache 2.0；私自删除许可能声明。

## 4. NOTICE 文件（Apache 2.0 第 4(d) 条）

- **判定**：根目录存在 `NOTICE`，包含：
  - 项目名 + 版本号（与根 `pom.xml` 的 `<version>` 一致，**不写死依赖版本号**，依赖精确版本指向 `THIRD-PARTY.txt`）；
  - 版权行（年份、归属、归属链接；链接域名与 pom `<url>`/`<scm>` 保持一致）；
  - 源码复制 / 改编清单（文件、来源、原版权、许可）；
  - 第三方依赖说明（Maven 声明引用、不打包进源码仓；若确实打 fat jar 再如实描述）；
  - 指向 `docs/modifications.md` 的修改说明。
- **常见错误**：
  - 版本号与 pom 不一致（如 NOTICE 写 v3.5.2，pom 是 3.5.5）；
  - 引用的 `docs/modifications.md` 不存在；
  - 依赖版本号写死且已过期（如 Logback 写 1.3.8+，实际 1.5.34）；
  - 双许可证只写了一个（Logback 是 EPL 1.0 / LGPL 2.1 双许可，按实际 POM 声明写全）；
  - 写 `dependencies ... are included in the distribution` 但实际并未打包依赖；
  - 包含个人手机号、手机号邮箱等不必要暴露的信息（**发现后先提示用户，不擅自删改**）。
- **验证**：`audit_license.py` 的 NOTICE 相关项全部 PASS/WARN 已解释。

## 5. docs/modifications.md

- **判定**：存在 `docs/modifications.md`，逐条登记所有复制/改编文件。
- **模板**：见 `references/modifications-template.md`。
- **修复**：新建并填写；若确认没有复制源码，保留文件并写明“当前无复制源码”及后续登记模板，不要删除 NOTICE 中的引用。

## 6. 源码文件头统一

- **判定**：自有源码（`.java` / `.kt` / `.groovy` / `.scala`）前 2000 字符包含 `Copyright` / `Licensed under` / `SPDX-License-Identifier` 之一；覆盖率 100%（第三方保留原头的文件计入已覆盖）。
- **修复**：先运行 `scripts/apply_headers.py --dry-run` 预览，确认后再实际执行：

  ```bash
  python scripts/apply_headers.py --repo <仓库路径> \
      --holder "taybct (https://github.com/taybct)" --years 2025-2026 --dry-run
  ```

- **规则**：
  - 只给**没有任何版权声明**的文件加头；已有任何版权/许可字样的文件一律跳过（避免覆盖第三方原头、LGPL 头）。
  - 保留原文件换行符（CRLF/LF）与 UTF-8 BOM。
  - 文件头模板见 `references/file-header.txt`；模板与 `package` 之间留一个空行。
- **验证**：脚本输出 `skipped(existing header)` 数量等于第三方文件数；重新审计 0 个缺失。

## 7. 打包产物包含 LICENSE / NOTICE（分发合规）

- **判定**：构建出的 jar 的 `META-INF/` 下包含 `LICENSE` 与 `NOTICE`。
- **修复（Maven，根 pom `<build><resources>`，子模块继承）**：

  ```xml
  <resource>
      <directory>${maven.multiModuleProjectDirectory}</directory>
      <targetPath>META-INF</targetPath>
      <includes>
          <include>LICENSE</include>
          <include>NOTICE</include>
      </includes>
      <filtering>false</filtering>
  </resource>
  ```

- **修复（Gradle，根 `build.gradle` 的 `subprojects`）**：

  ```groovy
  tasks.withType(Jar).configureEach {
      from(rootProject.file('LICENSE')) { into 'META-INF' }
      from(rootProject.file('NOTICE')) { into 'META-INF' }
  }
  ```

- **注意**：Maven + Gradle 双构建项目两套都要加；构建产物可能被 archetype 等保留（如 `license.txt` 曾在 archetype 中引用，删前先搜索引用）。
- **验证**：打包后 `jar tf <jar> | grep -i 'META-INF/LICENSE\|META-INF/NOTICE'` 或 `audit_license.py --check-jars`。

## 8. THIRD-PARTY.txt 与 license-maven-plugin

- **判定**：根目录 `THIRD-PARTY.txt` 存在、依赖版本与当前构建一致、不含自有模块、`Unknown license` 条目已知。
- **修复**：
  - 在根 `pom.xml` 的 `<build><plugins>` 配置 `org.codehaus.mojo:license-maven-plugin`，**不要**写 `<executions>` 绑定默认构建（否则每次 `mvn compile` 都会改写 `THIRD-PARTY.txt` 污染工作区）；改为需要时显式执行：

    ```bash
    mvn -o license:aggregate-add-third-party
    ```

  - 配置 `<outputDirectory>${maven.multiModuleProjectDirectory}</outputDirectory>`、`<includeTransitiveDependencies>true</includeTransitiveDependencies>`、`<excludedGroups><项目 groupId></excludedGroups>`（排除自有模块）。
  - `Unknown license`（如 aliyun-java-sdk）不要杜撰许可，报告中如实列出待人工确认。
- **验证**：默认 `mvn process-resources` 前后 `THIRD-PARTY.txt` 的哈希不变；清单版本更新到当前依赖。

## 9. 过期模板与遗留文件

- **判定**：根目录存在 `license.txt` 之类旧文件头模板，内容含旧年份、旧邮箱、旧 URL。
- **修复**：确认仓库无任何引用（含 archetype 元数据）后 `git rm`；有引用则单独处理，不要破坏 archetype 生成。
- **验证**：`grep -rn "license.txt" <repo> --exclude-dir=target` 无结果。

## 10. 版权归属链接 / 开发者邮箱统一

- **判定**：文件头、NOTICE、pom `<developers>`、README 等处的归属链接与开发者邮箱保持一致；`gitee.com/<owner>` 与 `github.com/<owner>` 不应混用（按用户指定目标统一）。
- **修复**：
  - 全局文本替换前先统计受影响文件，排除 `.git`、`target`、`build`、`.idea`、`node_modules`、`.gradle`。
  - **排除二进制文件**（`.db`、`.sqlite`、`.jar`、`.png` 等）；SQLite 等二进制内字符串替换会破坏文件结构。若已误改：`git checkout -- <file>` 还原。
  - 替换后检查 `git diff`：新增行必须只包含预期的链接/邮箱变化。
- **隐私**：`<developers><email>` 是 Maven 标准字段，没有硬性禁止；但 `1[3-9]xxxxxxxxx@` 这类手机号邮箱会随 POM / 中央仓库公开发布，只需提示风险，由仓库所有者决定是否替换。
- **验证**：`grep -rn "<旧值>" <repo> --exclude-dir=target --exclude-dir=.git` 无残留；diff 无其他改动。

## 11. README 许可证段

- **判定**：README 底部有许可证章节，链接指向 `./LICENSE`；License 徽章使用静态徽章（如 `https://img.shields.io/badge/license-Apache--2.0-blue`），不要用依赖某仓库存在性的动态徽章（主仓在 Gitee 时 GitHub 动态徽章会 404）。
- **修复**：

  ```markdown
  ## 许可证

  本项目基于 [Apache License 2.0](./LICENSE) 开源。
  再分发时请保留 `LICENSE` 和 `NOTICE` 文件。
  ```

## 12. 构建与提交验证

- **构建**：按项目实际命令编译/打包；如果构建失败，先判断是否既有问题（如缺失模块 `pom.xml`、Gradle 属性错误），**不要**为了跑通而改无关文件。需要临时绕过时备份原文件、操作后原样还原并 `git diff` 确认无残留。
- **提交**：
  - 每个仓库在独立分支上提交（默认 `fix/apache-license-compliance`，从当前分支切出）；
  - 只 `git add` 本次相关文件，不要 `git add -A`（避免带入未跟踪文件、IDE 配置、构建副产物）；
  - 一个仓库一个 commit，message 例：`docs(license): 补充 Apache 2.0 合规信息并补回 Spring 文件版权头`、`build(license): 打包产物附带 LICENSE/NOTICE`、`chore(license): 统一源码文件头为 Apache 2.0`；
  - 提交前核对 `git diff --stat` 与 `git status --short`，确认无构建副产物（如被改写的 `THIRD-PARTY.txt`、`*.db`）。
- **审计复跑**：`python scripts/audit_license.py --repo <路径> --holder "<归属>"`，FAIL 清零或已向用户说明。
