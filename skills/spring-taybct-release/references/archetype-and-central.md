# Archetype 生成与 Maven 中央仓库发布

> 仅本地测试模式：archetype 安装到本地仓库可用 `mvn -o -B clean install -DskipTests -Dgpg.skip=true`，不需要 GPG 签名与 Central 上传/校验；只有正式发线上模式才执行签名与本文件的 Central 上传步骤。


## 1. 生成前的准备

- 目标版本已写入 `archetype.properties`（`archetype.groupId=io.github.taybct`、`archetype.artifactId=spring-taybct-<cloud|single>-archetype`、`archetype.version=<version>`）。
- `excludePatterns` 至少包含：`logs/**`、`target/**`、`**/target/**`、`build/**`、`**/build/**`、`.gradle/**`、`**/.gradle/**`、`**/.idea/**`、`**/*.iml`、`out/**`、`temp/**`、`files/**`、`assets/**`。保留 `_ini/**`。`assets/` 是源仓库 README.md 的截图，已迁到文档站（`https://mangocrisp.github.io/assets/images/taybct/readme/`），不再随 archetype 分发。
- **cloud 额外检查**（发布 archetype 前必做，见 `local-testing.md` §2）：
  - `_ini/nacos/nacos-config.zip` 已用当前 Nacos 重新导出，`dev/taybct.yml` 中 `version` = 目标版本；
  - `_ini/pgsql/taybct.sql`、`_ini/sqlite/taybct.db` 为干净数据（四张日志表为空/已按用户要求处理）；
  - `archetype` 会把 `_ini/**` 打进模板，工作区里的版本就是用户拿到的版本。
- 如果需要 archetype 模板中修改配置（如端口、默认账号），在生成前改工作区对应文件。

## 2. 生成与后处理

```bash
cd <repo>
mvn -o -B clean archetype:create-from-project -Darchetype.properties=./archetype.properties
# 产物：target/generated-sources/archetype
python <skill>/scripts/archetype_postprocess.py cloud   --repo <cloud 仓库路径>
python <skill>/scripts/archetype_postprocess.py single  --repo <single 仓库路径>
```

`archetype_postprocess.py` 做的事（均可重复执行，根目录清理最先执行）：

1. **fix_poms**：Maven 工具依赖坐标固定为 `io.github.taybct:spring-taybct-tool-*`；BOM 版本占位符改用 `${spring-taybct-tools.version}`（不能用 `${version}`，BOM 版本与 archetype 自身版本解耦时按实际配置写死或使用属性）。
2. **fix_tool_package**：模板中工具包引用恢复为 `io.github.taybct.tool.*`（archetype 会把包名替换为 `${package}`）。
3. **fix_yml**：`yml` 中误替换恢复 + 需要保留的字面 `${...}` 用 `#set( $symbol_dollar = '$' )` + `${symbol_dollar}{...}` 转义。
4. **fix_gradle_properties / fix_gradle**：恢复 `gradle.properties` 的 `groupId`/`organization.name`、`spring-taybct-tools.version`、`spring-boot.version`；模块间 `project(':xxx')`、`settings.gradle` 的 `rootProject.name` 参数化为 `${rootArtifactId}`。
5. **rewrite_metadata**：`archetype-metadata.xml` 校验/拆分 fileSet，`gradle`/`yml`/`properties`/`settings.gradle` 等设为 `filtered="true"`；混合 fileSet 按扩展名拆分；并把 `AGENTS.md` / `llms.txt` 以及 `spec/` 目录的 fileSet 移到不参与 Velocity 过滤的 fileSet（否则 `io.github.taybct` 会被错替换成 `${package}`、Markdown 标题会被改写成 `#set` 指令、spec 中的坐标与版本会被破坏）。
6. **fix_archetype_pom**：给生成的 archetype `pom.xml` 加：
   - `central-publishing-maven-plugin:0.8.0`（`publishingServerId=taybct`，保持 `autoPublish=false`）；
   - `maven-gpg-plugin:3.2.8`（`useAgent=true`，绑定 `verify` 阶段，本地 `install` 也签名）。
