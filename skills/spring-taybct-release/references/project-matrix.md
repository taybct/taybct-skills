# 项目与仓库矩阵

路径以当前工作机为准；换机时按实际路径替换。远端名是 git remote 名，先 `git remote -v` 核对。

## 1. 仓库、远端、分支

| 项目 | 本地路径 | 开发/发布分支 | 远端 | 地址（简写） | 用途 |
|---|---|---|---|---|---|
| tools | `D:/dev/projects/gitee/spring-taybct-tools` | `dev`（开发）→ `main`（发布） | `origin` | gitee `taybct/spring-taybct-tools` | 开发 + 发版 |
| tools | 同上 | | `github` | github `taybct/spring-taybct-tools` | 镜像（只放 main） |
| tools | 同上 | | `gitcode` | gitcode `taybct/spring-taybct-tools` | 镜像（只放 main） |
| cloud | `D:/dev/projects/gitee/spring-taybct/spring-taybct-cloud` | `cloud` | `origin` | gitee `taybct/spring-taybct`（共享主仓） | 开发分支放 `cloud` |
| cloud | 同上 | `main` | `origin-cloud` | gitee `taybct/spring-taybct-cloud` | 发版仓库（独立仓库） |
| cloud | 同上 | `main` | `github-cloud` | github `taybct/spring-taybct-cloud` | 发版仓库 |
| cloud | 同上 | `main` | `gitcode-cloud` | gitcode `taybct/spring-taybct-cloud` | 发版仓库 |
| single | `D:/dev/projects/gitee/spring-taybct/spring-taybct-single` | `single` | `origin` | gitee `taybct/spring-taybct`（共享主仓） | 开发分支放 `single` |
| single | 同上 | `main` | `origin-single` | gitee `taybct/spring-taybct-single` | 发版仓库 |
| single | 同上 | `main` | `github-single` | github `taybct/spring-taybct-single` | 发版仓库 |
| single | 同上 | `main` | `gitcode-single` | gitcode `taybct/spring-taybct-single` | 发版仓库 |
| 主体 | `D:/dev/projects/gitee/spring-taybct/spring-taybct` | — | `origin` | gitee `taybct/spring-taybct` | 共同主载体，**不发版、不打 tag、不建 Release** |

要点：

- 发版仓库（`*-cloud`、`*-single`、`*-tools`）是**独立仓库**，只维护 `main`；共享主仓 `spring-taybct` 里只有 `cloud` / `single` 等开发分支。
- 同一个发布提交会出现在两处：共享主仓的 `cloud`/`single` 分支 + 发版仓库的 `main`（commit id 相同）。
- 推送前必须问用户要推哪几个项目、哪些远端；发布过程中一律不推。

## 2. 构建与发布物

| 项目 | 构建 | 版本来源 | 发布物 |
|---|---|---|---|
| tools | Gradle 主（`./gradlew`），Maven 副 | `gradle.properties` 的 `taybct-project.version`；`pom.xml` | 9 个模块 + BOM `spring-taybct-tools-dependencies` |
| cloud | Gradle + Maven 双构建 | 根 `pom.xml` / `gradle.properties` | 各模块 + `io.github.taybct:spring-taybct-cloud-archetype` |
| single | Gradle + Maven 双构建 | 根 `pom.xml` / `gradle.properties` | 各模块 + `io.github.taybct:spring-taybct-single-archetype` |

- tools 模块（`io.github.taybct`）：`spring-taybct-tool-cloud`、`spring-taybct-tool-core`、`spring-taybct-tool-file`、`spring-taybct-tool-launch`、`spring-taybct-tool-pki`、`spring-taybct-tool-scheduled-log-centralized`、`spring-taybct-tool-scheduling`、`spring-taybct-tool-security`、`spring-taybct-tool-wechat`、`spring-taybct-tools-dependencies`。
- BOM 固定由 `spring-taybct-tools-dependencies` 管理；cloud / single 根 pom 的 `spring-taybct-tools.version` 与 `gradle.properties` 的 `taybct-project.spring-taybct-tools.version` 指向 tools 版本。
- 第三方依赖版本由 `spring-taybct-tools-dependencies` BOM 统一管理（其 `build.gradle` 的 `dependencyManagement` 与同名 `pom.xml`）；cloud / single 根 pom 与 `gradle.properties` 只保留插件版本、构建属性、`java.version`、`spring-boot.version`、`spring-taybct-tools.version`。版本基线以外的事实（如实际 Spring Boot / Spring Cloud 版本）一律从 tools 的 BOM 声明或各仓库 `gradle.properties` / `pom.xml` 读取，不要在文档里照抄上一版本。

## 3. cloud 运行时

- 依赖 Nacos（注册发现 + 配置中心，配置里 `optional:nacos:` 拉取；常见命名空间 `taybct-3-5-x`、group `dev`）。
- 环境变量：`taybct-datasource.yml`（默认 `primary: sqlite3`，`jdbc:sqlite:${user.dir}/_ini/sqlite/taybct.db`；备选 `pgsql-db` 指向 `jdbc:postgresql://127.0.0.1:5432/taybct`）、`taybct-redis.yml`、`taybct-mq.yml`（RabbitMQ，vhost `taybct`，可选）。
- 模块与端口：auth `9000`、gateway `9102`、module-system `8101`、admin-log `8001`、admin-file `8002`、admin-websocket `8003`、admin-monitor `8000`、module-lf `8103`、module-scheduling `8102`、module-online-doc `8105`；启动 cwd 必须是 cloud 根目录（`${user.dir}` 决定 SQLite 路径）。
- `_ini/` 目录（受版本控制）：`_ini/pgsql/taybct.sql`、`_ini/sqlite/taybct.db`、`_ini/nacos/nacos-config.zip`（archetype 会打包）、`_ini/shell/`。
- 已有 `ENC(...)` 加密连接能力（SM4），见博客指南 `https://mangocrisp.github.io/code/taybct/3.5.x/guide/dbencryptedconnect.html`；模板用密文属正常，不要当作缺陷。

## 4. single 运行时

- 无 Nacos，配置在 `run/src/main/resources/`（`bootstrap.yml`、`application*.yml`），数据源可能为 `ENC(...)` 密文或指向本机 PG/SQLite。
- 只启动 1 个模块 `run`（`io.github.taybct.single.RunApplication`，端口 `9102`）。
- 默认 `java -jar` 在部分版本存在启动问题（见 `troubleshooting.md`），优先按 `local-testing.md` 的方式解包启动。

## 5. 博客

- 仓库：`D:/dev/projects/gitee/mangocrisp`（远端 `origin`=gitee、`gitcode`、`github`，均 `main`）。
- 文档目录：`src/code/taybct/3.5.x/release/<version>.md`；构建：`NODE_OPTIONS=--max-old-space-size=8192 pnpm run docs:build`（产物 `src/.vuepress/dist`）。
- GitHub Actions 构建：`https://github.com/mangocrisp/mangocrisp.github.io/actions`；线上：`https://mangocrisp.github.io/code/taybct/3.5.x/release/<version>.html`。

## 6. 相关目录（工作区）

- `release-record.md`：每次发布的流水记录。
- `tmp/release-notes/<project>-<version>.md`：中英对照发布日志草稿（**不入库**）。
- `tmp/logs/`：构建/启动日志。
