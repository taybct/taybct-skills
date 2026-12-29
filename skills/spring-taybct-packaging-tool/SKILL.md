---
name: spring-taybct-packaging-tool
description: This skill should be used when the user wants to package a Spring Boot / Spring TayBct project into runnable JAR(s) and optionally deliver them to a deployment target（打包 Spring Boot 项目、产出 jar 包、补齐打包配置、把源码打进可执行 jar、排除 resources 资源、手动部署时按需交付 *-sources.jar 源码包、可选打包前端并按 config.json 选择前端打包配置、前后端产物一起交付、前后端完整部署方案文档、推送到 Docker 或自定义包仓库）。触发词：打包项目、打 jar 包、打包前端、前端 dist、config.json 打包配置、构建产物、部署包、发到 docker、推送镜像、推送包仓库、生成部署文档。适用于 Maven / Gradle / 双构建后端与配套前端（monorepo 或普通 Vite 项目），尤其是 spring-taybct-tools / cloud / single 及其生成项目；不适用于框架版本发版（用 spring-taybct-release）、JavaDoc 检查（用 java-doc-checker）、许可证合规（用 license-compliance）。
agent_created: true
---

# Spring Boot / TayBct 项目打包与交付

把指定 Spring Boot 项目打包为可执行 jar（单体 1 个、微服务多个），按用户选择交付产物，并**无论选择哪种交付方式都产出完整部署方案文档**。

## 红线（必须遵守，优先级高于流程效率）

1. **阶段 0 第一个问题固定是项目路径**：未得到用户明确的项目绝对路径前，不探测、不构建、不改任何文件。
2. **双构建默认 Gradle**：同时存在 `pom.xml` 与 `build.gradle` / `build.gradle.kts` 时，默认使用 Gradle 打包；只有用户明确指定 Maven 才改用 Maven。
3. **已有打包配置不覆盖**：现有 `spring-boot-maven-plugin` / `org.springframework.boot` 插件与 `bootJar` 配置可正常工作时，原样使用；只有缺失或无法满足用户要求（源码打进可执行 jar、`*-sources.jar` 源码包、资源排除）时才最小化补齐。
4. **改任何项目文件前必须先新建本地分支**（用户强制协作规约）：含补齐构建配置、排除 resources、新增 Dockerfile / 启动脚本 / 配置等。基线映射：`spring-taybct-tools` → `dev`；`spring-taybct-cloud` → `cloud`；`spring-taybct-single` → `single`；其余仓库按各自默认主干（`main` 优先，其次 `master`）。不得直接在基线分支改；工作区已有未提交改动时先告知并只处理本次相关文件，禁止 `git add -A`、未跟踪文件一律不动。
5. **合并远端基线最新代码后再提交/推送**：补丁在本地分支验证通过后，先 `git fetch` + `git merge` 远端对应基线分支，确认无冲突再合并回基线分支；推送前再次向用户确认目标远端与分支。
6. **凭据不落盘、不回显**：Docker 地址/用户名/密码、自定义包仓库地址/用户名/密码/token 只从用户输入或环境变量获取，用 `--password-stdin` / 环境变量传递；不得写入仓库文件、部署文档、日志或提交历史，不得在回复中回显明文。
7. **部署文档任何选择都必须产出**：即使用户选 A 手动部署或 D 自定义，也要生成包含环境、中间件、启动脚本、注意事项的完整部署文档并交给用户。
8. **如实报告**：探测、配置补齐、打包、镜像构建、推送任一环节失败，必须说明失败阶段与原因，不得把未验证的产物描述为已验证。
9. **两个源码问题严格分阶段、互不耦合，禁止提前询问 `*-sources.jar`**：
   - **阶段 2 A 只问「是否将源码打进可执行 jar 包」**：把 `src/main/java` 下的 `.java` 源文件复制进可执行 jar 内部（如 `BOOT-INF/classes/src/main/java/`）。**此阶段绝对不要问「是否需要源码包 / `*-sources.jar`」**，也不要把 A 项表述成"是否需要源码包"。用户选"是"时，即使后续手动部署时选了不需要 `*-sources.jar`，可执行 jar 内也必须含源码。
   - **「是否需要交付 `*-sources.jar` 源码包」只在阶段 4 用户选 A「自己手动部署」之后单独询问**：打包阶段不询问、不主动删除已生成的 `*-sources.jar`；选"否"才不交付并删除本次打包已生成的 `*-sources.jar`；删除范围仅限构建目录（`target/`、`build/libs/`）与本次交付目录（`--out`），不得触碰项目内其他 jar、git 跟踪文件或用户手工放置的文件。
   - 打包后用 `zipfile` 抽检可执行 jar 内的 `.java` 文件数量，如实写入报告并核对阶段 2 A 项结果。