7. **verify**：确认无残留非法 `${...}` 占位符、关键文件存在；并跑 `verify_version_contract()` 规约门禁（模板根 pom 版本属性 ≤ 12、依赖正文不得显式写 `<version>${xxx.version}</version>`、BOM import 存在）；同时校验模板根目录存在非空且保持原文的 `AGENTS.md` / `llms.txt`（AI 原生开发规约，随 archetype 进入生成项目根目录；`restore_ai_specs()` 会先从仓库根原文覆盖模板，若仍出现 `${` / `#set(` 即失败）；`verify_spec_contract()` 校验 `spec/` 三件套（`framework-spec.json` / `compatibility-matrix.yaml` / `changelog.json`）齐全、与仓库源文件逐字节一致、无 `${` / `#set(` 残留，且 `framework-spec.json` 的 `scaffold` / `version` / `distribution.bom` / `distribution.archetype` / `baseline.jdk` / `baseline.springBoot`、`compatibility-matrix.yaml` 的 `framework.scaffold` / `framework.version` / `baseline.spring-boot` / `local-dev`+`production`、`changelog.json` 的 `current` 与首条版本均与根 pom 一致、每条含 `breaking`/`security`/`changes`/`migrations`/`handover`/`manualConfirm`；失败即退出非 0。这条门禁是源头收敛的兜底：archetype 由工作区动态生成，源头改漏时这里必须拦下，不能带着冗余版本属性或不一致的 spec 发版。
8. **clean_non_shipping**（最先执行，`verify` 兜底）：删除 `archetype-resources` 根目录的 `.gradle/`、`build/`、`target/`、`assets/`；仅限根目录，不碰模块内合法静态资源（如 gateway 的 `static/pureadmin/assets` 下的 worker js）。`verify()` 若发现根目录仍有这些残留即失败。

要点：

- `archetype-resources` 的 Java 只替换 `io.github.taybct.<project>` 包名为 `${package}`；内部模块/工具包的固定坐标不能被替换。
- 任何“看起来应该替换成 `${package}`”的字符串都要人工判断：仅主包路径替换，其他保留并转义。
- `spec/` 三件套（`framework-spec.json`、`compatibility-matrix.yaml`、`changelog.json`）由 cloud / single 源仓库根目录的 `spec/` 维护，必须与版本号同步：发版前更新 `framework.version` / `current` / 首条 changelog / BOM 与 archetype 坐标，否则 `verify_spec_contract()` 会拦下。`changelog.json` 两份仓库保持一致（发布历史与脚手架无关），`framework-spec.json` 的 `scaffold` 与 `compatibility-matrix.yaml` 的 `distribution.archetype` 区分 cloud / single。
- 后处理后抽查：`gradle.properties`、`settings.gradle`、`archetype-metadata.xml`、一个 `pom.xml`、一个 `application.yml`、一个 `*.java`、`spec/` 三件套。

## 3. 本地签名安装与示例项目验证

```bash
cd <repo>/target/generated-sources/archetype
mvn -o -B -Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE" clean install
# 产物：D:/data/maven/repo/io/github/taybct/<archetype>/<version>/（jar、pom、.asc）
gpg --verify .../<archetype>-<version>.jar.asc .../<archetype>-<version>.jar   # Good signature, issuer 为主密钥
```

用本地 archetype 生成示例项目到临时目录：

```bash
cd <临时目录，如 D:/dev/projects/demo>
mvn -o -B archetype:generate -DarchetypeCatalog=local \
  -DarchetypeGroupId=io.github.taybct \
  -DarchetypeArtifactId=<archetype> -DarchetypeVersion=<version> \
  -DgroupId=io.github.demo -DartifactId=demo -Dversion=1.0.0 -Dpackage=io.github.demo \
  -DinteractiveMode=false
```

检查与验证：

1. 生成目录无残留 `${...}`；`gradle.properties`、`settings.gradle`、`pom.xml`、`bootstrap.yml`/`application.yml` 正确；`spec/` 三件套存在且内容与源仓库一致（`framework-spec.json` 中 `framework.scaffold` 与 `distribution.archetype` 对应生成项目类型）。
2. 示例项目 `./gradlew --offline :<module>:bootJar`（cloud 10 个模块；single `run` 模块）全部成功。
3. 按 `local-testing.md` 启动后端 + 前端，交用户验证；用户确认后关闭服务。
4. 模板里的 `ENC(...)` 属正常功能（SM4 加密连接）；示例项目本地跑通常需要命令行覆盖或配置解密器。

## 4. Maven 中央仓库

### 4.1 签名与 GPG

