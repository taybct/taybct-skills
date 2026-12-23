# 排错指南

## 环境类

**`未找到 Maven（mvn）命令`**
- 确认 `mvn -v` 在终端可用；Windows 下 PATH 需指向 Maven `bin` 目录（`mvn.cmd`）。

**`安装内置 archetype 失败（mvn install）`**
- 常见原因：无法访问 Maven 中央仓库或镜像配置错误。检查 `~/.m2/settings.xml` 的 mirror / proxy。
- `archetype-packaging` 扩展版本 `3.4.1` 需能解析；旧环境可在 `assets/spring-boot-starter-archetype/pom.xml` 中调整为本地已有的版本。

**生成成功但 `mvn package` 失败**
- 依赖下载超时：重跑 `mvn -B package` 即可断点续传。
- `release version 21 not supported`：本机 JDK 低于 `--java-version`。降低 `--java-version`（Spring Boot 4.x 最低 17）或切换 JDK。
- Spring Boot 4.x 必须搭配 Java 17+；Boot 3.5.x 可用 Java 17/21。

## 参数类

**`目标目录已存在且非空`**
- 换 `--artifact-id` 或 `--output-dir`；或在用户确认后清理该目录。

**`package 不合法 ... Java 关键字`**
- 例如 artifactId `class`、`new` 会导致包名非法，换项目名或显式指定 `--package`。

**`--boot-version 应形如 ...`**
- 需三段式版本号：`4.2.0`、`3.5.6`、`4.2.0-M1`。使用前可查中央仓库元数据：
  `https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-starter-parent/maven-metadata.xml`

## archetype 机制类

**`Property xxx is not defined in archetype descriptor` / 交互式卡住**
- 非交互模式必须提供 archetype `requiredProperties` 声明的全部属性；内置 archetype 的必填属性为 `javaVersion`、`springBootVersion`（脚本已固定传入）。
- 缺失 `-DinteractiveMode=false` 时会进入交互式提示并挂起。

**外部公开 archetype 生成后是旧版 Spring Boot**
- 公开 archetype 多数停留在 Boot 3.2 甚至 1.x（如 `am.ik.archetype:spring-boot-blank-archetype`、`org.springframework.boot:spring-boot-sample-simple-archetype:1.0.2.RELEASE`）。
- 处理方式：优先改用内置 archetype；必须用外部 archetype 时，生成后手动把 `pom.xml` 的 parent 版本、`java.version` 调整到目标版本，再跑 `mvn -B package` 验证，并在汇报里注明。

**自定义参数未生效**
- 确认属性名同时出现在三处：`archetype-metadata.xml` 的 `requiredProperties`、模板文件中的 `${name}`、`mvn` 命令的 `-Dname=value`。

**生成文件内容里残留 `${...}` 或丢失 Markdown 标题**
- 模板中 `${project.*}` 等非 archetype 属性需转义为 `\${...}`；行首 `##` 会被 Velocity 当作注释吞掉，改用 `**粗体**`。

**`Don't override file pom.xml` 警告**
- 在 `archetype-metadata.xml` 中为根目录声明 fileSet 时误把 `pom.xml` 包含进去；根 `pom.xml` 已自动处理，不要显式声明。