10. **前端打包规约**：
    - 必须在阶段 2 询问「是否同时打包前端」，选"否"则只处理后端；选"是"且未明确前端目录时，先探测后端项目内/同级前端目录，无法唯一确定再请用户提供前端绝对路径，不得擅自用无关前端仓库。
    - 选"是"后必须再询问**前端打包配置**：优先列出 `config.json` 中的配置项供用户选择；若项目没有 `config.json`（如部分 monorepo / vue-pure-admin 使用 `.env.*` 与 `build:*` 脚本），如实告知并列出探测到的 `.env` 模式与 `build` 脚本选项供选择，不得假装存在 `config.json`。
    - 不覆盖 `config.json` / `.env` 原文件内容；脚本通过项目既有构建脚本与 `--mode` / 环境变量消费所选配置。若项目要求改写运行时配置文件（如 `public/config.json`）才能生效，需先按红线 4 在前端仓库新建本地分支，最小化改动并在交付时说明。
    - 前端构建依赖 Node 与包管理器（优先 `pnpm`），版本须满足前端 `package.json` 的 `engines`；环境不满足时先说明并按用户同意处理（可参考 `spring-taybct-init` 的 nvm 方案），不要硬跑失败后谎报成功。
    - 前端产物（`<name>-dist/` 目录与 `<name>-dist.zip`）必须与后端 jar 放在同一交付目录 `<工作区>/dist` 并一起交付；部署文档必须包含前端部署方案与注意事项。

## 阶段 0：询问项目路径（必做，第一句）

向用户询问要打包的项目绝对路径，并说明如为 Spring TayBct 仓库会按其对应基线分支建分支操作。拿到路径后先只读探测：

```bash
python scripts/inspect_project.py --repo <项目绝对路径> --out <工作区>/inspect.json
```

脚本输出：构建工具（Gradle/Maven/双构建）、多模块与可启动模块、现有打包插件、resources 目录与文件类型统计、现有说明文档与 Dockerfile、Git 当前分支/基线推断/工作区状态、JDK 版本线索。

## 阶段 1：构建工具与打包配置确认

按探测结果处理（细则见 `references/build-config.md`）：

| 情况 | 处理 |
|---|---|
| 同时有 Maven + Gradle | **默认 Gradle**，向用户说明；用户指定 Maven 时改用 Maven |
| 已有可用打包配置 | 原样使用，只执行打包，不修改配置 |
| 缺少打包配置 | 先按红线 4 新建本地分支，再补齐最小配置（Gradle `org.springframework.boot` + `java`；Maven `spring-boot-maven-plugin`） |
| 多模块项目 | 识别可执行模块（含 `SpringBootApplication` / 已配置 bootJar 的模块），只把可执行 jar 作为交付产物；`plain.jar`、`-sources.jar`、`-javadoc.jar` 单独列出 |

## 阶段 2：询问打包选项（A/B 对应原始需求第 4 点 + C 前端选项）

