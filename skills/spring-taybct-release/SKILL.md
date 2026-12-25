---
name: spring-taybct-release
description: This skill should be used when the user wants to release a new version of the taybct framework projects (spring-taybct-tools / spring-taybct-cloud / spring-taybct-single) — 发版、版本发布、升级版本号、本地发布/本地测试、发布到 Maven 中央仓库、生成并发布 Maven archetype、给远端仓库打 tag 与写 Release 发布日志、同步更新 mangocrisp 博客发布日志。发布前先询问是“正式发线上”还是“仅本地测试”：本地测试只做版本号、本地安装与本地验证，不推远端、不上传 Central、不写 Release/博客日志。分支整理合并后必须执行开源协议合规与 JavaDoc 两道检查门禁（复用 license-compliance 与 java-doc-checker 技能）。仅适用于 taybct 系列项目；不适用于普通项目发版、独立的许可证合规修复（用 license-compliance）、独立的 JavaDoc 修复（用 java-doc-checker）、单独创建 Spring Boot 脚手架（用 spring-boot-maven-archetype）。
agent_created: true
---

# Spring-Taybct 版本发布

把 taybct 框架的一个版本从分支收口一直发布到 Maven 中央仓库、Git 远端 Release 与博客发布日志的完整流程；同时支持**仅本地测试**的轻量模式（只升级版本号、本地安装、本地验证，不推远端、不上传 Central、不写文档与日志）。

## 发布模式（阶段 0 必问）

| 模式 | 做什么 | 不做什么 |
|---|---|---|
| **仅本地测试（local）** | 阶段 0–2 确认范围/版本号/同步版本 → 阶段 1.5 开源协议与 JavaDoc 检查门禁 → 阶段 3 本地安装与验证（tools `publishToMavenLocal`、cloud/single `mvn install`）→ 阶段 4 archetype 本地安装（可 `-Dgpg.skip=true`）与示例项目 `init / run / verify` → 交付本地验证结果 | 不推送任何分支/tag 到远端；不上传 Maven 中央仓库；不创建 Gitee/GitHub/GitCode Release；不写发布日志/博客；默认不提交（如需本地 commit 另行问用户） |
| **正式发线上（online）** | 阶段 0–9 全流程：本地测试 → 中央仓库上传与校验 → 提交/推送/tag → 三平台 Release → 博客发布日志 → 收尾 | —— |

> 本地测试模式不是“删步骤”，而是**止步于阶段 4**：阶段 5–9 以及发布日志、博客、Release 全部跳过；验证通过后停在该版本号的本地产物上，等用户决定何时正式发线上。

## 适用范围

- **适用**：taybct 框架 `spring-taybct-tools`、`spring-taybct-cloud`、`spring-taybct-single` 的版本发布与补发（含分支收口后的开源协议合规与 JavaDoc 门禁、archetype、tag、Release、博客日志）。
- **不适用**：独立的许可证合规修复（用 `license-compliance`）、独立的 JavaDoc 修复（用 `java-doc-checker`）；新建普通 Spring Boot 工程（用 `spring-boot-maven-archetype`）；`spring-taybct` 不再发版，只作 cloud / single 的共同主载体。
- 阶段 1.5 复用 `license-compliance` 与 `java-doc-checker` 两个技能的检查脚本与判定标准，不重复实现；发版中涉及大规模合规/文档修复时，可切到对应技能按完整流程执行后再回到本流程。
- 仓库路径、远端映射、模块端口等固定信息见 `references/project-matrix.md`。
- 按阶段推进，每个阶段先向用户确认需要确认的事项（见红线），不要跳步。

## 红线（必须遵守，优先级高于流程效率）

1. **先问发布模式**：阶段 0 第一个问题固定是“本次正式发线上，还是仅本地测试？”。未得到明确回答前不得 push、不得上传 Maven 中央仓库、不得创建 tag/Release、不得写发布日志或博客。
   - **仅本地测试**：只做版本号、本地安装（tools `publishToMavenLocal`；cloud/single `mvn -o -B clean install -DskipTests -Dgpg.skip=true`；archetype 本地安装可 `-Dgpg.skip=true`）、生成示例项目并 `init / run / verify` 验证；**不**推送远端分支/tag、**不**上传 Central、**不**写 Release/博客/发布日志、**默认不提交**（本地 commit 需另行问用户）。凭据/GPG 缺失不阻塞本地模式。
   - **正式发线上**：才执行阶段 5–9、提交推送、tag、三平台 Release、发布日志与博客，均按后续红线执行。
