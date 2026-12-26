# 升级迁移与冲突处理手册

在跨版本线升级、缺少 git tag、三方合并出现冲突或需要回滚时阅读本文件。

## 1. 跨版本线升级（如 3.4.x → 3.5.x）：taybct.py upgrade 不支持时的处理

`plan_upgrade` 会拒绝 `major.minor` 不同的升级。当路线已经通过 git tag 合并或 `three_way_apply.py` 把模板差异合入工作区后，按以下清单手工校准版本元数据：

1. 根 `pom.xml`：
   - `<spring-taybct-tools.version>` 改为目标版本 `<x.y.z>`。
   - **对照新版根 pom 结构**：如 3.5.7 把第三方依赖版本收归 `spring-taybct-tools-dependencies` BOM，根 pom `<properties>` 不再保留第三方依赖版本属性，`<dependencyManagement>` 引入 BOM。若用户的根 pom 因冲突保留了旧结构，以新版根 pom 的框架结构为准，叠加用户自研模块自己的依赖声明。
2. `gradle.properties`：改 `taybct-project.spring-taybct-tools.version=<x.y.z>`；Gradle 插件 / Spring Boot 属性名与值对照新版 `gradle.properties`。
3. `spec/framework-spec.json`：`framework.version`、`distribution`（`bom` / `archetype` 版本）与 `baseline`（以目标版 `spec/framework-spec.json` 为准，可用 `release_meta.py` 返回的 `targetBaseline` 对照）。
4. `spec/compatibility-matrix.yaml`：直接用目标版本参照工程（B 或 tag 快照）里的同名文件覆盖（该文件是框架兼容矩阵，用户一般不应有业务定制；覆盖前确认 git diff 只是版本/矩阵变化）。
5. `spec/changelog.json`：确保包含目标版本条目（可用 `release_meta.py --save-changelog` 生成），并把 `current` 更新为目标版本（或执行目标新版 `taybct.py` 中可用的 `upgrade` 逻辑前确认其不会回写错误字段——跨线时跳过 `taybct.py upgrade` 直接手工改更可控）。
6. 跑 `python check-version-sync.py` 确认 pom 与 gradle 版本一致。

> 跨线升级涉及中间件大版本变化（如 PostgreSQL / Nacos / JDK / Spring Boot 跨代）时，先读取目标版本 `changelog.json` 的 `middleware` 字段与 `spec/compatibility-matrix.yaml`，把中间件升级风险单独列给用户确认，不自动升级用户 Docker 镜像或容器数据卷。

## 2. 从本地框架仓库导出 tag 纯净快照（不动用户仓库工作区）

适用场景：
- git 模式远端缺目标 tag，但本地框架仓有 tag 或分支对象；
- archetype 模式 Maven Central 缺旧版 archetype，需要用本地仓库的 `<旧tag>` 导出目录充当参照 A（注意：本地 git tag 源码根 groupId 为 `io.github.taybct`，与用户自定义 groupId 的 archetype 项目包名不同！**这种情况下不能直接把 git tag 源码当 archetype 三方合并的 A/B**——会导致 Java 包路径与 package 名对不上。只在「干净新项目迁移」或「git 来源项目」之间使用 tag 快照；archetype 三方合并仍优先用同坐标 archetype 生成物）。

导出命令（纯 Python 解压 zip，跨平台不依赖 tar 命令）：

```bash
git -C <框架仓库路径> archive --format=zip -o <临时目录>/ref-<tag>.zip <tag>
python -c "import zipfile; zipfile.ZipFile(r'<临时目录>/ref-<tag>.zip').extractall(r'<临时目录>/ref-<tag>')"
```

然后把 `<临时目录>/ref-<tag>` 作为参照目录使用。用完只删该临时目录，不影响框架仓库本身。

## 3. 三方合并冲突处理细则

`three_way_apply.py` 使用 `git merge-file -p`（标准 diff3 文本合并，无 `git checkout --ours` 语义）。

### 3.1 merge-conflict（文件含 `<<<<<<<` 标记）
标记格式：
```
<<<<<<< project
（用户项目当前版本的内容）
=======
（框架新版模板的内容）
>>>>>>> template
```
- 处理原则：**把两部分整合成一份正确代码后，连 `<<<<<<<` / `=======` / `>>>>>>>` 三行一起删掉**。
- 业务代码/业务逻辑：优先保留 `project` 侧，把 `template` 侧的新增 API 调用、兼容写法或新字段合并进去。
- 框架配置（如 Spring 配置前缀、扫描包、BOM 属性）：优先跟随新版模板，同时保留用户自定义的配置值（端口、应用名、业务参数）。
- **严禁**用 `git checkout --ours <file>` 或 `git checkout --theirs <file>` 处理这些文件：会把同一文件里已经自动合并成功的其他段落也一起冲掉。
- 修改后用 Grep 搜索 `^<<<<<<< |^>>>>>>> `（glob 排除 `.taybct` 与临时备份目录），确认清零。

