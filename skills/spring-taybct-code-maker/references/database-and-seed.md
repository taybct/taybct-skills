# 自动读取后端数据库配置建表与生成测试数据规范

本能力由 `db_config.py`（配置发现、SM4 解密、统一连接执行）与 `prepare_database.py`（建表 + 业务测试数据）组成，并已集成进 `gen_backend.py`（`--apply-ddl` / `--seed`）。

## 1. 为什么必须自动读取后端配置

`spring-taybct` 的数据源配置有几种形态，手写或默认 `127.0.0.1:5432 postgres/password` 极易建错库：
- **dynamic-datasource 多数据源**：`spring.datasource.dynamic.datasource` 下同时存在 `sqlite3`、`pgsql-db`、`mysql-db` 等节点；后端实际默认连接由 `spring.datasource.dynamic.primary` 决定（cloud 官方 Nacos 模板默认 `primary: sqlite3`，single 默认 `primary: pgsql-db`）。
- **配置加密 `ENC(...)`**：数据源 `url` / `username` / `password` / `driver-class-name` 可能写成 `ENC(密文)`，由框架 `EncryptedDataSourceInitEvent` 交给 `SM4Coder.De` 解密。
- **配置文件分散**：
  - single：在 `<后端根>/run/src/main/resources/application.yml`（含 `profiles.active`）与 `application-datasource.yml`（以及 `application-<profile>.yml` / `application-datasource-<profile>.yml`）。
  - cloud：数据源主要在本地 Nacos 配置源 `_ini/nacos/nacos-config.zip`（`dev/taybct-datasource.yml`、`dev/taybct.yml` 等）以及目标业务模块 `src/main/resources/application*.yml` / `bootstrap*.yml`。

## 2. 脚本自动发现规则

1. 读取 cloud 本地 Nacos 配置 zip 与目标模块本地 yml（本地模块配置优先级更高；再叠加 `application-<active_profile>.yml`）。
2. 选数据源优先级：
   - `--ds <节点名>`（如 `pgsql-db`、`sqlite3`、`mysql-db`）精确指定；
   - 显式 `--db-type pg|mysql|sqlite` 时优先在 dynamic 节点中选匹配类型的数据源；
   - 默认使用 `spring.datasource.dynamic.primary`（未配置时回退 `master` 或唯一节点）；
   - 非 dynamic 单数据源配置（标准 `spring.datasource.url`）直接读取。
3. **SM4 解密 `ENC(...)`**（纯 Python 实现 SM4/ECB/PKCS5Padding，与框架 `SM4Coder.De` 一致）：
   - 密钥 `sm4.key` 查找顺序：`--sm4-key` 指定 → 配置 `sm4-key-path` → 项目根 `sm4.key` → `run/src/main/resources/sm4.key` → `spring-taybct-common/src/main/resources/sm4.key` → 目标模块 `src/main/resources/sm4.key` / `target/classes/sm4.key` → 项目内其它非 generated-sources 的 `sm4.key`。
   - 找不到 key 或解密失败会写入 `warnings` 并保留原值，不会静默乱连；此时可用 `--password` / `--user` / `--host` / `--port` / `--database` 显式覆盖。
4. 解析 JDBC URL 与占位符：
   - `${user.dir}` 替换为后端项目根目录（与 `taybct.py run` 的 `Popen(cwd=root)` 一致）；支持 `${ENV:default}` 环境变量占位符替换。
   - `jdbc:postgresql://host:port/db?currentSchema=...` → `pg`（schema 取 `currentSchema` 默认 `public`）。
   - `jdbc:mysql://host:port/db?...` → `mysql`（需要 Python 有 `pymysql`，缺失时脚本给出明确安装命令提示）。
   - `jdbc:sqlite:<path>` → `sqlite`（Python 标准库 `sqlite3`，相对路径按项目根解析；拒绝 `:memory:`）。
   - 命令行 `--host/--port/--database/--schema/--user/--password` 只在显式传入时覆盖配置值；`--sqlite-path` 可覆盖 SQLite 文件路径。
   - 所有日志与返回 JSON 中 `password` 只做掩码（`passwordConfigured` 布尔值），**不回显明文密码**。

> **主数据源对齐红线**：默认严格建到后端实际 `primary` 数据源，因为生成的 ServiceImpl 不带 `@DS` 注解时默认走 `primary` 查询。如果建到了别的库（例如后端 primary 是 `sqlite3` 却把表建到了 PG），页面查询会报表不存在！
> - 用户明确要求“建在 MySQL/PG”时，用 `--ds pgsql-db` / `--ds mysql-db` 指定，并在交付中提醒确认后端运行配置的 primary 是否一致（若不一致需同步调整后端配置）。
> - 若希望后端 primary 是 sqlite 时连的 sqlite 文件路径与脚本发现不一致（例如 `${user.dir}` 解析差异），用 `--sqlite-path` 指定运行中的实际 `.db` 文件。

## 3. 建表与测试数据命令

### 方式 A：随 `gen_backend.py` 一体执行（推荐）

```bash
# 按 spec.json 自动读取后端数据库配置建表，并插入测试数据（默认每表 10 条）
MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
  --project-root <后端项目根> --scaffold <cloud|single> \
  --spec <spec.json 路径> --apply-ddl \
  --seed --seed-file <seed.json 路径> --seed-count 10 \
  --verify --json

# 指定数据源节点（例如强制建到 PG 数据源 pgsql-db）
... --apply-ddl --ds pgsql-db --seed --seed-file <seed.json> ...
```