- 主密钥：指纹 `EA970C664BB5ADC0E4459A1056D254307414F9E8`，短 ID `7414F9E8`；环境变量 `GPG_KEY_ID=7414F9E8`、`GPG_SECRET_KEY_RING_FILE=D:/dev/environment/gpg/7414F9E8.asc`。
- Maven `settings.xml` 的 `<gpg.keyname>` 写 `7414F9E8!`（末尾 `!` 强制用主密钥签名；用子密钥签名会被 Central 拒绝：`Could not find a public key by the key fingerprint`）。
- 公钥必须上传到 Central 认可的密钥服务器：`keyserver.ubuntu.com`（`curl -X POST --data-urlencode "keytext@<pub.asc>" https://keyserver.ubuntu.com/pks/add`）与 `keys.openpgp.org`（JSON `{"keytext": "<pub.asc>"}` 到 `/vks/v1/upload`）；新密钥发布前先上传，并有查询可查。
- 非交互 Maven：`mvn -B` 不弹 pinentry，用 `-Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE"` 传入；Git Bash 需要 `~/.gnupg/gpg-agent.conf` 写 `pinentry-program C:/Program Files/Git/usr/bin/pinentry-w32.exe`（否则 `No pinentry`）。
- 发布前抽查 `.asc` 的 issuer：`gpg --list-packets xx.jar.asc | grep -i issuer`，应为 `...7414F9E8`（主密钥）。

### 4.2 上传（AI 只做这一步，不 publish）

**tools（Gradle + nmcp）**

```bash
cd <tools>
# 1) 签名并生成 staging（每模块 build/staging-deploy 与 build/nmcp/m2）
JAVA_HOME=D:/dev/environment/JDK/jdk-21 \
GPG_KEY_ID=7414F9E8 GPG_SECRET_KEY_RING_FILE=D:/dev/environment/gpg/7414F9E8.asc \
./gradlew publish --offline
# 2) 聚合上传到 Central Portal（USER_MANAGED）
./gradlew publishAggregationToCentralPortal --console=plain \
  -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=<port> \
  -Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=<port> \
  -Dhttp.nonProxyHosts="localhost|127.0.0.1"
```

- 成功标志：日志含 `Uploading deployment to 'https://central.sonatype.com/api/v1/publisher/upload?publishingType=USER_MANAGED'`、`deployment bundle '<uuid>' uploaded`，随后 `deployment has passed validation, publish it manually from the Central Portal UI.`。
- `<port>` 从 `$HTTPS_PROXY` 解析（如 `http://127.0.0.1:49868` → `49868`），变量为空会导致超时。

**archetype（Maven + central-publishing-maven-plugin）**

```bash
cd <repo>/target/generated-sources/archetype
mvn -B -Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE" \
  -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=<port> \
  -Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=<port> \
  -Dhttp.nonProxyHosts="localhost|127.0.0.1" clean deploy
```

- 成功标志：`Uploaded bundle successfully, deployment name: ..., deploymentId: <uuid>`、`Deployment ... has been validated`、BUILD SUCCESS。
- 失败也要记下失败的 deploymentId 与原因（如未上传公钥、子密钥签名）。

### 4.3 等待用户 publish

- 把 `deploymentId` 与校验结果交用户；用户可在 `https://central.sonatype.com/publishing/deployments` 手动 Publish，或明确指示后调用：
  ```bash
  curl -u "<taybct 用户名>:<taybct 密码>" -X POST \
    "https://central.sonatype.com/api/v1/publisher/deployment/<deploymentId>"
  # 成功返回 204；状态 VALIDATED -> PUBLISHING -> PUBLISHED
  ```
- **AI 不得自行调用**；凭据来自 `~/.m2/settings.xml` 的 `taybct` server。

### 4.4 上线核验（轮询 repo1）

```bash
for f in <artifact>-<version>.jar <artifact>-<version>-sources.jar <artifact>-<version>-javadoc.jar <artifact>-<version>.pom \
         <artifact>-<version>.jar.asc <artifact>-<version>.pom.asc; do
  curl -s -o /dev/null -w "%{http_code} $f\n" "https://repo1.maven.org/maven2/io/github/taybct/<artifact>/<version>/$f"
done
curl -s "https://repo1.maven.org/maven2/io/github/taybct/<artifact>/maven-metadata.xml"
```

- tools 10 个坐标逐一检查（jar/sources/javadoc/pom/module/asc/校验和）。
- 抽查下载 `.jar`、`.pom` 做 `gpg --verify`，确认签名者为主密钥。
- `maven-metadata.xml` 的 `<latest>` 与 `<release>` 均为新版本。
- Central 状态接口可能 500，直接以 repo1 可访问为准；上线有延迟，轮询等待。
