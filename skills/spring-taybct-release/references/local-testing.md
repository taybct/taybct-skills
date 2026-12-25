# 本地测试与环境操作

## 1. 环境探测

进入本地测试前先问用户环境（顺序：Nacos → Redis → 数据库 → RabbitMQ），然后由 AI 自行验证：

- **Nacos**（cloud 必须）：从 `spring-taybct-auth/src/main/resources/application.yml` 读 server-addr / namespace / group / 账号，登录并拉取配置。
  - Nacos 3.1.0 的 v1/v2 配置接口返回 `410 Gone`，改用 v3：
    ```bash
    TOKEN=$(curl -s -X POST "http://127.0.0.1:8848/nacos/v3/auth/user/login" \
      -d "username=nacos&password=nacos" | python -c "import json,sys;print(json.load(sys.stdin)['accessToken'])")
    curl -s "http://127.0.0.1:8848/nacos/v3/admin/cs/config/list?pageNo=1&pageSize=100&namespaceId=taybct-3-5-x&groupName=dev&accessToken=$TOKEN"
    ```
  - 从配置取 Redis、数据源（primary）、RabbitMQ 连接信息再分别测连通。
- **Redis**：端口连通 + `PING`（如 `127.0.0.1:6379`、db 5）。
- **数据库**：
  - SQLite：`_ini/sqlite/taybct.db` 存在且可打开；`jdbc:sqlite:${user.dir}/_ini/sqlite/taybct.db` 依赖启动 cwd = 项目根（sqlite-jdbc 不会自动建父目录，`${user.dir}` 是 JVM 的 cwd）。
  - PostgreSQL：`127.0.0.1:5432`，库名 `taybct`（常见账号 postgres/password，以配置为准）。
- **RabbitMQ**（可选）：`127.0.0.1:5672`（vhost `taybct`）AMQP 握手。
- 检查 Nacos 配置里的版本号（如 `taybct.yml` 的 `application.version`）是否已同步为本版本；locally 修改 Nacos 配置需用户认可。

## 2. Nacos 配置导出（cloud 发布 archetype 前必做）

```bash
python <skill>/scripts/nacos_export_config.py \
  --server http://127.0.0.1:8848/nacos --username nacos --password nacos \
  --namespace taybct-3-5-x --group dev \
  --out D:/dev/projects/gitee/spring-taybct/spring-taybct-cloud/_ini/nacos/nacos-config.zip \
  --expected-version <version>
```

- 导出接口：`GET /nacos/v3/admin/cs/config/export?ids=<ids>&namespaceId=<ns>&accessToken=<tok>`（v3 必须带 `ids`，取 `/v3/admin/cs/config/list` 的全部 id）。
- 导出包结构：`<group>/<dataId>` + `.metadata.yml`（与历史包一致）。
- 校验：`--expected-version` 会检查 `<group>/taybct.yml` 的 `application.version`；不一致直接失败。
- 导出后提交进 cloud 仓库（`_ini/nacos/nacos-config.zip` 是受跟踪文件，archetype 会打包 `_ini`）。
- 单测/测试用数据：`nacos_export_config.py` 只做导出与校验，不修改 Nacos。

## 3. PostgreSQL → SQLite 转换（先问用户）

原则：用户同意才转换；`tools`/`cloud`/`single` 各自仓库的 `_ini` 都按此处理。

1. 清空四张开发期日志表（`api_log`、`scheduled_log`、`scheduled_log_centralized`、`undo_log`），属正常清理，不需要备份。
2. 导出 PG：
   ```bash
   PGPASSWORD=<password> "/d/Program Files/PostgreSQL/15/bin/pg_dump.exe" \
     -h 127.0.0.1 -p 5432 -U postgres -d taybct \
     --no-owner --no-privileges --encoding=UTF8 --inserts \
     -f <repo>/_ini/pgsql/taybct.sql
   ```
3. 转换：
   ```bash
   python <skill>/scripts/pg_to_sqlite.py --host 127.0.0.1 --port 5432 \
     --user postgres --password <password> --db taybct --out <repo>/_ini/sqlite/taybct.db
   ```
   （脚本依赖 `pg8000`；类型映射与既有库口径一致：varchar/bpchar→text(n)、bool→INTEGER、timestamp/time→text(6)、json/jsonb→TEXT、bytea→BLOB 等。）
