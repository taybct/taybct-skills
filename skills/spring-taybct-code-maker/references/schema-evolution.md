# 后续需求变更：同步修改表结构、数据与业务代码规范

当用户已经用 `spring-taybct-code-maker` 生成过一轮功能后，继续提出变更需求（例如“图书表加一个出版社字段”“ISBN 改成货号编码，字段名改成 code”“单价精度改成 12,4”“把下架状态 2 的历史数据统一改成停售 3”“删掉旧备注字段”“按新版需求文档再改一版”），**严禁手工绕过脚本直接 DROP 表或删表重建**。

本规范与 `scripts/migrate_schema.py` 配套，保证：**表结构代码（SQL）、数据库真实结构、存量数据、测试数据、后端/前端业务代码五者同步演进，且已有业务数据与手工业务逻辑不丢失。**

## 1. 变更闭环总流程（七步缺一不可）

1. **合并新旧需求**：把最新需求（用户文字补充 / 新上传的 Word/Excel/PDF/原型图）与上一轮的 `spec.json`、`requirement-summary.md` 合并，更新工作目录下的 `spec.json`（**保持写全该功能涉及的完整表字段清单，而不是只写新增字段**）、`seed.json` 与 `requirement-summary.md`（新增/修订 R 编号规则，保留旧编号继续跟踪）。
2. **Git 分支检查**：按 `business-customization.md` 第 3 节确认后端与前端仓库都在功能分支上（若当前在主干/基线分支，先新建 `feat/...` 分支再改；若延续上一轮同一功能且已在 `feat/...` 分支，直接继续并告知用户分支名）。
3. **dry-run 只读预览（必做，不加 `--apply`）**：
   - 运行 `migrate_schema.py`（默认 dry-run）。脚本只读连接后端 `primary` 数据源（含 `ENC(...)` 自动解密），对比 `spec.json` 与数据库真实列结构，输出迁移计划与预览 SQL（写到缓存目录 `<work-dir>/migration-preview/`，**不改数据库、不污染项目 `sql/` 目录**）。
   - 用 `Read` 读预览 SQL，核对新增列、改名、类型变化、回填值、`data-rules` 影响行数、`riskyChangesSkipped` 和 `extraColumnsKept`。
   - 若涉及**删列**（`--drop-columns`）、**缩容/跨类型变更**（`--allow-type-change`）、`DELETE` 规则或核心业务口径不可逆改写，先用 `AskUserQuestion` 把变更项与影响行数展示给用户确认；安全的新增列/扩长/注释调整简要告知即可继续。
4. **`--apply` 执行表结构与数据迁移**：
   - 用户确认（或在无高风险操作前提下完成预览）后加 `--apply` 执行。
   - 执行成功的 SQL 与尽力生成的回滚 SQL 正式写入后端项目：
     - `<后端根>/sql/business/migrations/V<时间戳>__<名称>.sql`
     - `<后端根>/sql/business/migrations/V<时间戳>__<名称>_rollback.sql`
   - 删列/改类型前自动建整表备份 `<tbl>_bak_<时间戳>`（SQLite 重建则把旧表改名为 `<tbl>_old_<时间戳>` 保留）。**不要擅自删除这些备份表**；交付时告知备份表名，清理时间由用户决定。
5. **同步生成/更新数据库表代码与后端 CRUD 代码**：
   - 若只需同步少量字段且自定义代码多：推荐让 `gen_backend.py` 基于更新后的 `spec.json` 重生成到 `--dry-run` 或工作目录，再由 AI 用 diff 把新增/变更字段同步进现有 `domain/DTO/VO/XML`；或者直接重跑 `gen_backend.py --overwrite`（脚本会**自动把原有同名文件备份到 `<work-dir>/backup/<时间戳>/`**，并输出 `projectSqlFile` 覆盖前备份到 `sql-backup/`），然后用 `diff` 对照 `backupDir` 把阶段 4 写过的业务方法、校验和自定义接口合并回去！
   - 后端重生成命令参考（与首次一致，追加 `--overwrite` 且确认数据库已迁移完成）：
     ```bash
     MSYS_NO_PATHCONV=1 python <skill>/scripts/gen_backend.py \
       --project-root <后端根> --scaffold <cloud|single> --module <模块路径> \
       --spec <最新 spec.json> --apply-ddl --seed --seed-file <最新 seed.json> \
       --sql-dir <后端根>/sql/business --sql-name <功能名> \
       --overwrite --verify --json
     ```
     > 注意：`--apply-ddl` 对已有表只做 `CREATE TABLE IF NOT EXISTS`（不会改已有列），**列结构变更必须已先由 `migrate_schema.py` 完成**；`--seed` 对非空表默认跳过，因此不会把已有测试数据重复灌一遍。
