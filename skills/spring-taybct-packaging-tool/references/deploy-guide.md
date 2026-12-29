# 完整部署方案参考

来源：`https://mangocrisp.github.io/code/taybct/3.5.x/get-started/deploy.html`
补充：`get-started/environments.html`、`reference/dockerJarCR.html`、`ware/soft/`

生成部署文档时：**先读项目内已有说明文档**（README、`docs/`、`deploy*.md`、`docker-compose*`、`run*.sh|bat`、`_ini/` 配置），以项目实际内容为主，本文件作为补齐与校验基准；所有密码/令牌使用占位符。

## 1. 运行环境

| 项 | 要求 |
|---|---|
| JDK | Spring TayBct 3.5.x → JDK 21；3.2.x → JDK 17；2.7.x → JDK 8（Spring Boot 3.x 最低 JDK 17） |
| 构建 | Maven 3.9.x（推荐 JDK 17/21）或 Gradle（项目 wrapper 版本为准） |
| 磁盘 | jar 同级目录预留足够空间，日志与上传文件单独规划 |
| 客户端 | Windows 服务器建议安装 Git（Git Bash 提供 `tail`，便于后续 Jenkins 自动化部署） |

## 2. 中间件清单（按项目实际裁剪）

| 中间件 | 适用 | 默认端口 | 说明 |
|---|---|---|---|
| 数据库 PostgreSQL / MySQL / Oracle | 必须 | 5432 / 3306 / 1521 | 多数据源兼容；taybct 配置支持 `ENC(...)` SM4 加密连接信息 |
| Redis | 必须 | 6379 | 权限过滤、系统参数/字典、分布式锁、缓存 |
| Nacos | **Cloud 必须**，Single 不需要 | 8848（3.x 控制台 8080） | 注册中心 + 配置中心；3.5.x 通过 `spring.config.import` 导入配置（旧版为 `shared-configs`）；命名空间与分组需与 `application.yml` 一致 |
| RabbitMQ | 可选 | 5672 / 15672 | 延迟消息、分布式日志、第三方对接；`x-delayed-message` 插件按需启用 |
| MinIO / RustFS | 可选 | 19000 / 19001 | 对象存储；3.5.x 推荐 RustFS（`taybct.file.type: rustfs`） |
| Elasticsearch / Logstash | 可选 | 9200 | 接口日志同步（`taybct_api_log` + `api_log`） |

中间件安装参考：`https://mangocrisp.github.io/ware/soft/`

## 3. 目录与配置规划

### Single（单体）

1. 将 jar 上传到服务器任意位置（磁盘空间充足）。
2. 在 jar 同级目录创建 `config/`，把项目 `run/src/main/resources/`（或对应模块 resources）下的配置文件放入该目录，用于外置覆盖。
3. 创建 `logs/` 目录存放应用日志；创建 `run.sh` / `run.bat` 启动脚本。

### Cloud（微服务）

与单体类似，可分布在多台服务器、同一服务器多个目录或多个启动命令；只需保证各服务都能连到同一个 Nacos（注册中心 + 配置中心）与 Redis。每个 jar 对应一个启动命令，建议再提供 `run-all.sh` / `run-all.bat` 批量启动。

推荐目录结构：

```
/data/taybct/
├── app/                 # 各服务 jar（或单服务 app.jar）
│   ├── gateway.jar
│   ├── auth.jar
│   └── module-system.jar
├── config/              # 外置 application.yml / datasource.yml / redis.yml ...
├── logs/                # 按模块分子目录
├── run.sh               # 通用启动脚本
├── run-gateway.sh       # 单服务启动（可选）
└── run-all.sh           # 批量启动
```

## 4. Linux 启动脚本（`run.sh`）

依据官方部署文档，按项目实际路径与参数替换：