一次性询问用户以下三项，**A 项按原话提问，不得改写为"是否需要源码包 / 是否需要 `*-sources.jar"`**：

- **A. 是否将源码（`src/main/java` 下的 `.java` 文件）打进可执行 jar 包？**
  - **是**：在可执行 jar 内附带源码（Gradle `bootJar { from(...) { into 'BOOT-INF/classes/src/main/java' } }`；Maven `maven-resources-plugin` 复制到 `${project.build.outputDirectory}/src/main/java`），详见 `references/build-config.md` §6。
  - **否**：可执行 jar 只含编译后的 class 与 resources，不含 `.java` 源文件。
- **B. `resources` 下默认全部资源文件都会打进 jar，需要排除哪些类型的文件？** 给出常见候选（`*.md`、`*.txt`、`*.properties` 本地配置、`application-local.yml`、`*.sql`、`*.pem`/`*.jks` 测试证书、`.gitkeep`、`*.bak` 等）并允许用户自定义扩展名或相对路径；用户答"不排除"则保持默认全打包。
- **C. 是否同时打包前端？**（默认否）
  - **否**：只打包后端，阶段 2 到此结束。
  - **是**：紧接着完成下面两步确认后，阶段 2 才算完成。

> **严禁在本阶段询问 `*-sources.jar` / 源码包是否需要**。该问题唯一合法的询问时机是：阶段 4 用户选 A「自己手动部署」之后（见阶段 6 A）。

**C 选「是」后的两步确认（按顺序）**：

1. **确认前端目录**：先看后端项目内（`ui/`、`frontend/`、`web/`、`apps/`）或同级目录是否有含 `package.json` 的前端工程；用户已给路径或能唯一定位则直接用，否则询问用户提供**前端项目绝对路径**。若目录下有多个前端子包（`build_frontend.py` 返回 `status=need_subdir` 并列出 `candidates`），把候选子目录列给用户选定一个。
2. **询问选择前端的打包配置**（配置一般在 `config.json` 里）：
   先只读探测：
   ```bash
   python scripts/build_frontend.py --dir <前端目录> --inspect-only --out <工作区>/dist --json-out <工作区>/frontend-inspect.json
   ```
   - 读取返回的 `options`（已按优先级排序：`config-json` → `env` → `script`），向用户列出选项及摘要（如接口地址 `baseURL`、`VITE_PUBLIC_PATH` 等）让用户选择打包配置。
   - **有 `config.json`**：优先展示其中的配置项（`kind=config-json`，标明来自哪个 `config.json`），让用户按名称选择。
   - **没有 `config.json`**（`config_json_files` 为空）：明确告知用户"该前端项目未找到 `config.json`，已找到以下 `.env` 环境配置 / `build` 构建脚本作为可选打包配置"，把 `env` 与 `script` 选项一并列出供用户选择。
   - 若 `node_version` / `pm_version` 缺失或不满足 `engines`，在确认配置时一并提示用户环境风险。

若用户所选的后端 A/B 当前构建配置未支持，按红线 4 建分支后最小化补齐对应配置，修改后重新探测确认。前端打包细则见 `references/frontend-packaging.md`。

## 阶段 3：执行打包并交付产物

```bash
python scripts/build_package.py --repo <项目绝对路径> \
    --tool gradle|maven --include-source-in-jar no|yes \
    --exclude "md,txt,sql" --out <工作区>/dist --json-out <工作区>/artifacts.json
```

- 默认 `--sources-jar=keep`：不主动触发 `sourcesJar`、不交付 `*-sources.jar`，但**保留**项目构建配置自然产出的 `*-sources.jar`，供阶段 4 手动部署时询问用户是否需要交付。
- `--include-source-in-jar=yes` 要求构建配置把 `.java` 复制进可执行 jar；`no` 则不要求（若项目已有该配置且不希望带源码，需在分支内移除）。它与 `*-sources.jar` 是否交付完全无关。
- 默认 Gradle：`gradlew clean bootJar`（Windows 自动选 `gradlew.bat`，无 wrapper 时用已安装的 `gradle`）；Maven：`mvn -B clean package -DskipTests`。
- 脚本先检查配置是否覆盖用户所选的「源码进可执行 jar / 资源排除」；若 `issues` 含 `need_config`，**不得直接构建**，先按红线 4 建分支补齐配置再重跑。
- 脚本把所有可执行 jar 复制到 `--out` 目录（不改动原构建目录），输出相对路径、绝对路径、大小、模块名；报告中的 `source_in_jar_check` 列出每个可执行 jar 内 `.java` 文件的抽检结果。
- 用 `present_files` 把全部主产物 jar 交给用户；微服务项目列出每个 jar 对应模块，单体项目列出唯一 jar。
- **若阶段 2 C 选择了打包前端**，紧接着执行前端打包（产物与后端 jar 输出到同一个 `--out` 目录）：
  ```bash
  python scripts/build_frontend.py --dir <前端目录> \
      --config <用户选中的配置id> --config-kind config-json|env|script \
      --out <工作区>/dist --json-out <工作区>/frontend-artifacts.json
  ```
  - 脚本自动处理：依赖缺失时先 `install`（可用 `--install skip` 跳过）、按所选配置生成构建命令（`config-json` 选项带 `script`/`mode` 时按对应字段执行，否则匹配 `build:<id>` 或 `build` 并传 `--mode` / 配置环境变量）、解析 monorepo `--filter` 子包与 `VITE_OUT_DIR` 找到含 `index.html` 的真实输出目录、复制到 `<工作区>/dist/<name>-dist/` 并压缩为 `<name>-dist.zip`（zip 根目录直接含 `index.html`，解压即可部署）。
  - **交付**：用 `present_files` 把后端 jar 包与前端的 `<name>-dist.zip`（及说明 `dist` 目录路径）**一起交付给用户**，并列出前端所选打包配置。若构建失败（依赖/内存/Node 版本/类型错误），如实说明 `status` 与 `log_tail` 关键报错，修好重跑或经用户确认只交付后端。
- 打包失败时定位根因一次性修复并重跑，不反复小修小补。

## 阶段 4：询问交付方式（必问，四选一）

> A. 自己手动部署
> B. 直接发送到 Docker
> C. 发送到自定义包仓库
> D. 其他（用户自己说明）

**选 A 时必须紧接着单独询问（这是全流程唯一一次问源码包）**：**是否需要一并交付 `*-sources.jar` 源码包？**（默认推荐"否"，避免交付内容过多；详见阶段 6 A）。**无论选哪项，都进入阶段 5 生成部署文档。** 选择 B/C/D 时按阶段 6 执行对应交付。

## 阶段 5：生成完整部署方案文档（必做）

```bash
python scripts/generate_deploy_doc.py --repo <项目绝对路径> \
    --inspect <工作区>/inspect.json --artifacts <工作区>/artifacts.json \
    --frontend-artifacts <工作区>/frontend-artifacts.json \
    --mode manual|docker|registry|custom --out <工作区>/DEPLOYMENT.md