`--tables`（数据库已有表）模式也可追加 `--seed` 对已有表补测试数据（同样默认只建缺失表于 `--apply-ddl` 时、非空表跳过种子）。

### 方式 B：单独用 `prepare_database.py` 重跑/补数据

```bash
MSYS_NO_PATHCONV=1 python <skill>/scripts/prepare_database.py \
  --model <model.json 路径> \
  --project-root <后端项目根> --module <目标模块绝对路径> --scaffold <cloud|single> \
  --apply-ddl --seed --seed-count 10 --seed-file <seed.json 路径>
```

参数速查：

| 参数 | 作用 |
|---|---|
| `--apply-ddl` | 执行 `CREATE TABLE IF NOT EXISTS`（绝不 DROP 或修改已有列） |

> **建表 SQL 正式代码文件落盘**：通过 `gen_backend.py --spec` 生成业务代码时，无论是否连库执行，都会默认把完整建表 SQL（含列/表注释、`numeric(p,s)` 精度与索引 DDL）写入 `<后端项目根>/sql/business/<spec文件名主干>_schema.sql`（可用 `--sql-dir` / `--sql-name` 指定）。这份 SQL 与 Java/Vue 业务代码一起在当前功能分支交付、纳入 Git 版本管理与部署执行；重新生成覆盖前旧 SQL 会备份到缓存 `sql-backup/`。**后续改表/加列/改字段请用 `migrate_schema.py`（见 `schema-evolution.md`）生成增量迁移脚本到 `sql/business/migrations/`，不要直接 DROP 表重建。**
| `--seed` | 插入测试数据 |
| `--seed-count N` | 每表目标测试数据条数（默认 10）；`--seed-file` 行数超过 N 时按 `--seed-file` 实际行数全插，不足 N 时自动补齐到 N |
| `--seed-file` | AI 编写的业务样例 JSON（格式见 `requirement-inputs.md` 产物 2） |
| `--force-seed` | 表内已有数据仍强制追加（默认非空表跳过，保护真实数据） |
| `--dry-run` | 不连接数据库，只输出 `schema.sql` 和 `seed-preview.sql` 供检查 |
| `migrate_schema.py`（增量改表） | 后续需求改列/加列/改名/刷数据请用独立脚本 `scripts/migrate_schema.py`，参数见 `schema-evolution.md` |
| `--ds` / `--db-type` | 指定数据源节点名 / 强制选指定数据库类型的数据源 |
| `--no-backend-config` | 禁用配置自动发现，只用命令行连接参数 |

## 4. 测试数据生成细节（AI 须知）

- **主键与审计字段自动处理**：
  - `id`：显式生成唯一正 Long 雪花风格整数（不依赖数据库自增，因为框架 `id` 是 BIGINT 且 DDL 不带自增属性）。
  - `create_user` / `update_user`：填 `1`（管理员 id）；`create_time` / `update_time`：填当前时间（PG 传原生 `datetime` 对象、SQLite 存字符串）。
  - `is_deleted`：填 `0`（未删除）；`unique_key`：填 `0`（框架 `UniqueDeleteLogic` 约定未删除记录为 0）。
- **业务字段智能规则**（在 `--seed-file` 未提供或字段缺失时补齐）：
  - 状态/枚举：自动解析 `remark` 中的 `状态：0草稿 1已上架` 提取 `0/1` 循环取值。
  - 外键 `xxx_id`：若同批模型包含 `t_xxx` 表，自动关联到其已生成的真实 `id`。
  - 名称/编码/ISBN/手机号/邮箱/URL/封面图/价格/简介/日期/时间均按字段名与中文备注匹配对应合理值，字符串自动按 `columnLength` 截断。
- **写入安全**：表名与列名经过 `^[A-Za-z_][A-Za-z0-9_]*$` 白名单校验并加方言引号，值全部走参数绑定（防 SQL 注入）。插入前用数据库真实列信息（`information_schema` / `PRAGMA table_info`）过滤字段，避免多余键报错。
- **SQLite DDL 风格**：与框架官方 `_ini/sqlite/taybct.db` 保持一致（`integer(64)`、`text(n)`、时间列 `text(6)`、不写 `COMMENT ON`）。

## 5. 结果判读与排障

检查 `gen_backend.py` 输出的 `dbPrepare` 与 `dbConfig`：
- `dbConfig.dsName` / `dbType` / `database` / `sqlitePath`：确认表到底建在了哪个库（交付总结中告诉用户）。
- `dbPrepare.tablesCreated` / `tablesExisting`：新建表与已存在表清单。
- `dbPrepare.seedInserted`：每张表实际插入的测试数据条数。
- `dbPrepare.seedSkipped`：因非空保护跳过的表及原因（若用户想重新填充演示数据，征得同意后加 `--force-seed`）。
- `dbPrepare.errors`：非空则脚本整体 `ok=false`、退出码非 0。常见原因：
  - `connection refused` → 对应数据库服务未启动（Docker 容器未启动）或配置端口与实际不符（用 `--port` 覆盖或检查 `.taybct/ports.json`）。
  - SM4 解密失败 → 当前模块与 `sm4.key` 不匹配，传 `--sm4-key <路径>` 或 `--password` 显式指定。
  - MySQL 缺 `pymysql` → 按提示 `python -m pip install pymysql` 安装后重试。
  - 表已存在但列结构不同（后续需求改了字段）→ `prepare_database.py` 不会改已有列；请按 `references/schema-evolution.md` 用 `migrate_schema.py` 对比最新 `spec.json` 与库结构，安全增量 `ALTER TABLE`、刷写存量数据并生成迁移/回滚 SQL，随后重生成/合并业务代码。
