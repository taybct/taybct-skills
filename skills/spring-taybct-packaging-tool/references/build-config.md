# 打包配置识别与补齐

## 1. 构建工具判定

| 检测文件 | 结论 |
|---|---|
| `pom.xml` + (`build.gradle` / `build.gradle.kts` / `settings.gradle` / `settings.gradle.kts`) | **双构建，默认 Gradle**；仅用户明确要求时用 Maven |
| 仅 `build.gradle` / `build.gradle.kts` | Gradle |
| 仅 `pom.xml` | Maven |
| 都没有 | 先告知用户，确认是否补齐基础 Spring Boot 构建配置（按红线先建分支） |

Wrapper 优先：`gradlew` / `gradlew.bat`（Windows 用 `.bat`）、`mvnw` / `mvnw.cmd`；无 wrapper 时用系统 `gradle` / `mvn`。

## 2. 已有配置判定（能复用就不改）

- **Gradle**：`plugins { id 'org.springframework.boot' ... }` 或 `apply plugin: 'org.springframework.boot'`；`bootJar` 任务可用；多模块中只有可执行模块应用该插件。
  - 注意 `bootJar { enabled = true }` 与 `jar { enabled = false }` 的组合；若同时产生 `xxx-plain.jar`，它不是可执行 jar，交付时排除。
- **Maven**：`pom.xml` 含 `org.springframework.boot:spring-boot-maven-plugin` 且配置 `<executions><execution><goals><goal>repackage</goal>`（Spring Boot 父 POM 可隐式绑定 repackage，同样视为已有）。
- **源码包（`*-sources.jar`）**：Gradle `java { withSourcesJar() }` 或 `tasks.register('sourcesJar', Jar)`；Maven `maven-source-plugin` 绑定 `jar-no-fork`。打包阶段不询问、不主动生成也不删除已生成的 `*-sources.jar`；**仅在用户选择「自己手动部署」并明确要求交付 `*-sources.jar` 时才配置与交付**，选"否"时删除本次打包已生成的 `*-sources.jar`。
- **源码打进可执行 jar**：与 `*-sources.jar` 是两件独立的事，配置方式见 §6；阶段 2 A 用户要求"需要源码"时必须按 §6 配置，即使后续手动部署时选择不需要 `*-sources.jar`。
- **资源排除**：Gradle `processResources { exclude '**/*.md', '**/*.sql' }`；Maven `<build><resources><resource><directory>src/main/resources</directory><excludes>...</excludes></resource></resources></build>`。
  - 自定义 `<resources>` 时**必须显式保留** `src/main/resources` 目录，否则 Spring Boot 默认资源配置会失效。

## 3. 修改前分支规约（强制）

任何构建配置改动前执行（只做只读探测时不建分支）：

```bash
# 基线：tools=dev / cloud=cloud / single=single / 其余 main 或 master
git -C <repo> fetch --all --prune
git -C <repo> checkout <基线分支>
git -C <repo> checkout -b build/packaging-tool-<时间戳或短名>
```

改动完成、打包与冒烟验证通过后，合并远端基线最新代码并确认无冲突，再合并回基线；推送前再次向用户确认远端与目标分支。

## 4. Gradle 补齐模板

### 4.1 Groovy DSL（`build.gradle`）

```groovy
plugins {
    id 'java'
    id 'org.springframework.boot' version '<与项目一致的 Spring Boot 版本>'
    id 'io.spring.dependency-management' version '1.1.7'
}

java {
    toolchain {
        languageVersion = JavaLanguageVersion.of(21) // 3.5.x -> 21；3.2.x -> 17；2.7.x -> 8
    }
    withSourcesJar() // 仅当用户要求 *-sources.jar 源码包时添加
}

processResources {
    // 仅当用户指定了排除类型时添加；resources 下其余文件默认全部打包
    exclude '**/*.md'
    exclude '**/*.sql'
}

bootJar {
    enabled = true
    archiveClassifier = ''
}
```

### 4.2 Kotlin DSL（`build.gradle.kts`）

```kotlin
plugins {
    java
    id("org.springframework.boot") version "<与项目一致的版本>"
    id("io.spring.dependency-management") version "1.1.7"
}

java {
    toolchain {
        languageVersion.set(JavaLanguageVersion.of(21))
    }
    withSourcesJar() // 按需
}

tasks.processResources {
    exclude("**/*.md") // 按需
}

tasks.bootJar {
    enabled = true
    archiveClassifier.set("")
}
```

### 4.3 多模块（Gradle）

- 根 `settings.gradle(.kts)` 的 `include` 列出模块；只有含 `@SpringBootApplication` 主类的模块应用 `org.springframework.boot` 插件。
- 被依赖的公共库模块只应用 `java-library`，不生成可执行 bootJar。
- 打包命令仍可用 `gradlew clean bootJar`（Gradle 会在应用插件的子模块执行）；若部分子模块设置了 `bootJar.enabled = false`，仅真正可执行的模块产出 jar。

## 5. Maven 补齐模板