2. **发布顺序**：`tools` 先发，`cloud` / `single` 都依赖它；`cloud` 与 `single` 相互独立，**是否发布由用户决定**（single 可能暂不发布，流程仍保留其步骤）。
3. **版本号先问用户**：默认“当前小版本 +1”；Maven（pom.xml）与 Gradle（gradle.properties）两套构建版本必须统一；发现版本/依赖作用域冲突先问用户，不自行决定。
4. **合并分支先问用户**：列出本地与远端全部分支及合并状态后询问要合并哪些；AI 不得自行合并或变基。
5. **未跟踪文件先问用户**：不得自行提交、删除或忽略；缺少 `pom.xml` / `build.gradle` 的模块先问是否补齐。
6. **发布期间不推远端**：分支合并、版本修改、运行验证修复等所有改动在发布完成或用户指示前都不 push；**推送前必须先问用户要推 tools / cloud / single 中的哪几个**（仅正式发线上模式适用）。
7. **AI 严禁自行 publish 到 Maven 中央仓库**：只做上传 + 校验，把 `deploymentId` 与校验结果告知用户，等用户明确指示才触发 publish。
8. **本地测试前先问环境**：Nacos（cloud 必须）→ Redis（必须）→ 数据库（默认 SQLite；若用 PostgreSQL 需先问是否转换为 sqlite）→ RabbitMQ（可选）；由 AI 自行验证连通，不依赖用户口头确认。前端地址**每次由用户现给**，AI 启动并打开浏览器，用户回复验证完毕后才进入下一步；验证后关闭本次启动的全部前后端，不动用户自有的 Nacos / Redis / PG / RabbitMQ。
9. **发布日志不写入仓库文件**（禁止 `docs/releases/*.md`）：只写在远端仓库的 **Releases** 页面；tag 用版本号、annotated tag、message 为日志正文；中英对照；`Commit` 字段写 tag 指向的提交，或把字段改名为「基线提交 / Code Baseline」。仅正式发线上模式需要。
10. **`origin`（gitee `taybct/spring-taybct`）不发布 Releases、不打版本 tag**；发布日志只同步到各发版仓库（tools：gitee/github/gitcode 的 `spring-taybct-tools`；cloud：`origin-cloud`/`github-cloud`/`gitcode-cloud`；single：`origin-single`/`github-single`/`gitcode-single`）。
11. **GitCode 建 Release 必须带 `release_status=latest`**，否则“最新发布”仍指向上一个版本。
12. **发布 cloud archetype 前必须重新导出 Nacos 配置**到 `spring-taybct-cloud/_ini/nacos/nacos-config.zip` 并提交，否则 archetype 会携带旧配置。
13. **如实报告**：任何一步失败（构建、启动、上传、校验、Actions）都说明失败阶段与原因，不要把未验证的产物描述为已验证。
14. **分支收口后必过合规与 JavaDoc 门禁（阶段 1.5）**：合并完成后必须检查开源协议配置（LICENSE / NOTICE / 统一文件头 / 第三方依赖声明 `THIRD-PARTY.txt` / 打包附带许可 / 许可证兼容性）与 JavaDoc 生成（error 清零、warning 逐项处理或说明），两种发布模式都执行；FAIL / `[ERROR]` 不得带进后续构建与发版。需修复时执行两技能的分支规约：**先从发布基线新建本地修复分支**（tools `dev`、cloud `cloud`、single `single`），在本地合并远端基线最新代码并确认无冲突后再合并回发布分支；不得直接在基线分支改、不得 `-Xdoclint:none` 屏蔽、不得覆盖/改写第三方版权头、不得对二进制文件做文本替换；发布期间仍不 push，推送按阶段 6 统一询问用户。
15. **线上发布收尾必须清理临时分支并切回开发分支（阶段 9 最后一步）**：仅正式发线上模式、且阶段 0–9 全部走完后执行——在 tools、cloud、single 三个仓库中删除所有因分支规约（发版、合规/JavaDoc 修复、版本同步等）创建的本地临时分支，并切回原开发基线：tools → `dev`、cloud → `cloud`、single → `single`。只删「已合并进基线且远端无同名分支」的本地临时分支，用 `git branch -d`；**禁止 `-D` 强删**，禁止删除 `dev`/`main`/`cloud`/`single` 等基线与有远端对应的分支；未合并或有远端对应的分支先向用户报告并由用户决定。仅本地测试模式不强制清理，保留现场。

## 发布流程总览

