# 发布步骤详解（阶段 0–9，含阶段 1.5 合规门禁）

按顺序执行。标注「问用户」的地方必须先停下来获取用户确认；标注「必备」的步骤不能省略。

## 阶段 0：发布前确认

0. **发布模式（第一个问题，问用户）**
   - 先问用户本次是 **仅本地测试（local）** 还是 **正式发线上（online）**；未明确前不执行任何提交/推送/上传/Release/日志动作。
   - **仅本地测试**：只执行阶段 0–4（版本号/同步版本 → 阶段 1.5 合规与 JavaDoc 只读检查 → 本地安装 → archetype 本地安装 → 示例项目 `init / run / verify`），然后按“本地测试模式收尾（替代阶段 5–9）”交付并停止。不需要 GPG、Central 凭据或 Git 平台令牌；不写发布日志、不建 tag/Release、不改博客；**默认不 commit**（本地提交需另行问用户）。
   - **正式发线上**：阶段 0–9 全流程，阶段 5–9 及发布日志/博客才生效。
   - 若用户先选了正式发线上、后来改为本地测试，只回退到阶段 4 收尾，已产生的本地改动保留、不推送。

1. **发布对象与顺序**
   - 顺序：`tools` → `cloud` / `single`（cloud、single 都依赖 tools；两者相互独立，可只发其一）。
   - `spring-taybct` 只作 cloud / single 的共同主载体，**不再发版**。
   - single 是否发布由用户决定（可能暂不发布）；不发布时保留其分支状态，不做 tag / Release / 博客对应章节按用户口径。
2. **版本号（问用户）**
   - 默认当前小版本 +1；用户指定则以用户为准。
   - Maven 与 Gradle 两套构建版本必须统一（阶段 2 校验）。
3. **凭据与环境**
   - **仅本地测试模式**不需要 GPG、Central 凭据与 Git 平台令牌，本地 Maven 仓库（`~/.m2/settings.xml` 的 `localRepository`）可写即可；本节凭据要求只在正式发线上模式生效。
   - JDK 21；GPG 主密钥 `7414F9E8`（`GPG_KEY_ID=7414F9E8`、`GPG_SECRET_KEY_RING_FILE=D:/dev/environment/gpg/7414F9E8.asc`、`GPG_PASSPHRASE`）。
   - `~/.m2/settings.xml`：`localRepository`、server `taybct`（Central 用户名/令牌）、`<gpg.keyname>7414F9E8!</gpg.keyname>`（`!` 强制主密钥签名）。
   - 令牌环境变量：`GITEE_TOKEN`、`GITCODE_TOKEN`、`GITHUB_TOKEN`（用户级环境变量，Bash 读取不到时可从注册表 `HKCU\Environment` 读取）。
   - `~/.jreleaser/config.toml` 的 `JRELEASER_GITHUB_TOKEN`、`JRELEASER_MAVENCENTRAL_USERNAME/PASSWORD` 应与上述令牌/凭据一致（见阶段 9 清理）。
   - 访问 `central.sonatype.com` 需走代理：从 `$HTTPS_PROXY` 提取本机端口（`http://127.0.0.1:<port>`），Java/Maven/Gradle 需显式 `-Dhttps.proxyHost` / `-Dhttps.proxyPort`。

## 阶段 1：分支收口

1. `git fetch --all --prune`，列本地与远端分支、各自领先/落后与是否已合并进发布分支：
   ```bash
   git fetch --all --prune
   git merge-base --is-ancestor <branch> <release-branch> && echo merged || echo NOT-merged
   git log --oneline <release-branch>..<branch> | head
   ```
2. **问用户**要合并哪些分支到发布分支（tools：`dev`→`main`；cloud：`cloud`；single：`single`）。不要纳入仍在开发的分支、历史维护线（2.7.x / 3.2.x）。
3. 合并时优先 `git merge --ff-only <branch>`；不能快进再问用户用 merge 还是 rebase。
4. 列出未跟踪文件并**问用户**处理方式；默认不动。**禁止** `git add -A`。

