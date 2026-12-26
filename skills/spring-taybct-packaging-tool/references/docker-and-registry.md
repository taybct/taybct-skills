# Docker 与自定义包仓库交付细则

## 凭据安全（强制）

- 地址、用户名、密码/token 只从用户输入或环境变量读取。
- 密码用 `--password-stdin` 传入 `docker login`；Maven `settings.xml` 若需临时生成，放在系统临时目录（不在仓库内），用完立即删除。
- 禁止写入 `Dockerfile`、`run.sh`、`pom.xml`、`build.gradle`、部署文档、日志、git 提交。
- 回复用户时只说明"已登录/推送成功"，不回显密码；用户名与仓库地址可回显。

## §Docker

### 1. 先确认用户要的 Docker 目标

询问并记录：

| 项 | 说明 |
|---|---|
| Docker 地址 | 远程 Docker daemon（`tcp://host:2375` 或 `ssh://user@host`），或容器镜像仓库地址（如 `registry.cn-hangzhou.aliyuncs.com`、`ghcr.io`、自建 Harbor） |
| 用户名 / 密码 | daemon 或镜像仓库认证信息；SSH 方式用密钥而非密码 |
| 镜像命名空间与标签 | 如 `<registry>/taybct/<模块名>:<版本>` |
| 目标运行端口与参数 | 如 `--spring.profiles.active=prod`、Nacos 地址、外置 config/logs 挂载路径 |

明确区分：
- **推送镜像到仓库**：构建镜像 → `docker login <registry>` → `docker push` → 目标机器 `docker pull` + `docker run`。
- **直接发送到目标 Docker 主机运行**：`docker -H <daemon>`（或 `DOCKER_HOST`）构建 → `docker run -d`；若该主机同时配了仓库，也可先 push 再 pull。

两者均支持时先向用户确认，不擅自选择。

### 2. Dockerfile 与 run.sh（按红线先建分支再写入项目）

```dockerfile
FROM swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/openjdk:21
MAINTAINER <邮箱>
ARG JAR_FILE
ENV TZ=Asia/Shanghai
ENV JVM_OPTS="\
-Dfile.encoding=utf-8 \
-Dmaven.wagon.http.ssl.insecure=true \
-Dmaven.wagon.http.ssl.allowall=true \
--add-opens java.base/java.util=ALL-UNNAMED \
--add-opens java.base/java.lang=ALL-UNNAMED \
--add-opens java.base/java.lang.reflect=ALL-UNNAMED \
--add-opens java.base/java.lang.invoke=ALL-UNNAMED \
--add-opens java.base/java.lang.io=ALL-UNNAMED"
ENV JAR_OPTS=""
ENV JAR_PORT=8080
EXPOSE $JAR_PORT
WORKDIR /taybct
ADD $JAR_FILE jar/app.jar
ADD ./run.sh run/run.sh
RUN ln -sf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ >/etc/timezone && mkdir -p jar/config jar/logs && chmod +x run/run.sh
ENTRYPOINT ["run/run.sh", "/taybct/jar", "./app.jar"]
```

`run.sh`：

```sh
#!/bin/sh
cd "$1" || exit
java $JVM_OPTS -jar "$2" --server.port=$JAR_PORT $JAR_OPTS
```

- 已有 Dockerfile / run.sh 时优先复用，只调整 `JAR_FILE` 或端口，不覆盖用户自定义内容。
- 多模块：每个可执行 jar 单独构建一个镜像，标签以模块名区分；不要把所有 jar 塞进一个镜像（除非用户明确要求）。

### 3. 构建、验证、推送/运行

```bash
# 登录（密码从 stdin，不回显）
printf '%s' "$DOCKER_PASSWORD" | docker login --username "$DOCKER_USERNAME" --password-stdin <registry>

# 构建（注意末尾的构建上下文 .）
docker build -f ./Dockerfile -t <registry>/<namespace>/<模块名>:<版本> \
    --build-arg JAR_FILE=<相对路径>/<模块名>-<版本>.jar .

# 本地冒烟（挂载外置配置与日志目录）
docker run -e JAR_OPTS='--spring.profiles.active=prod --spring.cloud.nacos.discovery.server-addr=<NACOS_ADDR>:8848' \
    -e JAR_PORT=<端口> -p <端口>:<端口> \
    -v <宿主机>/config:/taybct/jar/config \
    -v <宿主机>/logs:/taybct/jar/logs \
    --name <模块名> --restart=no -d <镜像名>:<版本>
curl -fsS http://localhost:<端口>/actuator/health

# 推送到仓库
docker push <registry>/<namespace>/<模块名>:<版本>
```

远程 Docker daemon：`export DOCKER_HOST="tcp://<host>:2375"`（或 `ssh://<user>@<host>`）后执行上述命令；TLS 场景需同时设置 `DOCKER_TLS_VERIFY=1` 与 `DOCKER_CERT_PATH`。

验证：`docker images` / `docker ps` / `docker logs <容器名>` / 健康检查返回 `UP`。

国内镜像加速：Linux `/etc/docker/daemon.json`、Windows `%USERPROFILE%\.docker\daemon.json` 配置 `registry-mirrors`（如 `https://docker.xuanyuan.me`、`https://docker.1ms.run`）后重启 Docker；仅在用户需要时配置，不擅自修改宿主 Docker 配置。

## §自定义包仓库

### 1. 询问并记录

| 项 | 说明 |
|---|---|
| 仓库地址 | 如 `https://nexus.example.com/repository/releases/` |
| 用户名 / 密码或 token | 只用于认证，不落盘 |
| 仓库类型 | Maven/Nexus、Gradle 仓库（Maven compatible）、HTTP/Nginx 文件仓、其他 |
| 坐标 / 路径 | `groupId:artifactId:version` 或自定义目录；是否允许 SNAPSHOT |

### 2. Maven 仓库（Nexus / Artifactory / 自建 Maven repo）

凭据通过临时 `settings.xml`（放系统临时目录，用完删除）或命令行属性传递：

```bash
mvn -B deploy -DskipTests \
    -s <临时 settings.xml> \
    -DaltDeploymentRepository=<repoId>::default::<仓库地址>
```

Gradle 项目发布到 Maven 仓库：在构建脚本配置 `maven-publish` + `publishing.repositories.maven { credentials { username = ...; password = ... } }`（从环境变量读取，不写死），再执行 `gradlew publish`；若用户不希望改项目文件，可直接用 `curl -u "$USER:$PASS" --upload-file <jar> <仓库地址>/<group路径>/<artifact>/<version>/<文件名>` 上传。

### 3. HTTP / 文件仓库

```bash
curl -fsS -u "$REPO_USER:$REPO_TOKEN" --upload-file "<jar绝对路径>" \
    "<仓库地址>/<模块名>/<版本>/<文件名>.jar"
```

上传后校验 HTTP 200，并在仓库目录/页面确认文件存在与大小一致；多模块逐个上传并汇总清单。

## §验证与汇报

交付时告知：目标地址（不含密码）、镜像 tag 或仓库坐标、每个产物的推送/上传状态、健康检查或 HTTP 校验结果、失败阶段与原因（如有）。