| 阶段 | 内容 | 关键产物 / 判定 | 详见 |
|---|---|---|---|
| 0 | 发布前确认：**先问发布模式（仅本地测试 / 正式发线上）**、范围、顺序、版本号、凭据与环境 | 用户明确模式与版本号 | `references/release-steps.md` §0 |
| 1 | 分支收口：fetch、列分支、合并、未跟踪文件 | 用户指定合并哪些分支 | §1 |
| **1.5** | **发布前合规与文档门禁**：开源协议配置（LICENSE / NOTICE / 统一文件头 / THIRD-PARTY / 打包许可）、JavaDoc 生成检查；有问题按对应技能新建修复分支处理 | 合规 FAIL 清零、JavaDoc error 清零、warning 逐项确认 | §1.5、`references/compliance-gates.md` |
| 2 | 版本号与 Maven/Gradle 双构建同步 | `check-version-sync.py` 通过 | §2 |
| 3 | 本地测试：tools 本地发布、cloud/single 编译、pgsql→sqlite、Nacos 导出、启动前后端并让用户验证 | 用户回复“验证完毕” | §3、`references/local-testing.md` |
| 4 | Archetype 生成、后处理、本地安装、示例项目验证（本地模式可用 `-Dgpg.skip=true`） | 无 `${...}` 残留；示例 `init/run/verify` 通过 | §4、`references/archetype-and-central.md` |

**仅本地测试模式到此结束**：交付版本号、本地产物坐标（本地 Maven 仓库路径）、示例项目验证结果；不提交、不推送、不上传 Central、不写发布日志/博客。

**正式发线上模式继续**：

| 阶段 | 内容 | 关键产物 / 判定 | 详见 |
|---|---|---|---|
| 5 | Maven 中央仓库上传 + 校验，等用户 publish，轮询上线 | deploymentId 交用户；repo1 可查 | §5、`references/archetype-and-central.md` |
| 6 | 提交、打 annotated tag、按用户指定推送分支与 tag | 三个发版仓库 tag 就位 | §6 |
| 7 | 写中英对照发布日志并创建各平台 Release | 三平台 latest = 新版本 | §7、`references/releases-and-blog.md` |
| 8 | 更新 mangocrisp 博客发布日志并验证线上 | GitHub Actions 成功、线上 200 | §8、`references/releases-and-blog.md` |
| 9 | 收尾：记录、凭据与环境清理、遗留项；**删除三项目因分支规约创建的本地临时分支并切回 dev / cloud / single** | `release-record.md` 更新；三仓当前分支为开发基线 | §9 |

## 项目要点速查

| 项目 | 本地仓库 | 发布分支 | 构建 | 发布物 |
|---|---|---|---|---|
| `spring-taybct-tools` | `D:/dev/projects/gitee/spring-taybct-tools` | `dev` → `main` | Gradle 主 / Maven 副 | 9 个模块 + `spring-taybct-tools-dependencies`（BOM） |
| `spring-taybct-cloud` | `D:/dev/projects/gitee/spring-taybct/spring-taybct-cloud` | `cloud` | Gradle / Maven 双构建 | 各模块 + `spring-taybct-cloud-archetype`（+ Nacos 配置包） |
| `spring-taybct-single` | `D:/dev/projects/gitee/spring-taybct/spring-taybct-single` | `single` | Gradle / Maven 双构建 | 各模块 + `spring-taybct-single-archetype` |