## 阶段 1.5：发布前开源协议与 JavaDoc 门禁（分支收口后立即执行，两种模式都做）

> 细则、命令清单与判定标准见 `references/compliance-gates.md`；本阶段复用 `license-compliance` 与 `java-doc-checker` 两个技能，不另起一套检查逻辑。

1. **开源协议合规检查（复用 `license-compliance`）** — 对本次要发布的所有仓库（tools / cloud / single 中已选项目）执行只读审计：
   ```bash
   python <license-compliance>/scripts/audit_license.py --repo <repo> \
       --holder "taybct (https://github.com/taybct)" \
       --out <工作区>/license-audit-report.md --json-out <工作区>/license-audit-report.json [--check-jars]
   ```
   - 覆盖项：根目录 `LICENSE` 完整 Apache 2.0、统一源码文件头、`NOTICE` 版本与根 pom 一致、`THIRD-PARTY.txt` 第三方依赖声明（含 `Unknown license` 排查）、jar 打包附带 `META-INF/LICENSE` 与 `META-INF/NOTICE`、复制源码的原始版权头与 `docs/modifications.md`、LGPL/GPL/AGPL/EPL/MPL 兼容性。
   - **判定**：FAIL 清零；WARN / INFO 逐项向用户说明并确认；发现 LGPL/GPL 等不兼容依赖或复制代码头冲突时**立即停下报告**，由用户决定保留原头并登记 / 重写实现 / 删除，禁止私自改头或删声明。
   - **修复**：按 `license-compliance` 流程执行（`apply_headers.py --dry-run` 预览后补头、显式 `mvn license:aggregate-add-third-party` 重生成清单、双构建都要配打包许可），只改本次相关文件，禁止 `git add -A` 与二进制文件文本替换。
2. **JavaDoc 检查（复用 `java-doc-checker`）** — 对每个仓库执行只读生成检查：
   ```bash
   python <java-doc-checker>/scripts/run_javadoc_check.py --repo <repo> \
       --out <工作区>/javadoc-report.md --json-out <工作区>/javadoc-report.json
   ```
   - 自动识别 Maven / Gradle / `javadoc`；也可用 `--tool maven|gradle|javadoc`、`--aggregate`、`--offline`、`--log <已有日志>`。
   - 覆盖项：doclint 报错与警告、`@param` / `@return` / `@throws` 缺失或名称不符、HTML 标签未闭合与 `<` `>` `&` 未转义、`@link` / `@see` 引用失效、注解与文档标签冲突、编码与 javadoc 插件配置。
   - **判定**：`[ERROR]` / `error:` 必须为 0；`[WARNING]` / `warning:` 逐项修复或列明不修理由；禁止用 `-Xdoclint:none` 屏蔽、禁止为消除警告改业务语义（删业务注解/改方法签名）。
3. **修复时的分支规约（两种技能一致，优先于效率）**：
   - 只要准备修改项目文件，先按基线分支（tools `dev`、cloud `cloud`、single `single`）新建本地修复分支（如 `fix/apache-license-compliance`、`fix/javadoc-docs`），不得直接在基线分支改；可用 `python <java-doc-checker>/scripts/git_flow.py start|sync|finish --repo <repo> --apply` 辅助（默认 dry-run，不执行 push）。
   - 修复分支内先在本地合并远端基线最新代码（`git fetch` + `git merge` / `git rebase`，或 `git_flow.py sync`）确认无冲突，再合并回发布分支；**发布期间仍不推远端**，推送留到阶段 6 统一询问用户。
   - 每类修复后立即重跑对应检查，直到 FAIL / error 清零；同时跑一次编译（`mvn -B compile` / `./gradlew compileJava`）确认无回归。
4. 向用户汇报阶段 1.5 结论：审计/检查报告路径、FAIL 与 error/warning 前后数量、已修项、未修项及理由、涉及修复分支与合并状态；确认通过后才进入阶段 2。

