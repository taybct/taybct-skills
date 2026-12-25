---
name: spring-taybct-release
description: This skill should be used when the user wants to release a new version of the taybct framework projects (spring-taybct-tools / spring-taybct-cloud / spring-taybct-single) — 发版、版本发布、升级版本号、发布到 Maven 中央仓库、生成并发布 Maven archetype、给远端仓库打 tag 与写 Release 发布日志、同步更新 mangocrisp 博客发布日志。仅适用于 taybct 系列项目；不适用于普通项目发版、许可证合规（用 license-compliance）、单独创建 Spring Boot 脚手架（用 spring-boot-maven-archetype）。
agent_created: true
---

# Spring-Taybct 版本发布

把 taybct 框架的一个版本从分支收口一直发布到 Maven 中央仓库、Git 远端 Release 与博客发布日志的完整流程。

## 适用范围

- **适用**：taybct 框架 `spring-taybct-tools`、`spring-taybct-cloud`、`spring-taybct-single` 的版本发布与补发（含 archetype、tag、Release、博客日志）。
- **不适用**：许可证合规修复（用 `license-compliance`）；新建普通 Spring Boot 工程（用 `spring-boot-maven-archetype`）；`spring-taybct` 不再发版，只作 cloud / single 的共同主载体。
- 仓库路径、远端映射、模块端口等固定信息见 `references/project-matrix.md`。
- 按阶段推进，每个阶段先向用户确认需要确认的事项（见红线），不要跳步。

## 红线（必须遵守，优先级高于流程效率）

1. **发布顺序**：`tools` 先发，`cloud` / `single` 都依赖它；`cloud` 与 `single` 相互独立，**是否发布由用户决定**（single 可能暂不发布，流程仍保留其步骤）。
2. **版本号先问用户**：默认“当前小版本 +1”；Maven（pom.xml）与 Gradle（gradle.properties）两套构建版本必须统一；发现版本/依赖作用域冲突先问用户，不自行决定。
3. **合并分支先问用户**：列出本地与远端全部分支及合并状态后询问要合并哪些；AI 不得自行合并或变基。
4. **未跟踪文件先问用户**：不得自行提交、删除或忽略；缺少 `pom.xml` / `build.gradle` 的模块先问是否补齐。
5. **发布期间不推远端**：分支合并、版本修改、运行验证修复等所有改动在发布完成或用户指示前都不 push；**推送前必须先问用户要推 tools / cloud / single 中的哪几个**。
6. **AI 严禁自行 publish 到 Maven 中央仓库**：只做上传 + 校验，把 `deploymentId` 与校验结果告知用户，等用户明确指示才触发 publish。
7. **本地测试前先问环境**：Nacos（cloud 必须）→ Redis（必须）→ 数据库（默认 SQLite；若用 PostgreSQL 需先问是否转换为 sqlite）→ RabbitMQ（可选）；由 AI 自行验证连通，不依赖用户口头确认。前端地址**每次由用户现给**，AI 启动并打开浏览器，用户回复验证完毕后才进入下一步；验证后关闭本次启动的全部前后端，不动用户自有的 Nacos / Redis / PG / RabbitMQ。
8. **发布日志不写入仓库文件**（禁止 `docs/releases/*.md`）：只写在远端仓库的 **Releases** 页面；tag 用版本号、annotated tag、message 为日志正文；中英对照；`Commit` 字段写 tag 指向的提交，或把字段改名为「基线提交 / Code Baseline」。
9. **`origin`（gitee `taybct/spring-taybct`）不发布 Releases、不打版本 tag**；发布日志只同步到各发版仓库（tools：gitee/github/gitcode 的 `spring-taybct-tools`；cloud：`origin-cloud`/`github-cloud`/`gitcode-cloud`；single：`origin-single`/`github-single`/`gitcode-single`）。
10. **GitCode 建 Release 必须带 `release_status=latest`**，否则“最新发布”仍指向上一个版本。
11. **发布 cloud archetype 前必须重新导出 Nacos 配置**到 `spring-taybct-cloud/_ini/nacos/nacos-config.zip` 并提交，否则 archetype 会携带旧配置。
12. **如实报告**：任何一步失败（构建、启动、上传、校验、Actions）都说明失败阶段与原因，不要把未验证的产物描述为已验证。

## 发布流程总览

| 阶段 | 内容 | 关键产物 / 判定 | 详见 |
|---|---|---|---|
| 0 | 发布前确认：范围、顺序、版本号、凭据与环境 | 用户确认版本号；令牌、GPG、Maven settings 可用 | `references/release-steps.md` §0 |
| 1 | 分支收口：fetch、列分支、合并、未跟踪文件 | 用户指定合并哪些分支 | §1 |
| 2 | 版本号与 Maven/Gradle 双构建同步 | `check-version-sync.py` 通过 | §2 |
| 3 | 本地测试：tools 本地发布、cloud/single 编译、pgsql→sqlite、Nacos 导出、启动前后端并让用户验证 | 用户回复“验证完毕” | §3、`references/local-testing.md` |
| 4 | Archetype 生成、后处理、本地签名安装、示例项目验证 | 无 `${...}` 残留；示例可启动 | §4、`references/archetype-and-central.md` |
| 5 | Maven 中央仓库上传 + 校验，等用户 publish，轮询上线 | deploymentId 交用户；repo1 可查 | §5、`references/archetype-and-central.md` |
| 6 | 提交、打 annotated tag、按用户指定推送分支与 tag | 三个发版仓库 tag 就位 | §6 |
| 7 | 写中英对照发布日志并创建各平台 Release | 三平台 latest = 新版本 | §7、`references/releases-and-blog.md` |
| 8 | 更新 mangocrisp 博客发布日志并验证线上 | GitHub Actions 成功、线上 200 | §8、`references/releases-and-blog.md` |
| 9 | 收尾：记录、凭据与环境清理、遗留项 | `release-record.md` 更新 | §9 |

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
| `references/release-steps.md` | 阶段 0–9 的逐步操作、命令与判定标准 |
| `references/project-matrix.md` | 仓库 / 远端 / 分支 / 模块 / 端口 / 坐标 / archetype 命名等固定信息 |
| `references/local-testing.md` | 环境探测、Nacos 导出、pgsql→sqlite、cloud/single/示例项目启动与关闭、前端处理 |
| `references/archetype-and-central.md` | archetype 生成到示例验证、GPG 签名、Central 上传/等待 publish/上线核验 |
| `references/releases-and-blog.md` | 发布日志模板（中英）、tag、三平台 Release API、博客发布日志规范 |
| `references/troubleshooting.md` | 已知坑与排查（Nacos API 410、GitCode latest、bcprov、bootstrap、代理、pnpm 等） |

## 约束

- 阶段 0–5 全部通过前不要提交推送；提交前确认没有把发布日志写成仓库文件。
- 所有 API 令牌、密码只从环境变量或用户配置文件读取，不写入仓库、不在输出中回显明文。
- 面向用户汇报时给出：版本号、产物坐标、deploymentId、tag/Release 链接、验证结果与遗留项。
