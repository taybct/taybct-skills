---
name: spring-boot-maven-archetype
description: This skill should be used when the user wants to create a Spring Boot project via Maven Archetype（通过 Maven archetype / mvn archetype:generate 创建 Spring Boot 项目、生成 Spring Boot 工程骨架、脚手架、指定 groupId/artifactId/包名/Java 版本/Spring Boot 版本新建 boot 工程），或需要列出/使用外部 Maven archetype 模板生成项目时。内置 archetype 默认产出 Spring Boot 4.2.0 + Java 21 的可运行 Web 工程（web、validation、actuator、test、示例 Controller），支持生成后自动 mvn package 验证。
agent_created: true
---

# Spring Boot Maven Archetype

## 概述

通过 `mvn archetype:generate` 创建可运行的 Spring Boot 项目。技能内置一个自维护的 Maven archetype（`com.workbuddy.archetype:spring-boot-starter-archetype:1.0.0`），按需安装到本地 Maven 仓库后非交互生成工程，避免依赖年久失修的公开 archetype。

- 默认产出：Spring Boot 4.2.0 + Java 21，依赖 `spring-boot-starter-web`、`validation`、`actuator`、`test`，含 `Application`、`HelloController`（`GET /api/hello`）、`application.yml`、`ApplicationTests`、`README.md`、`.gitignore`。
- 生成引擎是标准 Maven Archetype，可用 `--archetype groupId:artifactId:version` 切换为任意外部/公开 archetype。
- 仅依赖 Python 3 标准库与本机 Maven。

## 前置条件

- 本机可执行 `mvn`（Maven 3.8+），且 `java` 可用（Spring Boot 4.x 要求 JDK 17+）。
- 首次使用需联网下载 Maven 插件与 Spring Boot 依赖；离线场景确认本地仓库已缓存后使用 `--offline`。

## 工作流程

1. **收集参数**：从用户消息中提取 artifactId（项目名）、groupId、包名、Java 版本、Spring Boot 版本。
   - 用户已给出项目名时直接执行，不要逐项追问。
   - 仅在完全无法确定项目名/artifactId 时问一个简短问题。
   - 未指定的参数一律采用默认值（groupId=`com.example`，version=`0.0.1-SNAPSHOT`，package=`groupId + artifactId 去符号`，Java=21，Boot=4.2.0）。
2. **执行脚本**：运行 `scripts/create_spring_boot_project.py`，输出目录用用户指定路径，否则用当前工作目录。

   ```bash
   python <skill-dir>/scripts/create_spring_boot_project.py \
     --artifact-id order-service \
     --group-id com.acme \
     --package com.acme.order \
     --verify
   ```

   `<skill-dir>` 为本技能目录（`~/.workbuddy/skills/spring-boot-maven-archetype`）。
3. **读取结果**：脚本成功时向 stdout 输出 JSON（`projectDir`、`archetype`、`files`、`verify`），失败时向 stderr 输出 `ERROR:` 与 Maven 日志尾部，退出码非 0。
4. **汇报交付**：用简短列表告知项目路径、关键文件、启动与测试命令（`mvn spring-boot:run`、`curl http://localhost:8080/api/hello`、`mvn test`）以及验证是否通过。用户要求改代码时再继续在生成工程上开发。

## 参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--artifact-id` | 必填 | 项目名 / artifactId，字母开头，可含数字、点、下划线、连字符 |
| `--group-id` | `com.example` | Maven groupId |
| `--version` | `0.0.1-SNAPSHOT` | 项目版本 |
| `--package` | 由 groupId + artifactId 推导 | 根包名，每段须为合法 Java 标识符且非关键字 |
| `--java-version` | `21` | Java 版本，最小 17 |
| `--boot-version` | `4.2.0` | Spring Boot 版本，写入 `spring-boot-starter-parent` |
| `--output-dir` | `.` | 项目父目录，工程生成在 `<output-dir>/<artifactId>` |
| `--archetype` | 内置 archetype | 外部 archetype 坐标 `groupId:artifactId:version` |
| `--define KEY=VALUE` | 无 | 追加 archetype 属性，可重复；外部 archetype 的参数通过它传入 |
| `--verify` | 关闭 | 生成后在工程内执行 `mvn -B package`（编译 + 测试） |
| `--offline` | 关闭 | 传 `-o` 给 Maven |
| `--dry-run` | 关闭 | 只打印将执行的 Maven 命令 |