## 阶段 2：版本号与双构建同步

1. 同步核对：
   - 仓库内如有 `check-version-sync.py`：`python check-version-sync.py`（Maven 版本属性 vs `gradle.properties`）。
   - 逐模块比对 `pom.xml` 与 `build.gradle` 的依赖坐标、版本、作用域；已知冲突模式：`spring-boot-starter-test` 的 `test` vs `compile`、`sqlite-jdbc` 的 `optional+provided` vs `api` → **问用户**统一口径（历史上选择“Maven 改 compile”对齐 Gradle）。
2. 改版本落点：
   - 所有 `pom.xml`：自身 `<version>`、`<parent><version>`、`<project.version>` 属性、根 pom 的 `spring-taybct-tools.version`。
   - `gradle.properties`：`taybct-project.version`、`taybct-project.spring-taybct-tools.version`（以及模板/项目版本属性）。
   - `NOTICE` 标题中的 `(vX.Y.Z)`。
   - cloud：`build.sh`、`push.sh`、`docker-build-all.sh`、`docker-run-all.sh` 的 `VERSION`/`image_version`；`archetype.properties`；`application.yml` 的 `application.version` 与 swagger `version`。
   - single：`archetype.properties`、`run` 模块 `application*.yml` 的版本。
   - **不动**：第三方依赖版本与 `THIRD-PARTY.txt` 中依赖自身版本。cloud / single 的依赖版本统一由 `spring-taybct-tools-dependencies` BOM 传递管理，根 pom 与 `gradle.properties` 只保留约 9 个插件/构建/框架版本属性；需要调整第三方版本时改 tools 的 BOM 声明，不要在 cloud / single 里加回 `<xxx.version>` 属性。
3. 模块缺少 `pom.xml` 或 `build.gradle`（只有一套构建）→ **问用户**是否补齐；补齐后逐项对齐依赖与插件。
4. 修编译适配（上游 API 变更、被移除的类/工具）：沿用仓库既有写法（如 `StringPool` 改用 MyBatis-Plus、分页参数改 `SqlPageParams`、`QueryWrapper` 构造）。
5. 校验：
   - `check-version-sync.py` 通过；全部 pom XML 可解析且 self/parent 为新版本。
   - `./gradlew -q properties | grep version`（或 `mvn -o -N help:evaluate`）返回新版本。

## 阶段 3：本地测试（仅本地，不发布；两种模式都执行）

> 细则（环境探测、Nacos 导出、pgsql→sqlite、启动参数、关闭）见 `references/local-testing.md`。

1. tools 本地安装（必备）：
   ```bash
   ./gradlew :spring-taybct-tools-dependencies:publishToMavenLocal
   ./gradlew publishToMavenLocal
   ```
   本地仓库（`~/.m2/settings.xml` 的 `localRepository`，如 `D:/data/maven/repo`）下 10 个坐标 `io/github/taybct/*/<version>/` 齐全。
2. cloud / single 把 tools 依赖版本改为新版本并编译通过（`./gradlew :<module>:bootJar`）。
3. **问用户**环境（顺序：Nacos → Redis → 数据库 → RabbitMQ），AI 用配置里的地址/账号实测连通性；失败给出原因与修复建议。
4. **问用户**是否把 PostgreSQL 转换为 SQLite（框架默认 PG，本地默认 SQLite）：
   - 是：清空 `api_log`、`scheduled_log`、`scheduled_log_centralized`、`undo_log` 四张日志表 → `pg_dump` 导出 `_ini/pgsql/taybct.sql` → `pg_to_sqlite.py` 生成 `_ini/sqlite/taybct.db` → 校验表/索引/行数与 PG 一致。
   - 否（如直接用 PG）：按 PG 启动，注意 `ENC(...)` 密文需按指南配置解密器与 SM4 密钥（`guide/dbencryptedconnect.html`）。
