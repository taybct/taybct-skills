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

## 7. 代码规约

- **禁止同包同名类覆盖**：业务项目不得在框架实现包 `io.github.taybct.tool.*` / `io.github.mangocrisp.*` 下新建类，也不得创建与框架 jar 内类同 FQCN 的类（classpath 遮蔽，升级后官方修复与安全补丁会被静默绕过）；`io.github.taybct.module.*`、`io.github.taybct.admin.*` 等脚手架业务包与自有根包是正常业务代码位置，不要误拦。定制走扩展点（接口 + 默认实现、`@ConditionalOnMissingBean`、配置项），缺陷提 Issue/PR，临时绕过放在自己的业务包并在 `_ini/patches/` 留档。cloud / single 根目录带 `check-class-override.py`（随 archetype 进入生成项目；只拦框架实现包与框架补丁类 FQCN，仅含 `spring-taybct-tool-core` 等模块的框架实现源仓库自动 SKIP），示例项目验收时执行应返回 0。
- **禁止硬编码凭据**：cloud / single 根 pom 的 `docker.registry.username` / `docker.registry.password` 只允许引用 `${env.DOCKER_REGISTRY_USERNAME}` / `${env.DOCKER_REGISTRY_PASSWORD}`，`gradle.properties` 不再保留这两项；Gradle 侧构建镜像前用 `docker login`，不要往仓库写默认账号密码。
- **AI 原生规约随脚手架分发**：cloud / single 根目录带 `AGENTS.md`（AI 必读完整规约：三层 L1/L2/L3 边界、只写 L3、禁止同包同名覆盖、禁止部署/生产操作、依赖版本由 BOM 管理、构建与检查命令、升级规则）与 `llms.txt`（精简索引与关键文件链接），两者随 archetype 进入生成项目根目录；`archetype_postprocess.py` 的 `verify()` 校验其存在且非空，缺失即阶段 4 失败。
- **机器可读规约 `spec/` 三件套随脚手架分发**：cloud / single 根目录 `spec/framework-spec.json`（框架版本与基线、L1/L2/L3 边界与可写范围、必须继承的基类/接口、核心注解、禁止清单、扩展点、检查命令与升级步骤）、`spec/compatibility-matrix.yaml`（JDK/Spring Boot/Spring Cloud/Alibaba 基线、上游 EOL、`distribution`、各中间件 `server` 版本范围 + 客户端 SDK + `local-dev`/`production` 分界；cloud 含 Nacos/Sentinel，single 为本地配置文件模式）、`spec/changelog.json`（按版本倒序的发布与热修复记录：`breaking`/`security`/`baseline`/`artifacts`/`changes`/`migrations`/`middleware`/`handover`/`manualConfirm`）。两份仓库的 `changelog.json` 保持一致，`framework-spec.json` 与矩阵用 `scaffold` / `distribution.archetype` 区分脚手架。`archetype_postprocess.py` 的 `restore_ai_specs()` 按原文覆盖模板，`verify_spec_contract()` 校验存在、逐字节一致、无 Velocity 残留，且版本/基线/坐标与根 pom 一致；任意一项不符阶段 4 失败。发版时须同步更新这三份文件中的版本字段。
- **本地开发 CLI 与中间件编排随脚手架分发**：cloud / single 根目录带 `taybct.py`（`init` / `run` / `verify` 最小集，配套 `taybct`、`taybct.cmd`）与 `docker-compose.yml`（本地开发中间件，镜像与端口对齐 `spec/compatibility-matrix.yaml` 的 `local-dev` 段），均属 L2 脚手架、随 archetype 进入生成项目。`init` 拉起必需中间件并导入 Nacos 配置（cloud：Nacos 3.x v3 管理 API，首次自动初始化管理员 `nacos/nacos` 并创建 `taybct-3-5-x` 命名空间）或初始化 PostgreSQL（single）；选装中间件用 `--with`（逗号分隔：`mq` RabbitMQ（官方 `rabbitmq:3.13-management` 镜像无延迟插件，`init` 自动下载 `rabbitmq_delayed_message_exchange-3.13.0.ez` 到 `.taybct/rabbitmq/`、拷入容器并在线启用校验 `[E*]`；`TAYBCT_RABBITMQ_PLUGIN_URL` 可覆盖下载地址；容器重建后重新 init 自动补装）、`es` Elasticsearch 8 单节点本地关安全、`logstash`/`elk` ES+Logstash、`rustfs` RustFS 对象存储替代 MinIO），对应 compose profiles `mq`/`es`/`logstash`/`rustfs`；Logstash 管道与索引模板在 `_ini/logstash/`（`api-log-pg.conf` / `api-log-sqlite.conf`，JDBC 按 `api_log.id` 增量同步到 `taybct_api_log`，对应 `spring-taybct-admin-log` 的 `io.github.taybct.admin.log.es`；驱动 jar 由 init 下载到 `.taybct/jdbc/`，索引模板 `taybct_api_log.json` 由 init 在 ES 就绪后 PUT；`spring-boot-starter-data-elasticsearch` 为 provided/optional，启用 `apiLog/es/page` 需改为运行期依赖）；`run` 构建并后台启动（single 自动 `java -Djarmode=tools` 解包 + 平坦 classpath 启动，规避 `java -jar` 的 bootstrap 加载与 bcprov 验签问题）；`verify` 校验规约文件、两个检查脚本、compose/兼容矩阵一致性与证书密钥是否已轮换（生成项目 init 轮换后应 6/6 通过；源仓库仍为脚手架默认密钥时为 5/5 + 1 WARN）。证书/密钥：脚手架随附 `jwt.jks`/`rsa.jks`/`sm2.jks`/`sm3.key`/`sm4.key`（cloud `*-common/src/main/resources`，single `run/src/main/resources`）为公开默认值，指纹见 `_ini/keys/bundled-fingerprints.json`；首次 `init`（除非 `--keep-keys`）自动调用 `GenKeys#rotate` 轮换（默认有效期 3650 天，`keys rotate --validity-days` 可调），用新 `sm4.key` 重新加密配置/`nacos-config.zip` 中的 `ENC(...)`，并把 `sys_user` 全部用户密码重置为 `SM3(默认密码 123456)` 再 `SM4` 加密（`--default-password` 可改，同时更新 `_ini/sqlite/taybct.db`、`_ini/pgsql/taybct.sql` 与已初始化本地 PostgreSQL）；已轮换项目再次 init 不重置密码；手动 `python taybct.py keys status` / `keys rotate [--default-password ...] [--skip-db]`；默认密码仅用于本地首次登录。镜像方面：`init` 本地已有镜像直接复用，缺失时按 `--registry` / 环境变量 `TAYBCT_IMAGE_REGISTRY` → Docker 已配置镜像加速 → `registry-1.docker.io` 直连的顺序回退拉取并自动 `docker tag` 为标准镜像名，全部失败给出替换源与离线指引；`images save` / `images load` 导出/导入离线 tar（默认 `.taybct/images/`，已进 `.gitignore` 与 archetype 排除项，不得入库或打进模板），配合 `init --no-pull` 用于内网离线环境。端口冲突：默认宿主机端口被占用时 `init` 不会复用未知本机服务，而是自动改用空闲端口启动容器（映射写入 `.taybct/ports.json`，Nacos 主端口/gRPC 按 +1000 成对；重复 init 沿用，默认端口空闲后回到默认），并同步改写导入 Nacos 的中间件端口（single 重新加密 `application-datasource.yml` 的 ENC URL、Logstash JDBC 地址），`run` 自动注入 Nacos 地址与 Redis/MQ/ES/RustFS 端口参数；compose 端口可由 `TAYBCT_*_PORT` 环境变量覆盖。改中间件版本或端口时须同步 `docker-compose.yml`、`spec/compatibility-matrix.yaml` 与 `spec/framework-spec.json`。