```

（未打包前端时省略 `--frontend-artifacts` 参数；打包了前端则**必须传**，脚本会自动插入「前端部署方案与注意事项」章节并顺延后续编号。）

文档要求（模板与完整内容见 `references/deploy-guide.md`）：

1. **先读项目内已有说明文档**（README / `docs/` / `deploy*.md` / `docker-compose*` / `run*.sh|bat` / `_ini` 配置），提炼项目特有的环境、端口、中间件、启动方式与注意事项，融入文档；不得照抄无关内容。
2. **对照官方参考文档**：`https://mangocrisp.github.io/code/taybct/3.5.x/get-started/deploy.html`（并可参考同站 `get-started/environments.html`、`reference/dockerJarCR.html`）。
3. 必含章节：架构与模块清单、运行环境（JDK/Spring Boot 版本映射、Maven/Gradle）、中间件清单（数据库、Redis、Nacos(cloud 必须)、RabbitMQ/MinIO/RustFS 等按项目实际裁剪）、目录与配置规划（`config/` 外置配置、`logs/`）、启动脚本（Linux `run.sh` + Windows `run.bat` + 多服务批量启动）、VM/Jar 参数与配置优先级、日志查看与清理、Docker 部署方案、常见问题与注意事项、回滚方式。
4. **若打包了前端**：文档第 10 节自动生成前端部署方案（产物清单与所选配置、Nginx 独立托管 `nginx.conf` 示例含 `try_files` 与 `/api/` 反代、`/pureadmin/` 后端托管方式）与前端注意事项（接口地址、CORS、history 刷新 404、publicPath 子路径、缓存清理、`config.json` 运行时配置外置、HTTPS 混合内容、回滚）。同时结合项目实际说明前端 API 前缀与后端网关端口是否匹配。
5. 所有密码/令牌一律用 `<填写实际密码>` 占位符，不写真实凭据。
6. 用 `present_files` 将 `DEPLOYMENT.md` 交给用户。

## 阶段 6：按用户选择执行交付

### B. 直接发送到 Docker

细则见 `references/docker-and-registry.md` §Docker。