### 5.1 单模块 / 父 POM（`pom.xml`）

```xml
<build>
    <resources>
        <resource>
            <directory>src/main/resources</directory>
            <excludes>
                <!-- 仅当用户指定排除类型时添加 -->
                <exclude>**/*.md</exclude>
                <exclude>**/*.sql</exclude>
            </excludes>
        </resource>
    </resources>
    <plugins>
        <plugin>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-maven-plugin</artifactId>
            <executions>
                <execution>
                    <goals><goal>repackage</goal></goals>
                </execution>
            </executions>
        </plugin>
        <!-- 仅当用户要求 *-sources.jar 源码包时添加 -->
        <plugin>
            <groupId>org.apache.maven.plugins</groupId>
            <artifactId>maven-source-plugin</artifactId>
            <version>3.3.1</version>
            <executions>
                <execution>
                    <id>attach-sources</id>
                    <goals><goal>jar-no-fork</goal></goals>
                </execution>
            </executions>
        </plugin>
    </plugins>
</build>
```

- 若项目使用 `spring-boot-starter-parent` 作为 `<parent>`，插件版本由父 POM 管理，不必手写 `<version>`。
- 多模块 Maven：可执行模块配置 `spring-boot-maven-plugin`；公共库模块不配置 repackage（或设 `<skip>true</skip>`）。
- 打包命令：`mvn -B clean package -DskipTests`；源码包随 `maven-source-plugin` 一起产出 `*-sources.jar`。

## 6. 把源码打进可执行 jar（与 `*-sources.jar` 独立）

用户选择"需要源码"（阶段 2 A）时，须把 `src/main/java` 下的 `.java` 源文件复制进可执行 jar，放置到 `BOOT-INF/classes/src/main/java/`（避免干扰 classpath 根目录，同时便于解压查看）。**`withSourcesJar()` / `maven-source-plugin` 只生成 `*-sources.jar`，不会把源码放进可执行 jar，不能替代本节配置。**

### 6.1 Gradle（Groovy DSL）

```groovy
bootJar {
    from(sourceSets.main.java.srcDirs) {
        into 'BOOT-INF/classes/src/main/java'
        include '**/*.java'
    }
}
```

Kotlin DSL：

```kotlin
tasks.bootJar {
    from(sourceSets.main.get().java.srcDirs) {
        into("BOOT-INF/classes/src/main/java")
        include("**/*.java")
    }
}
```

多模块时在每个应用 `org.springframework.boot` 的可执行模块中配置（或在根 `build.gradle` 的 `subprojects` 中对应用该插件的子项目统一配置）。

### 6.2 Maven

```xml
<plugin>
    <groupId>org.apache.maven.plugins</groupId>
    <artifactId>maven-resources-plugin</artifactId>
    <version>3.3.1</version>
    <executions>
        <execution>
            <id>copy-java-sources</id>
            <phase>process-resources</phase>
            <goals><goal>copy-resources</goal></goals>
            <configuration>
                <outputDirectory>${project.build.outputDirectory}/src/main/java</outputDirectory>
                <resources>
                    <resource>
                        <directory>src/main/java</directory>
                        <includes><include>**/*.java</include></includes>
                    </resource>
                </resources>
            </configuration>
        </execution>
    </executions>
</plugin>
```

`spring-boot-maven-plugin` 的 `repackage` 会把 `target/classes` 打进 `BOOT-INF/classes/`，因此源码随之上车；多模块同理，只在可执行模块配置。

### 6.3 验证

打包后用 `zipfile` 抽检可执行 jar：应能找到 `BOOT-INF/classes/src/main/java/**/*.java`；若用户选"不需要源码"（阶段 2 A = 否），则不应包含 `.java` 文件。

## 7. 常见坑

1. **JDK 版本**：Spring Boot 3.5.x 推荐 JDK 21，3.2.x 推荐 JDK 17，2.7.x 支持 JDK 8；构建失败先核对 `java -version` 与 `JAVA_HOME`。
2. **resources 排除误伤**：`*.jks` / `*.key` / `*.pem` 等证书密钥可能被应用运行时读取（如 taybct 的 `rsa.jks` / `jwt.jks`），排除前必须向用户确认，不可默认排除。
3. **外置配置与内置配置**：按官方部署文档，`config/` 目录优先级高于 jar 内同名配置；排除资源文件时注意不要误删启动必需的 `application.yml` 默认值。
4. **Gradle `plain.jar`**：`bootJar` 与 `jar` 同时启用时会产生 `xxx-plain.jar`，交付清单只把可执行 jar 作为主产物。
5. **保留原有缩进与换行**：Windows 项目常见 CRLF，改动时保持原文件编码与换行符。
6. **混淆两个源码选项与询问时机**：阶段 2 A（源码进可执行 jar）与阶段 4 手动部署时询问的 `*-sources.jar` 可任意组合，且不能提前在阶段 2 询问 `*-sources.jar`；只配 `withSourcesJar()` 不满足 A，只配 §6 不能产出 `*-sources.jar`。