6. **同步前端代码与类型**：
   - 用最新 `model.json`（`migrate_schema.py` 输出的 `modelJson` 或后端重生成产出的 `modelJson`）重跑 `gen_frontend.py --overwrite`（同样会自动备份原有前端文件到 `backupDir`），再把备份目录里阶段 4 定制过的查询条件、按钮、交互逻辑用 diff 合并回新生成文件；若原型图新增了查询项/按钮/列，在此一并补齐 `types.d.ts`、`api.ts`、`index.vue`、编辑表单。
7. **同步菜单与接口访问权限（若新增/变更了 Controller 接口）**：
   - 用合并后的最新 `Controller.java` 重跑 `menu_sql.py`（带 `--controller`、`--scaffold`、正确的 `--url-prefix` 与 `--role-ids`），更新项目 `sql/business/<名称>_menu.sql`；只在原菜单上追加个别接口可用 `--perms-only --no-default-crud --extra-perms ...`。经用户同意后 `--apply` 写库并调用 `/system/v1/rolePerm/iniConfig` 刷新 Redis 权限缓存（详见 `references/menu-and-permission.md`）。
8. **编译验证 → 重启服务 → 接口/页面实测 → 交付对照**：
   - 后端模块编译通过、前端类型检查通过、按规则重启 `restart_services.py`、浏览器刷新/打开目标页实测列表与新字段正常（无 500/表不存在/字段不存在/未授权 403 报错）。
   - 交付时列出：迁移脚本路径、执行的 DDL/DML 摘要与影响行数、保留未删的多余列、跳过的风险变更（如有）、备份表名、接口权限同步与角色授权结果、代码合并位置与 R 编号规则对照。

## 2. `spec.json` 在演进中支持的扩展字段

在首次支持的 `name/type/length/nullable/remark` 之上，增量迁移还识别：

```json
{
  "tables": [
    {
      "tableName": "t_book",
      "remark": "图书信息",
      "indexes": [
        {"name": "idx_book_publisher", "columns": ["publisher"], "unique": false},
        "uk_book_isbn_code(isbn_code)"
      ],
      "fields": [
        {"name": "title", "type": "string", "length": 256, "remark": "图书标题", "nullable": false},
        {"name": "isbnCode", "renamedFrom": "isbn", "type": "string", "length": 32, "remark": "ISBN编码"},
        {"name": "price", "type": "decimal", "precision": 12, "scale": 4, "remark": "销售单价"},
        {"name": "publisher", "type": "string", "length": 64, "remark": "出版社", "nullable": false, "defaultValue": "未填写出版社"}
      ]
    }
  ]
}
```

- `renamedFrom`（或 `oldName`）：**字段改名唯一推荐方式**。值为数据库当前旧列名（下划线或驼峰均可自动转下划线）。脚本执行 `RENAME COLUMN`（MySQL 为 `CHANGE COLUMN`）完整保留存量数据，同时把 `model.json` 与 Java `fieldName` 改为新名。
  - 严禁“先从 spec 删掉旧字段再新增一个相似新字段”来表达改名——那会被当成“新加列 + 多余旧列”，数据会丢！
  - 只有在用户明确说“废弃旧字段、重新加一个无关的新字段”时才不填 `renamedFrom`。
- `defaultValue`：新增 NOT NULL 列或列改为 NOT NULL 时用来回填存量行的默认值（不填时脚本按字段类型/枚举首个值兜底）。
- `precision` / `scale`：`decimal` 类型的精度与小数位（默认 `18,2`）。`length` 不用于 decimal。
- `indexes`：表级索引列表，支持对象或简写字符串；增量迁移只增不删索引（`IF NOT EXISTS` 幂等）。

## 3. `migrate_schema.py` 参数与安全策略速查