5. **cloud 必备**：发布 cloud archetype 之前，重新导出 Nacos 配置覆盖 `_ini/nacos/nacos-config.zip`（`scripts/nacos_export_config.py`），确认 `dev/taybct.yml` 的 `version` 为目标版本；与发布改动一起提交。
6. 启动后端（cloud 10 个模块 / single 1 个 `run` 模块）、启动前端并打开浏览器（**问用户**前端地址）；等用户回复验证完毕。
7. 关闭本次启动的全部后端与前端进程；不动用户中间件；运行期被写入的受控文件（如 `_ini/sqlite/taybct.db`）问用户是否还原/提交。

## 阶段 4：Archetype（cloud / single，问用户是否发布；两种模式都执行本地生成与验证）

1. 确认 `archetype.properties`（`archetype.groupId`、`archetype.artifactId`、`archetype.version`、`excludePatterns` 排除 `logs/**`、`target/**`、`**/target/**`、`build/**`、`**/build/**`、`.gradle/**`、`**/.gradle/**`、`**/.idea/**`、`**/*.iml`、`out/**`、`temp/**`、`files/**`、`assets/**`、`.taybct/**`、`__pycache__/**`、`**/__pycache__/**`、`**/*.pyc`；保留 `_ini/**`）。`assets/` 为 README 截图，已迁文档站，不入模板；`.taybct/` 为本地运行状态；`__pycache__` 为运行 `taybct.py` 产生的 Python 缓存，`archetype_postprocess.py` 的 `NON_SHIPPING` 也会兜底清理。
2. 生成：`mvn -o -B clean archetype:create-from-project -Darchetype.properties=./archetype.properties`。
3. 后处理：`python <skill>/scripts/archetype_postprocess.py cloud --repo <repo>`（single 同理），校验无 `${...}` 残留、`gradle.properties`/`settings.gradle`/`archetype-metadata.xml` 正确。脚本先执行 `clean_non_shipping()` 删除模板根目录的 `.gradle/`/`build/`/`target/`/`assets/`（`verify()` 会拦残留），`verify()` 内含 `verify_version_contract()` 规约门禁：模板根 pom 版本属性上限 12 个、依赖正文不得再显式写 `<version>${xxx.version}</version>`、BOM import 必须存在；模板根目录 `AGENTS.md` / `llms.txt` 必须存在、非空且保持原文（不被 Velocity 改写）；`spec/` 三件套（`framework-spec.json`、`compatibility-matrix.yaml`、`changelog.json`）必须存在、与仓库源文件逐字节一致且 `scaffold`/`version`/`baseline`/`current` 与根 pom 一致（`verify_spec_contract()`）；不通过即退出非 0，说明源头（cloud / single 根 pom + gradle.properties + AI 规约文件或 spec 三件套）改漏或版本未同步，先回源头修复再重新生成。
4. 本地安装：正式发线上用 `mvn -o -B clean install`（`-Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE"`），`gpg --verify` 为 `Good signature` 且 issuer 为主密钥；**仅本地测试**可 `mvn -o -B clean install -DskipTests -Dgpg.skip=true`，跳过 GPG 校验，只需产物安装到本地仓库（`localRepository`，如 `D:/data/maven/repo`）。
5. 用本地 catalog 生成示例项目（到临时目录，如 `D:/dev/projects/demo`），构建全部模块、按阶段 3 方式启动、前端验证，**用户确认后**关闭。构建后在示例项目根执行 `python taybct.py verify`（应 6/6 通过：规约文件、AI 规约、同包同名检查、版本一致、compose 与兼容矩阵、证书密钥已轮换；首次 `init` 会自动调用 `GenKeys#rotate` 并重置 `sys_user` 密码为 `123456`，需确认示例项目能完成轮换且后续启动登录正常）与 `python check-class-override.py`（应返回 0，命中即说明模板或示例把业务类写进了 `io.github.taybct.tool.*` 等框架实现包或复制了框架补丁类）。

## 本地测试模式收尾（替代阶段 5–9，仅 local 模式）