1. 询问并收集：**Docker 地址**（远程 Docker daemon `tcp://host:2375` / `ssh://user@host` 或容器镜像仓库地址）、**用户名**、**密码**、镜像命名空间/标签、目标运行端口与运行环境参数（如 `spring.profiles.active`、Nacos 地址）。明确区分「推送镜像到仓库」与「直接在目标 Docker 主机运行容器」；两者都支持时先向用户确认。
2. 凭据通过 `docker login --username <user> --password-stdin` 或 `DOCKER_HOST` + SSH 密钥/环境变量传递；绝不写入 Dockerfile、脚本或文档。
3. 按红线 4 在项目新分支上生成/复用 `Dockerfile`（`ARG JAR_FILE`、`ENV TZ=Asia/Shanghai`、`JVM_OPTS`/`JAR_OPTS`、`run.sh`、`ENTRYPOINT`）与 `run.sh`；单模块一个镜像，多模块逐 jar 构建镜像。
4. `docker build -f ./Dockerfile -t <镜像名>:<标签> --build-arg JAR_FILE=<相对路径> .`；本地先 `docker run` 冒烟（端口/健康检查）后 `docker push` 或 `docker run -d` 到目标主机；验证 `docker ps` / `/actuator/health`。

### C. 发送到自定义包仓库

细则见 `references/docker-and-registry.md` §自定义包仓库。

1. 询问并收集：**仓库地址**、**用户名**、**密码/token**、**仓库类型**（Maven/Nexus、Gradle 仓库、HTTP/Nginx 文件仓、其他）、group/version 与是否允许快照版本。
2. 凭据只通过环境变量或临时 `settings.xml`（放工作区外临时目录，用完即删）传递，不写入项目文件与文档。
3. Maven：`mvn -B deploy -DskipTests -DaltDeploymentRepository=...`；Gradle：`gradlew publish` 或 `curl --user` 上传 jar；逐个产物校验 HTTP 200 / 仓库页面可见。

### D. 其他（用户自定义）

按用户描述执行；涉及凭据、项目文件修改、远程推送时仍遵守红线 4–6；不在能力范围内或存在风险时先说明并征询。

### A. 自己手动部署

1. **追加询问 `*-sources.jar`**：是否需要一并交付 `*-sources.jar` 源码包？（建议推荐"否"）
   - **是**：用 `--collect-only --sources-jar yes` 把构建目录已生成的 `*-sources.jar` 复制到交付目录，用 `present_files` 一并交付；若构建目录没有现成的 `*-sources.jar`（项目未配置 `withSourcesJar()` / `maven-source-plugin`），按红线 4 建分支补齐配置并重新打包生成后再交付。
   - **否**：用 `--collect-only --sources-jar no` 不交付，并删除构建目录（`target/`、`build/libs/`）与本次交付目录（`--out`）中已生成的全部 `*-sources.jar`（报告 `removed_sources_jars` 列出删除路径）；可执行 jar 内按阶段 2 A 的决定保留或不保留 `.java` 源码，不受本项影响。
2. 不执行任何远程操作，只交付可执行 jar（及用户确认需要的 `*-sources.jar`）、已打包的前端 `<name>-dist.zip`（若用户选择打包前端）与阶段 5 的部署文档；文档中明确手动上传、配置外置、启动/停止/日志清理及前端部署命令。

## 汇报格式

交付时给出：项目路径与构建工具、分支与配置改动、打包选项（源码进可执行 jar / 资源排除 / 是否打包前端及所选 `config.json` 或 env 配置 / 手动部署时是否交付 `*-sources.jar`）、产物清单与绝对路径（后端 jar + 前端 zip/目录）、部署文档路径、交付方式执行结果（镜像/仓库地址与验证状态）、未处理项与原因。

## 资源索引

- `references/build-config.md` — Maven/Gradle 打包配置识别与补齐模板、源码包与 resources 排除写法、多模块判定。
- `references/frontend-packaging.md` — 前端打包细则：`config.json` 选项解析、`.env`/`build` 脚本兜底、monorepo 子包与 `VITE_OUT_DIR` 输出目录、构建命令映射。
- `references/deploy-guide.md` — 完整部署方案模板：环境/中间件/启动脚本/参数/注意事项（依据官方部署与环境文档）及前端部署要点。
- `references/docker-and-registry.md` — Dockerfile/run.sh、Docker 与自定义包仓库的凭据处理、构建/推送/运行命令与验证。
- `scripts/inspect_project.py` — 只读探测项目结构、构建配置、资源、文档与 Git 基线。
- `scripts/build_package.py` — 执行 Gradle/Maven 打包、复制产物并生成清单。
- `scripts/build_frontend.py` — 前端只读探测（`--inspect-only`）、按所选配置构建并收集 `dist` 目录 + zip 包。
- `scripts/generate_deploy_doc.py` — 生成完整部署方案 Markdown 文档（可选 `--frontend-artifacts` 加入前端部署方案与注意事项）。
