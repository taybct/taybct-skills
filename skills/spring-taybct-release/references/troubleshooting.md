# 常见坑与排查

## 平台 API

| 现象 | 原因 | 处理 |
|---|---|---|
| Gitee 建 Release 返回 400 | 用了 JSON body | 改 `application/x-www-form-urlencoded` |
| Gitee PATCH Release 返回 406 | 缺少字段 | 带齐 `tag_name`、`name`、`body`、`prerelease`、`target_commitish` |
| GitCode 建 Release 成功但页面“最新发布”还是旧版本 | 未传 `release_status`，默认 `none` | 创建时带 `release_status=latest`；已创建则 PATCH 补上并带齐其他字段 |
| GitCode 删 tag 后 Release 也没了 | 平台联动 | 重新打 tag 再建 Release；不支持 DELETE release |
| GitCode `GET /releases/tags/<tag>` 返回 200 `{}` | 接口约定 | 用列表接口按 `tag_name` 判断是否存在 |
| GitCode `GET /releases/latest` 结果不一致 | 需 `?type=latest`（或看列表 `release_status`） | 以列表里 `release_status=latest` 为准 |
| Nacos v1/v2 配置接口 410 | Nacos 3.1.0 已废弃 | 用 `/v3/auth/user/login` + `/v3/admin/cs/config/list` + `/v3/admin/cs/config/export?ids=...` |
| Nacos export 报 `ids is null` | export 必须传 `ids` | 先 list 取全部 id 逗号拼接 |
| Central 状态查询 500 | 平台接口偶发 | 以 `repo1.maven.org` 可访问为准，轮询等待 |

## GPG 与 Maven Central

| 现象 | 原因 | 处理 |
|---|---|---|
| `Could not find a public key by the key fingerprint` | 用子密钥签名 | `settings.xml` 的 `<gpg.keyname>` 写 `7414F9E8!`（强制主密钥）；tools 的 Gradle `signing` 也需用主密钥 |
| 上传校验失败提示公钥不存在 | 公钥未上传到 Central 认可的 keyserver | 上传 `keyserver.ubuntu.com` 与 `keys.openpgp.org` 后重试 |
| `No pinentry`（Git Bash） | gpg 找不到 pinentry | `~/.gnupg/gpg-agent.conf` 写 `pinentry-program C:/Program Files/Git/usr/bin/pinentry-w32.exe` |
| Maven `-B` 不弹口令输入 | 非交互模式 | `-Denv.MAVEN_GPG_PASSPHRASE="$GPG_PASSPHRASE"`（仅 `export MAVEN_GPG_PASSPHRASE` 不一定生效） |
| 当前 shell 仍用旧过期密钥 `48C4125E` | 进程环境变量继承了旧值 | 命令显式加 `GPG_KEY_ID=7414F9E8 GPG_SECRET_KEY_RING_FILE=D:/dev/environment/gpg/7414F9E8.asc`；检查用户级环境变量、`settings.xml`、`~/.jreleaser/config.toml` |
| 上传超时 `Connection timed out: getsockopt` | 未走代理或端口为空 | 从 `$HTTPS_PROXY` 取端口，显式 `-Dhttps.proxyHost/Port`；不要用未定义变量拼端口 |
| JReleaser 报 401 | `~/.jreleaser/config.toml` 里 GitHub token 过期 | 换成当前有效 `GITHUB_TOKEN` 并验证 `/user`；同时核对 Central 凭据与 `settings.xml` 的 `taybct` 一致 |
| tools 发布没有 deploymentId | jreleaser 的 staging 目录配置与实际输出不一致 | 用 nmcp 聚合任务 `publishAggregationToCentralPortal` |

## 运行与启动