阶段 4 完成后执行以下收尾，然后结束：

1. 核对本地 Maven 仓库产物（`~/.m2/settings.xml` 的 `localRepository`，如 `D:/data/maven/repo`）：tools 全部模块 + BOM、cloud/single 各模块、archetype 均为目标版本。
2. 用 `spring-taybct-init` 技能或 `scripts/create_project.py` 生成示例项目（`--project cloud|single --mode archetype --archetype-version <version>`），依次执行 `python taybct.py init`（自动轮换密钥、端口重映射、中间件就绪）→ `python taybct.py run`（构建并启动）→ `python taybct.py verify`（应 6/6 通过）；需要前端时按阶段 3 方式由用户给地址并验证。
3. 停止本次 `run` 启动的全部进程；停止并移除本次测试启动的中间件容器（不要动用户自有的容器）；临时目录可保留或清理并告知用户。
4. 汇报：版本号、本地产物坐标与路径、示例项目验证结果（init/run/verify、关键 HTTP 探测）、遗留项（未提交/未推送/未上传 Central）。
5. **禁止**执行：`git commit` / `git push` / tag、Maven Central 上传与 publish、Gitee/GitHub/GitCode Release、发布日志草稿、博客更新。

## 阶段 5：Maven 中央仓库（仅正式发线上模式；AI 不 publish）

1. 上传（先确认 `deploymentId` 成功后停下）：
   - tools：
     ```bash
     GPG_KEY_ID=7414F9E8 GPG_SECRET_KEY_RING_FILE=D:/dev/environment/gpg/7414F9E8.asc \
     ./gradlew publish --offline
     ./gradlew publishAggregationToCentralPortal --console=plain \
       -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=<port> \
       -Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=<port> \
       -Dhttp.nonProxyHosts="localhost|127.0.0.1"
     ```
     日志出现 `deployment bundle '<deploymentId>' uploaded` 且校验通过。
   - archetype：
     ```bash
     mvn -B -Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE" \
       -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=<port> \
       -Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=<port> \
       -Dhttp.nonProxyHosts="localhost|127.0.0.1" clean deploy
     ```
     日志出现 `deploymentId: <uuid>` 与 `has been validated`。
2. 校验：`gpg --verify` 抽查 `.jar.asc`/`.pom.asc` 的 issuer 为主密钥；每模块 `staging-deploy` / `nmcp/m2` 下 jar/sources/javadoc/pom/module 与校验和齐全。
3. **把 deploymentId、校验结论交给用户，等用户确认是否 publish**（用户可自己在 Central Portal 点 Publish，或明确指示后调用 `POST https://central.sonatype.com/api/v1/publisher/deployment/{id}`，Basic Auth 取 `~/.m2/settings.xml` server `taybct`）。
4. 轮询 `https://repo1.maven.org/maven2/io/github/taybct/<artifact>/<version>/`：`pom`、`jar`、`sources`、`javadoc`、`.asc` 等全部 200；下载 `.jar`/`.pom` 做 `gpg --verify`；`maven-metadata.xml` 的 `<latest>`/`<release>` 为新版本。

## 阶段 6：提交、tag、推送（仅正式发线上模式）

1. 提交发布改动（`build(release): ...` 风格）；不创建任何发布日志文件。
2. **问用户**推哪些项目/远端后推送分支：
   - tools：`git push <remote> main`（`origin`、`github`、`gitcode`）。
   - cloud：`git push origin cloud`；`git push <remote> cloud:main`（`origin-cloud`、`github-cloud`、`gitcode-cloud`）。
   - single：`git push origin single`；`git push <remote> single:main`（`origin-single`、`github-single`、`gitcode-single`）。
3. 写发布日志草稿到工作区（不入库），据此创建 annotated tag（message 为正文，先去掉 H1）：
   ```bash
   git tag -a <version> -F tmp/release-notes/<project>-<version>.body.md
   git push <发版远端> <version>   # tools 推三个远端；cloud/single 只推各自的三个发版远端；origin 不推 tag
   ```