- tools 默认 Gradle；cloud / single 两套构建并存，改版本两边都要改。
- cloud 依赖 Nacos（注册 + 配置）与 Redis；single 无 Nacos，配置在 `run/src/main/resources/` 本地 yml。cloud 的 Nacos 3.1.0 控制台在 8080、OpenAPI 在 8848（`nacos/nacos`，首次需初始化管理员密码）；本地中间件可由生成项目根的 `python taybct.py init` 按 `docker-compose.yml` 拉起（镜像缺失时多源回退拉取，可用 `--registry` / `TAYBCT_IMAGE_REGISTRY` 指定镜像源；离线环境用 `images save` / `images load` 配合 `init --no-pull`，镜像 tar 不入库；宿主机端口被其他服务占用时 `init` 不复用未知服务，而是自动改用空闲端口启动容器，映射写入 `.taybct/ports.json`（Nacos 主端口与 gRPC 成对 +1000），并同步改写 Nacos 中间件配置 / single 数据源 ENC URL，`run` 自动注入 Nacos 地址与 Redis/MQ/ES/RustFS 端口参数；compose 宿主机端口可用 `TAYBCT_*_PORT` 环境变量覆盖）。选装中间件 `init --with mq,es,logstash/elk,rustfs`：RabbitMQ 官方 `rabbitmq:3.13-management` 镜像缺少 `x-delayed-message` 插件，`init --with mq` 会自动下载 `rabbitmq_delayed_message_exchange-3.13.0.ez` 到 `.taybct/rabbitmq/`（可用 `TAYBCT_RABBITMQ_PLUGIN_URL` 覆盖地址或手动放入缓存），拷贝进容器并在线启用且校验为 `[E*]` 运行状态（容器重建后重新 init 自动补装）；ES 索引 `taybct_api_log` + Logstash JDBC 同步 `api_log` 表（管道/模板在 `_ini/logstash/`，驱动缓存 `.taybct/jdbc/`，建议发版前用示例项目验证 `init --with elk,rustfs`）；RustFS（`rustfs/rustfs:1.1.0`，19000/19001）替代社区 MinIO，`taybct-file.yml`/`application-file.yml` 的 `taybct.file.type: rustfs` 启用。证书/密钥：脚手架随附 `jwt.jks`/`rsa.jks`/`sm2.jks`/`sm3.key`/`sm4.key` 为公开默认值（指纹在 `_ini/keys/bundled-fingerprints.json`）；首次 `init` 自动调用 `GenKeys#rotate`（cloud：`*-modules/*-module-system`，single：`run`，均需 Maven/Gradle）轮换为项目专属密钥（默认有效期 3650 天），重新加密 `ENC(...)` 配置，并把 `sys_user` 全部用户密码重置为 `SM3(123456)`+`SM4`（`--default-password` 可改；更新 `_ini/sqlite/taybct.db`/`_ini/pgsql/taybct.sql` 与已初始化 PostgreSQL）；已轮换后再次 init 不重置密码；`--keep-keys` 仅本机调试（verify 警告）；手动命令 `python taybct.py keys status|rotate`；生成项目的 `verify` 为 6/6（源仓库因仍是默认密钥会 5/5+1 WARN）。
- 推送去向（推送前先问用户）：
  - tools：`main` → `origin`、`github`、`gitcode`（三个独立仓库均为 `spring-taybct-tools`）。
  - cloud：`cloud` → `origin`（共享主仓 gitee `spring-taybct`）；`main` → `origin-cloud`、`github-cloud`、`gitcode-cloud`（独立发版仓库，只有 `main`）；tag 只推三个发版仓库。
  - single 同 cloud：`single` → `origin`；`main` 与 tag → `origin-single`、`github-single`、`gitcode-single`。

## 自带脚本

| 脚本 | 用途 |
|---|---|
| `scripts/archetype_postprocess.py cloud\|single [--repo <path>]` | 加工 `mvn archetype:create-from-project` 产物（工具坐标、占位符、fileSet、插件配置） |
| `scripts/pg_to_sqlite.py` | PostgreSQL → SQLite 结构与数据转换（需 `pip install pg8000`） |
| `scripts/nacos_export_config.py` | 导出 Nacos 配置覆盖 `_ini/nacos/nacos-config.zip`（Nacos 3.x v3 接口） |
| `scripts/create_release.py` | 读取发布日志 md，在 Gitee / GitHub / GitCode 发版仓库创建/更新 Release（GitCode 自动设 latest） |

## 参考文档

| 文档 | 内容 |
|---|---|
| `references/release-steps.md` | 阶段 0–9（含 1.5）的逐步操作、命令与判定标准 |
| `references/compliance-gates.md` | 阶段 1.5 开源协议与 JavaDoc 门禁细则（复用 `license-compliance` / `java-doc-checker`） |
| `references/project-matrix.md` | 仓库 / 远端 / 分支 / 模块 / 端口 / 坐标 / archetype 命名等固定信息 |
| `references/local-testing.md` | 环境探测、Nacos 导出、pgsql→sqlite、cloud/single/示例项目启动与关闭、前端处理 |
| `references/archetype-and-central.md` | archetype 生成到示例验证、GPG 签名、Central 上传/等待 publish/上线核验 |
| `references/releases-and-blog.md` | 发布日志模板（中英）、tag、三平台 Release API、博客发布日志规范 |
| `references/troubleshooting.md` | 已知坑与排查（Nacos API 410、GitCode latest、bcprov、代理、pnpm 等） |

## 约束

- **本地测试模式**：只到阶段 4（含阶段 1.5 只读检查），不提交、不推送、不上传 Central、不写 Release/博客/发布日志；凭据/GPG 缺失不阻塞。
- **正式发线上模式**：阶段 0–5（含阶段 1.5 门禁）全部通过前不要提交推送；提交前确认没有把发布日志写成仓库文件；全流程走完后必须执行阶段 9 的临时分支清理与开发基线切回。
- 所有 API 令牌、密码只从环境变量或用户配置文件读取，不写入仓库、不在输出中回显明文。
- 面向用户汇报时给出：发布模式、版本号、产物坐标（本地或 Central）、deploymentId（线上）、tag/Release 链接（线上）、验证结果与遗留项。