| 现象 | 原因 | 处理 |
|---|---|---|
| single 直接 `java -jar` 报 `No spring.config.import` / bean 冲突 | single 依赖带 nacos starter，未走 `taybct.py run` 的启动参数 | 使用 `python taybct.py run`，或手动启动时加 `-Dspring.cloud.nacos.config.enabled=false -Dspring.cloud.nacos.discovery.enabled=false` |
| single 报 `JCE cannot authenticate` / `JCE cannot authenticate the provider BC` | bcprov 1.87 在 Spring Boot 嵌套 jar 下签名验证失败 | `-Djarmode=tools` 解包后用平坦 classpath 启动（见 `local-testing.md`），或后续升级/重打签名 |
| single 数据源连不上 | `application-datasource.yml` 里是 `ENC(...)` 密文 | 命令行覆盖 datasource 参数，或按指南配置 SM4 解密 |
| SQLite 报 `path to '_ini/sqlite/taybct.db' does not exist` | 启动 cwd 不对 / 父目录不存在 | 必须从项目根目录启动（`${user.dir}` = cwd）；sqlite-jdbc 不自动建父目录 |
| `jdbc:sqlite:/_ini/...` 失败 | Windows 把 `/` 当盘符根 | 用相对路径并保证 cwd 正确，或用绝对路径 |
| cloud 某模块编译找不到 `tool.core.util.StringPool` | tools 移除了 LGPL 来源类 | 改用 `com.baomidou.mybatisplus.core.toolkit.StringPool` |
| cloud `module-business` Maven 构建报错 | 只有 `build.gradle`，父 pom `<modules>` 已列出 | 补 `pom.xml`；源码目录如为测试文件按用户指示不提交 |
| 运行后 `_ini/sqlite/taybct.db` 被改动 | 应用写入运行数据 | 问用户是否还原/提交；发布前可重导干净库 |
| 本地 Nacos 版本号落后 | `taybct.yml` 的 `application.version` 未更新 | 用 Nacos v3 接口更新（前先确认是否需要）；仓库导出包同步重导 |

## 前端

| 现象 | 原因 | 处理 |
|---|---|---|
| `pnpm dev` 后 Vite 报 `vue-demi package.json file does not exist` | 全局 pnpm 与项目锁文件/布局版本不一致，或构建脚本被忽略 | 按用户规则用 nvm 切 node/pnpm；临时可用项目要求的 pnpm 版本安装 |
| package.json 的 `dev` 脚本在 Windows 失败 | 前置环境变量语法 cmd 不识别 | 直接在 bash 中 `NODE_OPTIONS=... ./node_modules/.bin/vite` |
| 接口 401 | 网关可达但未登录 | 属正常，交用户在页面登录验证 |

## 阶段 1.5 合规与 JavaDoc 门禁

| 现象 | 原因 | 处理 |
|---|---|---|
| 源码文件头重复或版权链接不一致 | 未按统一模板补头、全局替换误伤 | 用 `license-compliance/scripts/apply_headers.py --dry-run` 预览；全局替换排除二进制文件，详见 `compliance-gates.md` |
| `THIRD-PARTY.txt` 构建时被自动改写 | `license-maven-plugin` 绑定了默认构建 | 移除 `<executions>`，改为显式 `mvn license:aggregate-add-third-party` |
| 出现 LGPL/GPL/AGPL/EPL/MPL 依赖或复制代码头冲突 | 与主许可证 Apache 2.0 不兼容 | 立即停下报告，由用户决定保留原头登记 / 重写 / 删除，禁止私自改头 |
| JavaDoc 报 `@param`/HTML/`@link` 或编码错误 | 注释不规范或 Windows 中文编码不一致 | 按 `java-doc-checker` 修复注释与编码配置；禁止 `-Xdoclint:none` 屏蔽，详见 `compliance-gates.md` |
| 修复门禁问题后基线分支被直接改动 | 未从基线新建修复分支 | 先 `git checkout -b fix/...` 从基线切出，合并远端最新基线后再合回；发布期间不 push |
| 阶段 9 `git branch -d <branch>` 报「not fully merged」 | 临时分支含未合并进基线的提交 | 保留分支并报告用户决定，**禁止 `-D` 强删**；先核对是否已合并回基线、是否漏提交 |

## 其他

- Git Bash 的 `/tmp/xxx` 与 Windows Python 路径不一致：传给 Python 前用 `cygpath -w` 转换，或直接用工作区内路径。
- Cloud 的 `_ini/nacos/nacos-config.zip` 是受跟踪文件，archetype 打包的是**工作区当前内容**；不重新导出就会把旧配置打进 archetype，已发布版本无法覆盖。
- 发布日志里的 `Commit` 与 tag 指向不一致：统一写 tag 指向提交，或字段改名「基线提交」。
- `ENC(...)` 是框架文档化的 SM4 加密连接特性（博客指南 `guide/dbencryptedconnect.html`），不是缺陷。
- 发版仓库是独立仓库（`spring-taybct-cloud` / `-single` / `-tools`），只放 `main`；共享主仓 `spring-taybct` 的 `cloud` / `single` 分支与发版仓库 `main` 指向同一个提交。