## 阶段 7：各平台 Release（仅正式发线上模式）

见 `references/releases-and-blog.md`。要点：

- 发版仓库：tools 三仓；cloud / single 仅发版专用三仓。
- Gitee / GitCode 用 `application/x-www-form-urlencoded`；GitHub 用 JSON。
- GitCode 必须带 `release_status=latest`，或在创建后 PATCH 补齐全部字段并设 latest。
- 核验：三平台 `/releases/latest` 指向新版本；正文与草稿一致；页面 200；GitCode 旧版本状态降为 `none`。

## 阶段 8：博客发布日志（仅正式发线上模式）

见 `references/releases-and-blog.md`。要点：

- 新建 `D:/dev/projects/gitee/mangocrisp/src/code/taybct/3.5.x/release/<version>.md`；frontmatter 仿旧版；`order` 与 `dir.order` 新版本递减；开头版本基线按各仓库实际 `gradle.properties` 写。
- 本地 `pnpm run docs:build` 通过 → 提交推 `origin`、`gitcode`、`github` 三端 `main` → 等 GitHub Actions「部署文档」与「pages build and deployment」成功 → 验证线上页面 200 与关键内容。

## 阶段 9：收尾（仅正式发线上模式；本地测试模式见“本地测试模式收尾”）

1. 更新 `release-record.md`（或等价记录）与项目记忆。
2. 检查并清理环境：`~/.jreleaser/config.toml` 的 GitHub token / Central 凭据是否与当前有效值一致（保留备份）；GPG 环境变量与 `gpg.keyname`；本地 Nacos 的 `application.version`；临时脚本/临时文件。
3. **清理因分支规约创建的本地临时分支并切回开发分支（必备，仅正式发线上模式、阶段 0–9 走完后执行）**：
   - 范围覆盖 tools、cloud、single 三个仓库（即使本次只发布了其中部分项目，也把三仓中因分支规约留下的本地临时分支一并清理），目标基线固定为：tools → `dev`、cloud → `cloud`、single → `single`。
   - 临时分支指本次发版过程中为遵守「修改项目文件前先新建本地分支」「合规/JavaDoc 修复分支」等规约而从基线切出的本地分支（如 `fix/apache-license-compliance`、`fix/javadoc-docs`、`feat/release-*`、`build/release-*` 等）；**不含** `dev` / `main` / `cloud` / `single` 等基线与已有远端对应的分支。
   - 逐仓操作（以 tools 为例，cloud 把 `dev` 换 `cloud`、single 换 `single`）：
     ```bash
     cd D:/dev/projects/gitee/spring-taybct-tools
     git fetch --all --prune
     git status --short                 # 有未提交改动先停下询问用户
     git checkout dev
     git merge --ff-only origin/dev     # 同步远端基线最新代码；不能快进先问用户
     git branch --list                  # 列出全部本地分支，识别临时分支
     # 对每个候选临时分支逐条做安全判定：
     git merge-base --is-ancestor <branch> dev && echo merged || echo NOT-merged
     git ls-remote --heads origin <branch>   # 确认远端无同名分支（多远端仓库核对所有远端）
     git branch -d <branch>                  # 仅安全删除已合并分支；禁止 -D 强删
     git branch --show-current               # 校验输出为 dev（cloud=cloud，single=single）
     ```
   - **安全判定**：同时满足「已合并进目标基线」+「远端无同名分支」+「非基线分支」才用 `git branch -d` 删除；不满足任一项（未合并、含未推送提交、有远端对应、名称不属于本次临时分支）时**保留并报告用户决定**，禁止 `git branch -D`、禁止 `git checkout --` 丢弃工作区、禁止把删除动作推到远端。
   - 汇报清理结果：每个仓库切回的基线分支、已删除的临时分支清单、保留未删的分支及原因。
4. 输出遗留项：如不够新的配置包、未发布的 single、历史缺失的博客日志、旧令牌吊销建议等。