4. 校验：表数/索引数/行数与 PG 一致、`PRAGMA integrity_check`=ok、`foreign_key_check` 为空、逐表逐行比对 0 差异；与旧 sqlite 比对表名/列名/索引名一致。
5. 两个文件提交前需用户确认（它们受 git 跟踪）。

## 4. cloud 本地启动

```bash
# 构建（在 cloud 根目录）
./gradlew --offline :spring-taybct-auth:bootJar :spring-taybct-gateway:bootJar \
  :spring-taybct-modules:spring-taybct-module-system:bootJar ...   # 或直接 ./gradlew bootJar
# 产物：build/libs/<name>-<version>.jar 并复制到 target/
```

启动（**cwd 必须是 cloud 根目录**，SQLite 路径才正确）：

```bash
cd <cloud>
"D:/dev/environment/JDK/jdk-21/bin/java" -jar target/<jar>-<version>.jar \
  > <工作区>/tmp/logs/<module>.log 2>&1 &
```

- 必须模块：auth(9000)、gateway(9102)、module-system(8101)、admin-websocket(8003)；可选：admin-file(8002)、admin-log(8001)、admin-monitor(8000)、module-lf(8103)、module-scheduling(8102)、module-online-doc(8105)。
- 判定：日志出现 `Started ... in xx seconds`，端口 LISTENING，`/actuator/health` 200。
- 启动失败：读日志定位原因，说明并修复后重启；常见为配置缺失、数据库路径、端口占用、依赖版本。

## 5. single 本地启动

single 默认 `java -jar` 可能因 nacos starter 生效（`No spring.config.import` / bean 冲突）、bcprov 嵌套 jar 验签失败而启不来；3.5.7 起配置统一为 `application.yml`，不再需要 bootstrap 参数。可行方式（不改仓库）：

```bash
cd <single>
./gradlew --offline :run:bootJar          # 产出 target/run-<version>.jar
java -Djarmode=tools -jar target/run-<version>.jar extract --destination <tmp>/single-extract
java -Dspring.cloud.nacos.config.enabled=false \
     -Dspring.cloud.nacos.discovery.enabled=false \
     -cp "<tmp>/single-extract/run-<version>.jar;<tmp>/single-extract/lib/*" \
     io.github.taybct.single.RunApplication \
     --spring.datasource.dynamic.datasource.pgsql-db.driver-class-name=org.postgresql.Driver \
     --spring.datasource.dynamic.datasource.pgsql-db.url=jdbc:postgresql://127.0.0.1:5432/taybct \
     --spring.datasource.dynamic.datasource.pgsql-db.username=postgres \
     --spring.datasource.dynamic.datasource.pgsql-db.password=<password>
```

- 端口 9102；验证 `http://127.0.0.1:9102/login` 返回 200 即启动成功（功能交用户）。
- 不改配置时 `application-datasource.yml` 里是 `ENC(...)` 密文，用命令行参数覆盖为明文/可连通的库。
- 示例 archetype 项目（`run-1.0.0.jar` 等）同样方式构建启动。

## 6. 前端

- **每次问用户**前端项目地址（本地路径或远端 URL），不得默认/写死某个前端。
- 常见本地前端 `D:/dev/projects/gitee/vue-pure-admin`（Vite，端口 8668，代理 `/api` 到网关 9102）。
- node / pnpm 版本不匹配时按用户规则：用 nvm-windows 切到项目需要的 node，再装/切对应 pnpm（不要用全局版本硬跑或临时 npx 绕过）；若本机无 nvm 先装 nvm。
- 启动（Windows 下 package.json 脚本的前置环境变量 cmd 可能不识别，可直接起 vite）：
  ```bash
  cd <frontend>
  NODE_OPTIONS=--max-old-space-size=4096 ./node_modules/.bin/vite
  ```
- 用 Chrome（优先，否则系统默认浏览器）打开 `http://127.0.0.1:<port>/`，交用户验证。
- 用户回复验证完毕后才继续。

## 7. 关闭本次启动的服务

- 按端口找 PID 并结束（Windows）：`netstat -ano | grep LISTENING | grep -E ":(9000|9100...)"` → `taskkill //F //PID <pid>`。
- 关闭范围：本次启动的后端 java 进程与前端 vite 进程；**不动** Nacos、Redis、PostgreSQL、RabbitMQ 等用户自有进程。
- 关闭后核对这些端口均无 LISTENING。
- 运行期改动的受控文件（如 `_ini/sqlite/taybct.db` 被写入）需问用户是否还原或提交。