目标目录已存在且非空时脚本直接报错退出，不会覆盖或删除用户文件。

## 常用示例

```bash
# 默认参数生成到当前目录
python scripts/create_spring_boot_project.py --artifact-id demo

# 指定坐标与包名，并在生成后构建验证
python scripts/create_spring_boot_project.py --artifact-id order-service \
  --group-id com.acme --package com.acme.order --boot-version 4.1.3 --java-version 21 --verify

# 生成 Spring Boot 3.5.x 存量项目（Java 17）
python scripts/create_spring_boot_project.py --artifact-id legacy-api \
  --boot-version 3.5.6 --java-version 17

# 使用外部 archetype（可配合 --define 传其专属参数）
python scripts/create_spring_boot_project.py --artifact-id my-app \
  --archetype org.apache.maven.archetypes:maven-archetype-quickstart:1.4

# 只查看底层 Maven 命令
python scripts/create_spring_boot_project.py --artifact-id demo --dry-run
```

## 底层等价命令

内置 archetype 的本质是两段标准 Maven 命令，解释原理或手工复现时使用（`<AR>` 为 `assets/spring-boot-starter-archetype` 的绝对路径）：

```bash
# 1. 安装内置 archetype 到本地仓库（脚本会复制到临时目录执行，保持技能目录干净）
mvn -B -q -f <AR>/pom.xml install

# 2. 非交互生成工程（在 output-dir 下执行）
mvn -B archetype:generate \
  -DarchetypeGroupId=com.workbuddy.archetype \
  -DarchetypeArtifactId=spring-boot-starter-archetype \
  -DarchetypeVersion=1.0.0 \
  -DgroupId=com.example -DartifactId=demo -Dversion=0.0.1-SNAPSHOT \
  -Dpackage=com.example.demo -DjavaVersion=21 -DspringBootVersion=4.2.0 \
  -DinteractiveMode=false
```

## 内置 archetype 位置与维护

- 模板工程：`assets/spring-boot-starter-archetype/`（`pom.xml` + `src/main/resources/META-INF/maven/archetype-metadata.xml` + `archetype-resources/`）。
- 生成项目根 `pom.xml` 由 archetype 自动过滤，无需在元数据中声明；`README.md` 等根文件需显式 fileSet。
- `archetype-resources` 中的 Markdown 不要写行首 `##`（Velocity 单行注释，会被吞掉），改用 `**标题**`。
- `.gitignore` 不放进 archetype 资源（Maven jar 默认排除点文件），由脚本生成后写入。
- 修改模板后无需手动 install，脚本每次都会重新安装内置 archetype。新增自定义参数时同步更新 `archetype-metadata.xml` 的 `requiredProperties` 与脚本参数映射。
- 细节与排错见 `references/troubleshooting.md`；扩展 archetype 的写法见 `references/customizing-archetype.md`。

## 约束

- 用户明确要求 Maven Archetype 时，不要把生成方式偷换成 Spring Initializr（start.spring.io）。
- 不得在用户已有内容的目录中强制覆盖生成；先确认新 artifactId 或新目录。
- `--verify` 失败时如实反馈失败阶段与关键日志，不要把未验证的工程描述为“已验证通过”。
- 外部公开 archetype 往往锁定旧版 Spring Boot（例如 3.2.x、甚至 1.x），生成后应检查 `pom.xml` 中的 parent 版本并在汇报中说明。