### 3.2 add-conflict（框架新增文件 vs 用户已有同名文件）
- 项目原文件保持不变；框架新版文件完整副本在 `sidecarRoot`（`<项目>/.taybct/upgrade-report/sidecar/<相对路径>`）。
- 若是 Java 类/配置文件：阅读两边内容，把框架新增的字段/方法/配置合并进项目文件后，删除 sidecar 临时副本（`.taybct` 在 gitignore 中，不删也不污染 git）。
- 若只是模板示例类而用户恰好同路径写了自己的类：保留用户文件，向用户报告已跳过。

### 3.3 delete-conflict（框架删除文件 vs 用户改过该文件）
- 脚本没有删除该文件。结合新版框架是否还引用它判断：
  - 如旧配置入口改名（典型：3.5.6 → 3.5.7 的 `bootstrap.yml → application.yml`）：新版模板删除了 `bootstrap.yml`，同时 `add` 出了**只含模板默认内容的新 `application.yml`**。若用户改过 `bootstrap.yml`，它会变成 `delete-conflict` 保留在原地（用户改 `bootstrap.yml` 未改时则 `delete` 直接删掉，但用户的自定义配置也会随删除丢失！）。**因此每次遇到 `delete` 或 `delete-conflict` 且同名新配置（如 `application.yml`）被新增/更新时，必须先检查旧文件内容：把用户在旧文件里的自定义 key（业务配置、自定义 profile、改过的非模板默认值）合并到新 `application.yml`，确认无遗漏后，再向用户确认删除旧 `bootstrap.yml`，并清理 `target/classes/` 下旧编译产物。** 切勿留着两个文件并存导致配置加载歧义。
  - 如用户自研脚本/自定义文件只是恰好位于模板路径：建议保留并移入用户自己的目录（征得用户同意）。

### 3.4 binary-conflict（双方都改的二进制/压缩包）
- 典型为 `_ini/nacos/nacos-config.zip`、图片等。项目原文件未动，新版在 `sidecarRoot`。
- `nacos-config.zip` 不需要手工合并二进制：直接在第 6 节按 `migration_diff.py` 输出的逐项配置 diff 对运行中的 Nacos 做合并即可。合并完成后如需让 `_ini/nacos/nacos-config.zip` 与线上最新状态保持一致，可在用户确认后用框架仓导出脚本或重新导出的 zip 替换，但默认不动用户本地 zip。

## 4. 回滚方案

按执行阶段选择最小影响的回滚方式：

| 场景 | 回滚方法 |
|---|---|
| 合并后验证不通过，改动尚未 commit，且已在升级分支 | 先 `git merge --abort`（仅当 merge 仍处于未完成的 MERGING 状态；若冲突已 `git add` 完但未 commit 且想直接丢弃：`git reset --hard ORIG_HEAD` —— **执行前必须征得用户同意并确认 `ORIG_HEAD` 是合并前提交**）；若不想用 `reset --hard`，稳妥做法：告知用户后切回原分支（`git checkout <原分支>`）并保留升级分支现场供排查，升级分支后续由用户决定是否删除。 |
| `three_way_apply` 写坏的个别文件 | 从 `out["backupDir"]`（`.taybct/backup/upgrader-<时间戳>/`）按相对路径复制回原位置；新增的文件（原备份目录中不存在对应文件）按需删除。 |
| `taybct.py upgrade` 写坏的版本元数据 | 用其自身 `.taybct/backup/upgrade-...` 目录覆盖回 `pom.xml`、`gradle.properties`、`spec/`。 |
| Nacos 某配置发布错 | 用 `apply_confirmed.py nacos-publish` 的 `liveBackupFile`（`.taybct/backup/nacos-live-.../`）作为 `--content-file` 再发布一次（同样加 `--yes`）。 |
| SQLite SQL 迁移出错 | 脚本内部失败已自动 rollback；若事后发现逻辑错误，停止后端后用 `.taybct/backup/db-sqlite-.../taybct.db` 备份覆盖原 db 文件（覆盖前确认后端已停止）。 |
| PostgreSQL 增量 SQL 出错 | 增量 SQL 在 `psql ON_ERROR_STOP=1` 下遇错即停，但未显式包事务的语句可能已部分生效；执行前提醒用户自行 `pg_dump` 备份关键表，出问题时按事先备份恢复。 |
| 无 `.git` 且用户拒绝了 `--init-git` | 只能依靠 `.taybct/backup/upgrader-<时间戳>` 文件级备份逐项恢复，新增文件需手工移除——这也是强烈建议 `--init-git` 的原因。 |
