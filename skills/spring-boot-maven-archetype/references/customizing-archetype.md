# 定制内置 archetype

内置 archetype 是一个标准 `maven-archetype` 工程，可自由扩展模板内容与参数。

## 目录结构

```
assets/spring-boot-starter-archetype/
├── pom.xml                                  # packaging=maven-archetype，依赖 archetype-packaging
└── src/main/resources/
    ├── META-INF/maven/archetype-metadata.xml # 文件集与必填属性声明
    └── archetype-resources/                  # 生成模板（Velocity 语法）
        ├── pom.xml
        ├── README.md
        ├── src/main/java/Application.java
        ├── src/main/java/web/HelloController.java
        ├── src/main/resources/application.yml
        └── src/test/java/ApplicationTests.java
```

## 增加模板文件

- 默认规则：`archetype-resources/src/main/java` 与 `src/test/java` 下文件按 `package` 落到对应包路径，并做 `${...}` 替换（fileSet `filtered=true packaged=true`）。
- 新增目录（如 `src/main/resources/static`、`.github`）需在 `archetype-metadata.xml` 追加对应 `<fileSet>`，否则不会生成。

## 增加自定义属性

1. 在 `archetype-metadata.xml` 的 `requiredProperties` 声明并给出 `defaultValue`，例如：

   ```xml
   <requiredProperty key="serverPort">
       <defaultValue>8080</defaultValue>
   </requiredProperty>
   ```

2. 模板中用 `${serverPort}` 引用。
3. 在 `scripts/create_spring_boot_project.py` 中增加对应参数（或允许通过 `--define serverPort=9090` 传入），并在 `build_generate_command` 的属性字典中输出。
4. 重新运行脚本验证（脚本每次都会把内置 archetype 重新安装到本地仓库）。

## 版本与坐标

- archetype 自身坐标在 `assets/spring-boot-starter-archetype/pom.xml`（`com.workbuddy.archetype:spring-boot-starter-archetype:1.0.0`），修改版本时同步更新 `scripts/create_spring_boot_project.py` 顶部的 `ARCHETYPE_*` 常量。
- 模板默认的 Spring Boot 版本在 `archetype-metadata.xml` 的 `springBootVersion` 默认值，与脚本 `DEFAULT_BOOT_VERSION` 保持一致。

## Velocity 注意点

- `${groupId}`、`${artifactId}`、`${version}`、`${package}` 以及 `requiredProperties` 中的属性可用。
- 其他 `${...}`（如 `${project.version}`）会被当成占位符，需要写成 `\${project.version}`。
- 行首 `##` 是单行注释，会整行消失；Markdown 标题改用 `**粗体**` 或其他写法。
- `Maven jar` 默认排除点文件，`.gitignore` 等点文件由脚本在生成后写入，或改为普通文件名后重命名。