```bash
#!/bin/bash
java=env/linux/jdk-21/bin/java
jar=$1
echo "" > "$jar.out"
echo "*****************start begin*****************"
oldpid=$(ps -ef | grep java | grep "$jar" | grep -v grep | awk '{print $2}')
if [ x"$oldpid" != x"" ]; then
    echo "$jar was running..."
    echo "try restart"
    kill -9 $oldpid
    echo "killed PID is $oldpid"
else
    echo "run $jar ...."
fi
vm="-Dfile.encoding=utf-8 \
-Dmaven.wagon.http.ssl.insecure=true \
-Dmaven.wagon.http.ssl.allowall=true \
--add-opens java.base/java.util=ALL-UNNAMED \
--add-opens java.base/java.lang=ALL-UNNAMED \
--add-opens java.base/java.lang.reflect=ALL-UNNAMED \
--add-opens java.base/java.lang.invoke=ALL-UNNAMED \
--add-opens java.base/java.lang.io=ALL-UNNAMED"
params="--spring.profiles.active=prod \
--spring.cloud.nacos.discovery.server-addr=<NACOS_ADDR>:8848 \
--spring.cloud.nacos.config.server-addr=<NACOS_ADDR>:8848 \
--spring.cloud.nacos.username=<NACOS_USER> \
--spring.cloud.nacos.password=<NACOS_PASSWORD>"
nohup $java $vm -jar "$jar" $params >"$jar.out" 2>&1 &
nowpid=$(ps -ef | grep java | grep "$jar" | grep -v grep | awk '{print $2}')
echo "*****************start success,new PID is $nowpid*****************"
```

- 不需要控制台日志时：`nohup $java $vm -jar "$jar" $params >/dev/null 2>&1 &`
- 微服务单服务脚本：`./run.sh gateway.jar`、`./run.sh auth.jar`、`./run.sh module-system.jar`
- 批量启动 `run-all.sh`：

```bash
#!/bin/bash
./run-gateway.sh &
./run-auth.sh &
./run-module-system.sh &
```

### 运维常用命令

```bash
ps -ef | grep run.jar                 # 查看 jar 进程 PID
netstat -lnp | grep <PORT>            # 查看端口占用（需 root）
kill -9 <PID>                         # 停止 jar
tail -f run.jar.out                   # 查看控制台日志
tail -f ./logs/<模块>/info.log        # 查看应用日志（debug/info/warning/error）
echo "" > run.jar.out                 # 清空日志（不要直接删除运行中的日志文件）
```

日志定期清理（crontab 示例，每周日 0 点）：

```
0 0 * * 0 /data/jar/clearlog.sh
```

`clearlog.sh`：`cat /dev/null > nohup.out`（或指定 `$jar.out`）。

## 5. Windows 启动脚本（`run.bat`）

```bat
@echo off
chcp 65001
TITLE=%~dp0%1
set java=env\win\jdk-21\bin\java.exe
set jar=%1
for /f "tokens=1-5" %%i in ('env\win\jdk-21\bin\jps ^|findstr "%jar%"') do (
    echo kill the process %%i
    taskkill /pid %%i -t -f
    goto start
)
:start
set vm=-Dfile.encoding=utf-8 ^
-Dmaven.wagon.http.ssl.insecure=true ^
-Dmaven.wagon.http.ssl.allowall=true ^
--add-opens java.base/java.util=ALL-UNNAMED ^
--add-opens java.base/java.lang=ALL-UNNAMED ^
--add-opens java.base/java.lang.reflect=ALL-UNNAMED ^
--add-opens java.base/java.lang.invoke=ALL-UNNAMED ^
--add-opens java.base/java.lang.io=ALL-UNNAMED
set params=--spring.profiles.active=prod ^
--spring.cloud.nacos.discovery.server-addr=<NACOS_ADDR>:8848 ^
--spring.cloud.nacos.config.server-addr=<NACOS_ADDR>:8848 ^
--spring.cloud.nacos.username=<NACOS_USER> ^
--spring.cloud.nacos.password=<NACOS_PASSWORD>
echo "启动中：%jar%"
%java% %vm% -jar %jar% %params%
exit
```

微服务批量启动 `run-all.bat`：

```bat
@echo off
start cmd /k "timeout -nobreak 2 && run-gateway.bat"
start cmd /k "timeout -nobreak 2 && run-auth.bat"
start cmd /k "timeout -nobreak 2 && run-module-system.bat"
exit
```

## 6. 启动参数说明与优先级

**VM 参数**
- `-Dfile.encoding=utf-8`：UTF-8 字符集
- `-Dmaven.wagon.http.ssl.insecure=true`、`-Dmaven.wagon.http.ssl.allowall=true`：允许 SSL
- `--add-opens java.base/**=ALL-UNNAMED`：JDK 17/21 模块化必须；JDK 8 可省略。遇到 `java.base 模块不向未命名模块 opens java.*` 时按报错追加对应 `--add-opens`

**Jar 参数**
- `--spring.profiles.active=test|prod`：环境
- `--spring.cloud.nacos.discovery.server-addr=`、`--spring.cloud.nacos.config.server-addr=`、`--spring.cloud.nacos.username=`、`--spring.cloud.nacos.password=`：微服务 Nacos 连接（单体可不配）
- `--server.port=<PORT>`：覆盖端口