| 参数 | 作用与默认安全策略 |
|---|---|
| `--spec` | 最新完整表结构 JSON（必填；建议写全本功能所有目标表字段） |
| `--project-root` / `--module` / `--scaffold` | 后端项目根 / 目标业务模块目录 / `cloud` 或 `single` |
| `--ds` / `--sqlite-path` / `--sm4-key` / `--host` 等 | 覆盖数据源节点 / SQLite 文件 / 密钥或连接参数（默认自动读后端 primary 配置） |
| 默认（不加 `--apply`） | **dry-run 只读预览**：连接数据库只做 SELECT/元数据查询算 diff，预览 SQL 写到 `<work-dir>/migration-preview/`，不改库也不写项目目录 |
| `--apply` | 实际执行迁移，并把正向 SQL + 回滚 SQL 写入 `<sql-dir>/migrations/`（默认 `<项目根>/sql/business/migrations/`） |
| `--drop-columns` | 默认**绝不删任何列**（多余列只记入 `extraColumnsKept`）。显式传 `t_book.remark` 或 `all` 才删除，且删前自动建备份表。必须先经用户确认 |
| `--allow-type-change` | 允许缩长（如 varchar 256→64）或跨类型家族变更（如 varchar→int）。默认跳过并记入 `riskyChangesSkipped`（其余安全变更正常执行，重建表时被跳过的列仍保留原定义）。必须先经用户确认 |
| `--data-rules <文件>` | 存量业务数据刷写规则 JSON（见第 4 节）。在表结构迁移与种子同步完成后执行 |
| `--seed-file` + `--sync-seed` | 把 `seed.json` 中的示例行按业务键 upsert 到已存在表（更新给出的字段、插入新业务键行，**不删除表中其它记录**）。**只处理 seed.json 写出的行，不自动凑数** |
| `--seed-keys` | 指定匹配业务键，如 `"t_book:isbn_code,t_goods:sku"`（支持驼峰自动转下划线；默认自动识别 `id/code/isbn/sku`） |
| `--sql-dir` / `--name` | 项目 SQL 根目录（默认 `<后端根>/sql/business`）/ 迁移文件命名标识（英文/拼音下划线，如 `book-publisher` 或 `book_publisher`） |
| `--model-out` | 迁移后 `model.json` 输出路径（默认写到缓存 `work-dir/model-after-migrate.json`） |

## 4. `data-rules.json`（存量数据刷写）编写规范

当后续需求修改了枚举口径、字段含义或计算公式时，单靠改列结构不够，必须用 `data-rules.json` 同步刷历史数据：

```json
{
  "rules": [
    {
      "table": "t_book",
      "comment": "旧状态2(已下架)统一迁移为新状态3(已绝版)",
      "set": {"status": 3},
      "where": "status = 2"
    },
    {
      "table": "t_book",
      "comment": "新加的出版社字段若为空则按分类名补齐（使用 setSql 支持引用其它列）",
      "setSql": {"publisher": "category_name"},
      "where": "publisher IS NULL OR publisher = ''"
    },
    {
      "table": "t_book",
      "comment": "纯 SQL 刷写（仅限 UPDATE / INSERT）",
      "sql": "UPDATE t_book SET price = ROUND(price * 1.1, 2) WHERE status = 1",
      "rollback": "UPDATE t_book SET price = ROUND(price / 1.1, 2) WHERE status = 1"
    }
  ]
}
```

规则约束：
- 推荐用 `table` + `set`（字典值自动转 SQL 字面量并转义单引号）+ `where`（SQL 条件，默认 `1=1`）+ 可选 `rollback`（回滚 SQL，建议写）。
- `setSql` 的值是原样拼进 SQL 右侧的表达式（如引用另一列 `category_name` 或数据库函数），字段名有白名单校验，`where` 禁止分号多语句。
- 原始 `sql` 只放行 `UPDATE`/`INSERT`（`DELETE` 必须额外加 `"allowDelete": true` 并经用户明确确认）；**严禁**在 `data-rules` 中写 `DROP/TRUNCATE/ALTER/RENAME`。
- dry-run 时 `where` 规则会用 `SELECT COUNT(*)` 估算影响行数展示给用户；`--apply` 时 PG 用 CTE 精确统计受影响行数，SQLite/MySQL 用游标 `rowcount`。
- 执行顺序：**表结构 DDL → 新建表种子 → 已有表 `--sync-seed` → `data-rules`**。因此希望 `data-rules` 对最新状态做统一清洗时把规则放在 `data-rules.json` 末尾即可覆盖同字段。

## 5. 不同数据库的方言行为说明（排障参考）

- **PostgreSQL**（`pg8000.native` 自动提交）：
  - 改类型自动附 `USING "col"::<type>`；删列与改类型前自动建 `<tbl>_bak_<时间戳>` 备份表。
  - `data-rules` 原始 `sql` 若不含 `RETURNING`，自动包成 `WITH _aff AS (<sql> RETURNING 1) SELECT COUNT(*) FROM _aff` 统计行数。
- **SQLite**（`sqlite3` 标准库）：
  - 新增 `NOT NULL` 列自带非空 `DEFAULT` 直接 `ADD COLUMN`；改列类型、去掉必填约束或授权删列走**安全表重建**：建新临时表 → 拷贝数据（新必填列用 `COALESCE` 回填）→ 原表改名 `<tbl>_old_<时间戳>` 保留 → 新表改回原名并重建索引。
  - 被 `--drop-columns` 跳过的列、或未被 `spec.json` 收录且未授权删除的多余列，在重建时**都会保留**，数据不丢。
- **MySQL**（需 `pymysql`）：
  - 改名用 `CHANGE COLUMN 旧名 新名 <完整列类型>`；改可空用完整列定义 `MODIFY COLUMN`（避免丢失类型/注释）；不支持 `CREATE INDEX IF NOT EXISTS`，已存在的同名索引由执行器自动跳过（errno 1061）。