**配置优先级（微服务 / 使用 Nacos 配置中心）**

```
Nacos > 启动参数 > application.yml > @Value(${key=value})
```

外部 `config/` 目录中的配置文件优先级高于 jar 内同名配置。

## 7. Docker 部署方案

详细构建/推送/运行命令见 `docker-and-registry.md`。官方 Dockerfile 要点：

- 基础镜像推荐 `openjdk:21`（国内环境可配置镜像加速）
- `ENV TZ=Asia/Shanghai`、`ENV JVM_OPTS`、`ENV JAR_OPTS=""`、`ENV JAR_PORT=8080`
- `ARG JAR_FILE`，`ADD $JAR_FILE jar/app.jar`，`ADD ./run.sh run/run.sh`
- `run.sh` 内容：`cd "$1" || exit; java $JVM_OPTS -jar "$2" --server.port=$JAR_PORT $JAR_OPTS`
- `ENTRYPOINT ["run/run.sh", "/taybct/jar", "./app.jar"]`
- 运行时挂载 `config/` 与 `logs/`，通过 `-e JAR_OPTS=...` 传入 Nacos 等参数，访问 `/actuator/health` 验证

## 8. 注意事项

1. Linux 无图形界面，务必做好运维记录（部署时间、版本号、jar 路径、启动参数、PID、端口）。
2. 启动前确认中间件（数据库、Redis、Nacos 等）已就绪且网络可达；微服务确认 Nacos 命名空间、分组、账号密码正确。
3. 生产环境修改默认账号密码与 `ENC(...)` 加密密钥；`config/` 外置配置不要随 jar 泄露到公共仓库。
4. 日志勿直接删除正在写入的 `*.out`，用 `echo "" >` 或 `cat /dev/null >` 清空；配置日志轮转或定时清理。
5. 回滚：保留上一版本 jar（`app-<version>.jar`），停止当前进程后以旧 jar 与同一份 `config/` 重启。
6. 端口冲突先 `netstat -lnp | grep <PORT>` 定位再处理；容器部署确认 `-p` 宿主端口与 `JAR_PORT` 一致。
7. 镜像与 jar 标签使用版本号（如 `3.5.0`），避免全部使用 `latest` 导致无法回滚。

## 9. 前端部署方案与注意事项（打包前端时必含）

打包前端后，`generate_deploy_doc.py --frontend-artifacts <json>` 会在文档第 10 节自动生成以下内容（后续章节自动顺延为 11、12），核对项目实际信息后交付：

1. **前端运行环境**：交付物为纯静态文件，运行服务器无需 Node.js；推荐 Nginx 1.24+ 或由 Spring Boot 静态目录托管（Node 与 pnpm 仅构建机需要）。
2. **方式一：Nginx 独立托管（推荐）**：
   - 解压 `<name>-dist.zip`（zip 根目录直接含 `index.html`）到 `/data/taybct/frontend/`。
   - `nginx.conf` 必含：`root /data/taybct/frontend;`、`location / { try_files $uri $uri/ /index.html; }`（history 路由防刷新 404）、`/api/` 反向代理到后端网关（默认 `http://127.0.0.1:9102`，按 `VITE_API_BASE_URL` 与网关前缀核对 `proxy_pass` 末尾是否带 `/`）、`index.html` 与运行时 `config.json` 禁缓存、带 hash 的 js/css/图片长缓存。
3. **方式二：后端服务托管（官方入口 `/pureadmin/index.html`）**：
   - 前端 publicPath（`VITE_BASE_PATH` / `VITE_PUBLIC_PATH`）须为 `/pureadmin/`，否则 js/css 404。
   - 外置方式：dist 内容放到 `/data/taybct/frontend-static/pureadmin/`，后端启动追加 `--spring.web.resources.static-locations=...,file:/data/taybct/frontend-static/`；或放后端模块 `src/main/resources/static/pureadmin/` 重打 jar（先建分支）。
4. **注意事项**：构建时写死的 `VITE_APP_BASE_API` 绝对地址导致的跨域/地址不符（推荐相对路径 + Nginx 同域反代）、CORS、history 刷新 404、访问子路径与 publicPath 一致、发版清旧目录防缓存（强刷 Ctrl+F5）、`public/config.json` / `platform-config.json` 运行时外置修改（勿放密钥，浏览器可见）、HTTPS 页面不能请求 HTTP 接口（混合内容）、保留旧 zip 以便回滚。
