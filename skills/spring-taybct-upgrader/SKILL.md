---
name: spring-taybct-upgrader
description: 升级/更新已有的 spring-taybct cloud（微服务）或 single（单体）项目到新的框架版本。覆盖两种来源：git 克隆获取源码的项目（含 origin 已改为业务仓库、tag detached HEAD 场景）与 Maven archetype 生成的项目（含生成后自行 git init 的项目）。支持同版本线升级与半自动跨线升级，提供「git 上游 tag 合并」「双版本 archetype 同坐标三方合并（3-way merge，业务零搬运）」「生成新版干净项目迁移业务」三种路线；补齐框架自带 taybct.py upgrade 管不到的模板工程文件（taybct.py、docker-compose.yml、_ini、pom 结构、bootstrap.yml 改名等），并输出 SQL 与 Nacos 差异清单经用户确认后执行、完成 init/run/verify 闭环验证。另支持可选的前端底座同步升级：先询问用户是否更新前端，选择更新后先自动判断底座类型（判断不了再询问 gx-web-monorepo-template 还是 vue-pure-admin），结合仓库 Gitee Release、tag 与分支最新提交状态判断升级目标并合并验证。当用户说“升级 taybct 项目”“cloud/single 升到 3.5.x”“taybct 框架版本更新”“spring-taybct-upgrader”“archetype 项目怎么升级框架”“合并 spring-taybct 新版框架”“同步升级前端底座”“升级 gx-web / vue-pure-admin 底座”时使用。不适用于新建项目（用 spring-taybct-init）、框架本体发版（用 spring-taybct-release）。
agent_created: true
---

# Spring-Taybct 升级（cloud / single）

升级已存在的 `spring-taybct` `cloud` 或 `single` 业务项目。核心原则：**用框架原生的三方合并能力把「模板演进」合进项目，而不是手工搬业务代码；`taybct.py upgrade` 只负责最后的版本元数据校准。**

## 0. 先认清边界（必读）

框架自带的 `python taybct.py upgrade --to <x.y.z>`（见 `spec/framework-spec.json` 的 `upgrade` 节）只做以下事情：
- 改根 `pom.xml` 的 `spring-taybct-tools.version` 与 `gradle.properties` 的 `taybct-project.spring-taybct-tools.version`。
- 改 `spec/framework-spec.json`、`spec/compatibility-matrix.yaml`、`spec/changelog.json` 的版本字段，备份到 `.taybct/backup/` 并跑 `check-version-sync.py`。
- 打印区间内的 `migrations` / `manualConfirm`（**只打印，不执行**）。

它**不做**：更新 `taybct.py`、`docker-compose.yml`、`_ini/`（SQL、Nacos zip、logstash）、门禁脚本、Java 骨架、`bootstrap.yml → application.yml` 等结构调整、根 pom 结构演进（如 3.5.7 依赖收归 BOM 管理）；不支持跨版本线（`major.minor` 不同直接报错）；本地 `changelog.json` 缺目标条目时只警告不同步。

本技能的职责就是把上述缺口补齐。

## 1. 红线（优先级高于流程效率）

1. **分支隔离先行**：修改任何项目文件前必须新建本地升级分支（默认 `chore/upgrade-taybct-<from>-to-<to>`）。严禁直接在 `main` / `master` / `cloud` / `single` / `dev` / `develop` 上写代码。升级前工作区有未提交变更时先让用户决定提交或 stash；git 模式按规约先合并用户远端基线最新代码（`--sync-remote`）再建升级分支。无 `.git` 的项目默认建议 `prepare_branch.py --init-git` 建基线 commit，用户拒绝时明确告知只能靠 `.taybct/backup` 回滚。
2. **默认只读，先演后做**：所有脚本不带 `--yes` 都是 dry-run / 只读。先运行 dry-run 或只读探测，把计划简要展示给用户，征得同意后再加 `--yes`。
3. **不擅自提交收尾、推送与合并主干**：不 push、不合并回原分支、不删分支、不擅自执行 `reset --hard`。git tag 合并与三方合并产生的改动保持未提交状态，验证通过后把「是否 commit / 合并回业务分支 / push」交给用户决定。
4. **保护密钥与加密配置**：绝不覆盖 `jwt.jks` / `rsa.jks` / `sm2.jks` / `sm3.key` / `sm4.key` 与用户已改过的 `ENC(...)` 密文配置。绝不擅自执行 `taybct.py keys rotate`（会把 `sys_user` 全部密码重置为默认密码）；非用户明确要求本机调试，不给 `init` 加 `--keep-keys`。绝不直接覆盖 `*.db` SQLite 数据库文件（表结构变更一律走增量 SQL）。
5. **DB 与 Nacos 先出清单、确认后执行**：先用 `migration_diff.py` 生成差异清单（写入 `.taybct/upgrade-report/`）。SQL 只执行摘出的**增量 DDL**（严禁把 `_ini/pgsql/taybct.sql` 全量往已初始化的库重灌）。Nacos **严禁整包重导覆盖线上配置**：必须先用 `nacos-get` 拉线上当前内容，套用模板 diff 后展示给用户确认，再用 `nacos-publish` 单项发布。
6. **breaking / 跨线 / 降级先停**：区间含 `breaking=true`、降级或跨版本线（如 `3.4.x → 3.5.x`）时，向用户完整展示迁移项与风险，得到明确确认才继续；`--force` 参数只在用户确认后使用。
7. **如实报告验证结果**：`doctor` / 编译 / `run` / `verify` 必须真实执行并报告实际结果；失败就说明失败阶段与原因，不把未跑通的步骤说成成功。
8. **不扰乱用户本地框架仓库**：如果需要本地框架仓库的 tag 内容，用 `git archive` 导出快照（见 `references/migration-playbook.md`），不要在用户的框架仓库里 `git checkout` 切来切去。前端底座的本地缓存 bare 仓库也只放在系统临时目录，不在用户仓库里乱切分支。
9. **前端底座升级先问用户、类型不明再二选一**：后端升级确认阶段必须询问「是否同步更新升级前端底座」。用户选「更新」后先自动判断底座类型；只有判断不了（`detectedType="unknown"`）才询问用户是 `gx-web-monorepo-template` 还是 `vue-pure-admin`，绝不凭猜测选更新源。目标版本/ref 同样要展示 Release 与分支状态依据后由用户确认。
10. **前端底座合并红线**：前端目录同样先建本地分支再改、不擅自 commit/push/合回原分支。绝不直接修改用户非 git 目录却不留备份（备份在 `.taybct/backup/` 或先 `--init-git` 建基线）；绝不覆盖 `.env.*.local`；解决 `.env` / `.npmrc` 冲突必须保留用户后端接口地址、代理端口与私有 registry token；`pnpm-lock.yaml` 等 lockfile **绝不保留 `<<<<<<<` 冲突标记**（冲突时取上游版并靠 install 重生成）；`vue-pure-admin` 升级默认只选 `taybct-*` tag / Gitee Release 或经分析的 taybct 适配分支，不擅自拿上游官方 `v*` tag 覆盖 taybct 适配代码。

## 2. 脚本速查

`<skill>` 指本技能目录（`~/.workbuddy/skills/spring-taybct-upgrader`），`python` 为 Python 3.9+ 命令。

| 脚本 | 作用 | 默认行为 |
|---|---|---|
| `scripts/inspect_project.py --dir <项目>` | 识别 scaffold、来源模式（`git` / `archetype` / `ambiguous-git`）、当前版本、坐标与 package 候选、git 分支/脏文件/远端 | 只读，输出 JSON |
| `scripts/release_meta.py --project <cloud\|single> [--from V --to V] [--dir P] [--save-changelog F]` | 查 git tag 与 Maven Central archetype 可选版本；判同线/跨线；从 Gitee tag raw 或本地 tag 拉目标版 `changelog.json` 并合并区间迁移项 | 只读；仅 `--save-changelog` 写指定临时文件 |
| `scripts/prepare_branch.py --dir P --to V --mode <git-tag\|work> ...` | 建本地升级分支、按需 `git init`+基线提交（`--init-git`）、合并用户远端基线（`--sync-remote`）、配 upstream 并 fetch tags、可选 `--merge-tag` | dry-run；`--yes` 执行 |
| `scripts/generate_pair.py --to V [--from V] ...` | 按用户项目相同 `groupId/artifactId/version/package` 生成新版 B（与旧版 A）参照工程 | dry-run；`--yes` 调 Maven 生成到临时目录 |
| `scripts/three_way_apply.py --project-dir P --old-dir A --new-dir B [--preset backend\|frontend]` | 三方合并 A→B 模板差异到 P（密钥与 `.db` 保护；`--preset frontend` 时保留源码 `build/` 目录、lockfile 取上游版不产生冲突标记、保护 `.env.*.local`） | dry-run；`--yes` 写盘，有冲突退出码为 2 |
| `scripts/migration_diff.py --dir P --old-dir A --new-dir B --from V --to V` | 生成 SQL 文件 diff、`nacos-config.zip` 逐项 diff、区间迁移清单与 `SUMMARY.md` | 只分析模板，报告写到 `<P>/.taybct/upgrade-report/` |
| `scripts/apply_confirmed.py <nacos-get\|nacos-publish\|sql>` | 拉取线上 Nacos 配置（只读）/ 经确认发布单项 Nacos 配置（自动备份线上旧值+复核）/ 执行确认过的增量 SQL（sqlite 自动备份库文件） | 除 `nacos-get` 外默认 dry-run，`--yes` 才写外部系统 |
| `scripts/inspect_frontend_base.py --dir <前端或后端目录>` | 只读识别前端底座类型（`gx-web-monorepo-template` / `vue-pure-admin` / `unknown`），返回打分依据、`.template-origin`、git 状态、Node/pnpm 版本；无 `package.json` 时列出子目录候选 | 只读，输出 JSON |
| `scripts/frontend_release.py --type <类型> [--dir <前端目录>]` | 拉取上游 Gitee Releases、git tags 与关键分支状态，算分支领先/落后与提交日期，过滤 `v*` 上游原版 tag；自动推断基线（含 blob 哈希相似度匹配）并汇总基线到目标的提交数与 `breakingCommits` | 只读（缓存在系统临时目录），输出 JSON；私有库需 token 时返回 `needToken=true` |
| `scripts/upgrade_frontend.py --dir <前端> --type <类型> --target <tag/分支/commit>` | 执行前端升级：自动选择 git-merge（有共同祖先）或快照三方合并（无 git / squash 历史）；建 `chore/upgrade-frontend-*` 分支、支持 `--sync-remote` / `--init-git`；lockfile 与 `.template-origin` 自动维护；可选 `--install` / `--build` 验证 | dry-run；`--yes` 写盘，代码冲突退出码 2，安装/构建未过退出码 4 |

> `scripts/fe_common.py` 与 `scripts/upg_common.py` 为内部共享模块，不单独调用。

## 3. 阶段 0：诊断与交互确认

1. 运行只读诊断与版本列表：
   ```bash
   python <skill>/scripts/inspect_project.py --dir <项目目录>
   python <skill>/scripts/release_meta.py --project <cloud|single> --dir <项目目录> --from <当前版本> --to latest
   ```
2. 查看 `originMode`：
   - `git`：git 克隆来源（有框架远端或带框架 tag 历史）→ 推荐路线 A（git tag 合并）。
   - `archetype`：无 `.git` 或 archetype 生成后自行 `git init` 的项目 → 路线 B（三方合并或干净新项目迁移）。
   - `ambiguous-git`：有 `.git`、无框架远端、且根 `groupId` 为 `io.github.taybct`（可能是克隆后改了 `origin` 的，也可能是改了 `groupId` 的 archetype 项目）→ **用提问工具让用户确认真实来源**，据此选路线 A 或 B。
3. 用 `AskUserQuestion` 与用户确认（已明确给出的直接采用）：
   - **目标版本**：默认最新（取 `release_meta.py` 的 `latestOverall` / 对应来源最新版本），列出近几个可选版本。若所选来源无该版本（git tag 缺失但 archetype 有），如实告知并允许换用 archetype 三方合并路线。
   - **升级路线**（archetype 来源必问；git 来源若缺目标 tag 也提供）：
     - `双版本 archetype 三方合并（推荐）`：原地合并模板差异，业务零搬运，保留密钥与本地配置。
     - `生成新版干净项目迁移业务`：在旁侧新目录生成目标版干净工程，迁移用户业务代码与定制配置（默认保留旧目录不动，适合原工程改动少或想彻底换干净工程的）。
     - git 来源也可选 `上游 tag 合并（推荐）`。
   - **当前运行数据库**：SQLite（默认 `_ini/sqlite/taybct.db`）还是 PostgreSQL（容器内 `taybct-<scaffold>-postgres` 或外部库）——决定 SQL 迁移目标。
   - **是否同步更新升级前端底座**：明确问用户本次后端升级要不要一并更新前端底座（选项建议：`暂不升级前端` / `同步升级前端底座`；若用户一开始已明确表达只升后端或要一起升前端，直接采用不重复问）。若用户选择更新，按 **§8 前端底座同步升级** 流程继续（可与后端路线先后执行，建议先把后端升级分支代码整理到无冲突或已定方案后再做前端，避免两边未提交改动交叉干扰）。
   - **未提交改动 / 基线同步**：工作区脏时让用户选「先提交 / stash 后继续 / 明确携带未提交改动（`--allow-dirty`）」；询问是否先合并当前分支远端最新代码（`--sync-remote`）。
   - **跨线确认**：若 `sameLine=false`（如 `3.4.x → 3.5.x`），明确告知 `taybct.py upgrade` 不支持跨线，本次走半自动模板合并 + 手工校准版本属性，询问是否继续。
4. 提醒用户升级前备份业务数据库（尤其 PostgreSQL 中的业务数据），确认本机已具备 JDK 21、Maven（archetype 生成必须）与 Git；不主动替用户安装环境。

## 4. 路线 A：Git 上游 tag 合并（git 来源首选）

1. **预演分支与合并计划**（不带 `--yes` 先看 JSON），展示给用户确认后执行：
   ```bash
   python <skill>/scripts/prepare_branch.py --dir <项目> --project <cloud|single> --mode git-tag \
     --from <当前版本> --to <目标版本> --sync-remote --merge-tag --json
   # 用户确认后追加 --yes
   ```
   - 脚本会自动识别已有框架 remote 或添加 `upstream`（`https://gitee.com/taybct/spring-taybct-<id>.git`），`fetch --tags` 并校验 tag `<目标版本>` 存在，建 `chore/upgrade-taybct-...` 分支后执行 `git merge --no-ff --no-commit <tag>`（不自动 commit）。
   - 若用户远端基线合并冲突（脚本已自动 `merge --abort`）：停止并让用户先自行合并远端代码。
   - 若返回退出码 `2`（`mergeConflicts` 非空）：按 `references/migration-playbook.md` 的冲突原则解决（**保留用户业务改动、采用框架模板/构建/CLI 更新、保护密钥与 ENC 配置**），解决后 `git add` 冲突文件但**不要 commit**，继续下一步。
2. **补齐并合并 `spec/changelog.json`**（确保本地有完整目标区间迁移说明）：
   ```bash
   python <skill>/scripts/release_meta.py --project <cloud|single> --dir <项目> \
     --from <当前版本> --to <目标版本> --save-changelog <临时目录>/changelog.json
   ```
   - 检查 `changelogComplete=true` 后把该文件复制为项目 `spec/changelog.json`（git merge 已带来官方全量文件时仍可用合并结果兜底本地私有历史条目）。
   - 若 `changelogComplete=false`：提醒用户目标版 changelog 未能拉取，区间迁移说明可能不全，用目标 tag 的 Release 发布页交叉核对。
3. **执行 `taybct.py upgrade` 校准版本元数据**（同线时）：
   ```bash
   cd <项目>
   python taybct.py upgrade --to <目标版本> --dry-run
   python taybct.py upgrade --to <目标版本>   # 用户确认 breaking 后按需加 --force
   ```
   - 跨线升级 `taybct.py upgrade` 会拒绝执行，改为按 `references/migration-playbook.md` §1 手工同步 `pom.xml`、`gradle.properties` 与 `spec/` 元数据（若 git merge 已带入目标版这些文件且合并无冲突，主要核对 `spring-taybct-tools.version` 与 `check-version-sync.py`）。
4. 然后跳到第 6 节「迁移项落地」。

## 5. 路线 B：Archetype 来源升级

### B1. 双版本 archetype 三方合并（推荐）

1. **建本地升级分支**（先 dry-run，确认后 `--yes`）：
   - 已有 `.git`：`python <skill>/scripts/prepare_branch.py --dir <项目> --mode work --from <旧> --to <新> --yes --json`（脏工作区先按红线处理）。
   - 无 `.git`：征得用户同意后加 `--init-git`（自动 `git init` + 提交基线 commit 再建升级分支）。
2. **生成同坐标旧/新参照工程**（先 dry-run 核对坐标，重点核对 `package` 与用户项目实际基础包名一致，不一致时用 `--package` 显式覆盖）：
   ```bash
   python <skill>/scripts/generate_pair.py --dir <项目> --project <cloud|single> \
     --from <旧版本> --to <目标版本> --package <基础包名> --yes --json
   ```
   - 从返回 JSON 取 `oldRoot`（A）与 `newRoot`（B）与 `workDir`。
   - 若旧版本 archetype 在 Maven Central 已下架/不存在（`mvn archetype:generate` 报错找不到版本）：让用户选最近可用的相邻旧版本。**不要直接拿本地 git tag 源码目录当 archetype 三方合并的 A/B**（tag 源码是 `io.github.taybct` 包名，与 archetype 参数化包路径不一致）；确实需要按 playbook §2 说明风险并处理包名映射。
3. **生成迁移差异清单**（纯只读分析，同时产出 SQL 与 Nacos diff 供第 6 节使用）：
   ```bash
   python <skill>/scripts/migration_diff.py --dir <项目> --old-dir <A> --new-dir <B> --from <旧版本> --to <目标版本>
   ```
4. **三方合并模板差异**（先 dry-run 给用户看汇总，再 `--yes`）：
   ```bash
   python <skill>/scripts/three_way_apply.py --project-dir <项目> --old-dir <A> --new-dir <B> --json
   python <skill>/scripts/three_way_apply.py --project-dir <项目> --old-dir <A> --new-dir <B> --yes --json
   ```
   - 返回码 `0`：无冲突，直接继续。
   - 返回码 `2`：按 `out["conflicts"]` 与 `out["items"]` 逐类处理（详见 `references/migration-playbook.md` §3）：
     - `merge-conflict`：直接编辑项目里带 `<<<<<<<` 标记的文件，**保留双方需要的改动并删掉标记**（原文件已在 `backupDir` 备份，切勿用 `git checkout --ours/--theirs` 整文件覆盖导致丢另一边的合并结果）。改完 Grep 确认全项目（排除 `.taybct`）不再含 `<<<<<<<`。
     - `add-conflict`：原文件未被动，新版内容在 `sidecarRoot` 下，对照后把框架新增部分手工合入项目文件。
     - `delete-conflict`：框架删了但用户改过的文件，向用户说明后决定保留还是删除（保留时确认不再被新版配置/扫描加载）。
     - `binary-conflict`：用 `sidecarRoot` 下的新版与线上/本地文件对比人工处理（尤其 `nacos-config.zip`，后续第 6 节按配置项处理，不要简单拿压缩包互盖）。
5. **版本元数据校准与 changelog 同步**：同路线 A 第 2、3 步（archetype 三方合并通常已把 B 的 `spec/changelog.json` 干净合入；若被 `user-deleted-skip` 跳过或仍有冲突，用 `release_meta.py --save-changelog` 生成后覆盖）。跨线时按 playbook §1 手工校准。之后进入第 6 节。

### B2. 生成新版干净项目迁移业务（用户选保守迁移时）

1. 用 `generate_pair.py --dir <项目> --project <类型> --to <目标版本> --package <基础包名> --yes`（**不带 `--from`**）生成目标版干净工程，返回 `newRoot`。
2. 保持原目录不动（不删除、不覆盖），记录原目录路径与当前 git commit（如有 `.git`）。
3. 分析用户在原项目中相对旧版模板的业务增量：用户自研业务模块（根 `pom.xml` `<modules>` 中新增模块、`src/main/java` 下业务包）、自定义配置项（yml 中业务自有 key）、`pom.xml` 自定义依赖、自定义 SQL/资源文件。
4. 把业务增量逐项迁入 `newRoot`（拷贝自研模块目录、合并根 `pom.xml` 的 modules/dependencies、把业务配置追加到新 yml 对应位置）；**不要整目录覆盖 `src`、yml 或密钥文件**，保留新工程自带的 `taybct.py`、`spec/`、`docker-compose.yml` 与新版 `bootstrap.yml/application.yml` 结构。密钥迁移先提醒用户：如果原项目已有用项目专属密钥加密的 `ENC(...)` 配置，直接把新工程公开默认密钥配过去会解密失败；需要把原项目的密钥文件一并复制到 `newRoot`（只从用户旧项目复制到新目录，不反向覆盖旧项目）并先征得用户同意。
5. 在 `newRoot` 目录执行第 6 节（把 `--dir` 指向 `newRoot`）与第 7 节验证；原目录保持原样，交付时告知两个目录路径，由用户验证后再决定是否替换旧目录。

## 6. 迁移项落地（代码/配置改名、SQL、Nacos）

读取 `<项目>/.taybct/upgrade-report/SUMMARY.md`、`changelog-range.json` 及 `three_way_apply` 结果（git 路线用路线 A 第 2 步 `release_meta.py` JSON 中的迁移清单；如需 SQL / Nacos 文件级 diff，可先用 `git archive` 导出 `<旧tag>` 与 `<目标tag>` 两份快照分别作为 `--old-dir` 和 `--new-dir` 跑 `migration_diff.py`）。

1. **配置与代码迁移项**（`migrations` 中 `type` 为 `config` / `code` / `build`）：
   - 按 `summary` 与 `reference` 逐项核对执行。典型项（3.5.7）：single 的 `bootstrap.yml` 重命名为 `application.yml`——**先 diff 旧 `bootstrap.yml`（含已从磁盘删除时从 git 基线或 `backupDir` 取回）与新 `application.yml`，把用户改过的配置值/自定义 key 合并进 `application.yml`，再删除旧 `bootstrap.yml`**（不要因 `three_way_apply` 把旧文件 `delete` 或留作 `delete-conflict` 就直接收尾而丢掉用户自定义项），并运行 `mvn clean` 清掉 `target/classes/bootstrap.yml` 旧缓存；根 `pom.xml` 依赖版本交由 `spring-taybct-tools-dependencies` BOM 统一管理（移除重复硬编码版本属性前先对照新版根 pom 与用户自定义依赖）。
   - `manualConfirm` 与 `handoverNotes` 不擅自代做决策，逐条列入给用户确认的清单与最终交付说明。
2. **SQL 迁移**（`type: sql` 或 `sqlChanges` 非空且非「表结构无变化」）：
   - 对比新旧 `taybct.sql` 的 diff（`.taybct/upgrade-report/sql/`），结合用户当前真实库表情况，摘出**增量 DDL / DML** 写成一个独立临时 `.sql` 文件（不要整表 `DROP`/`CREATE`）。若模板升级自带了专门的增量迁移 SQL 文件，优先采用。
   - 把 SQL 内容与执行目标（SQLite 文件还是哪个 PG 容器/库）展示给用户，**征得明确同意**后执行：
     ```bash
     python <skill>/scripts/apply_confirmed.py sql --dir <项目> --target <sqlite|postgres> --sql-file <增量.sql> --json
     # 用户确认后追加 --yes（可加 --container / --database / --sqlite-path 指定目标）
     ```
   - 若用户选择暂不执行 SQL，记录为遗留项并说明对应功能可能因缺表/缺字段报错。
3. **Nacos 配置迁移**（cloud 且 `nacosChanges` 非空）：
   - 对每个 `modified` / `added` 项，先拉取**运行中 Nacos 的真实当前内容**：
     ```bash
     python <skill>/scripts/apply_confirmed.py nacos-get --dir <项目> --data-id <dataId> --group <group> --out <临时文件> --json
     ```
   - 对照报告里的 `.diff`（模板旧→新差异）与 `.new`（模板新版全文），把框架新增的 key 合并进**线上当前内容**：线上已有的自定义值、`ENC(...)` 密文、端口映射参数保持不动（Nacos 里的密钥/密码不要用模板默认值替换）。合并结果另存为 UTF-8 文件。
   - 用简明 diff 向用户展示每项建议改动并**征得用户确认**（Nacos 地址默认取自 `.taybct/ports.json` 的 nacos 端口；若用户改过 Nacos 账号密码，请用户提供或通过环境变量 `NACOS_USERNAME`/`NACOS_PASSWORD` 传入，不回显密码），然后发布：
     ```bash
     python <skill>/scripts/apply_confirmed.py nacos-publish --dir <项目> --data-id <dataId> --group <group> --content-file <合并后文件> --yes --json
     ```
   - 确认返回 `ok=true` 且 `verifyMatched=true`；告知用户 `liveBackupFile` 位置（回滚时把它作为 `--content-file` 再发布一次即可）。Nacos 配置更新后运行中的应用通常需重启模块才会生效。

## 7. 验证闭环与交付（全部真实执行）

按顺序执行并记录真实结果（任一步失败先定位根因修复再重跑，同一问题修 3 次不过则暂停向用户说明）：

1. **静态检查与体检**（在项目根执行）：
   - `python check-version-sync.py`（Maven/Gradle 版本属性一致）。
   - `python taybct.py doctor --json`（老版本缺 `doctor` 时说明并跳过）。
2. **干净构建（Maven 与 Gradle 双构建）**：
   - Maven：`mvn -B clean compile -DskipTests`（JDK 21；先 `mvn clean` 清除旧 `target` 残留配置）。
   - Gradle：用项目 wrapper（Windows `gradlew.bat compileJava` / Unix `./gradlew compileJava`，按项目根 `build.gradle` 实际任务名调整；若环境受限跑不起来，如实报告为环境受限项而非隐瞒）。随后按需执行完整 package 构建。
3. **本地运行与门禁验证**：
   - 端口 9102 若被本项目之前的 `taybct.py run` 占用，先 `python taybct.py run --stop`；若是未知进程占用，交用户处理或让 `init` 自动换端口，不强杀。
   - `python taybct.py init`（已初始化且已轮换密钥的项目再次 `init` 不会重置密码；未初始化过的新 `newRoot` 项目首次 `init` 会轮换密钥并把 `sys_user` 密码重置为默认密码，提前告知用户）。
   - `python taybct.py run`（期望返回 0 且全部模块启动；cloud 默认 `gateway,auth,module-system,admin-websocket`，single 为 `run`）。
   - `python taybct.py verify`（含 `taybct.py` 的新版为 6 项门禁，期望 `6/6`；`verify` 结果原样汇报，有 `FAIL` 必须修复或回滚，密钥未轮换 `WARN` 提醒用户）。
4. **交付总结（中文，简洁清晰）**：
   - 项目目录、项目类型（cloud/single）、来源与升级路线、框架版本 `<旧> → <新>`、当前本地分支名。
   - 模板合并/冲突处理概况、SQL 与 Nacos 已执行/跳过清单（附线上 Nacos 配置与 `.db` 备份路径、三方合并文件备份 `backupDir`）。
   - 构建、`doctor`、`init`、`run`、`verify` 的实际结果。
   - 若本次选择了前端底座同步升级：前端目录、识别/指定的底座类型与仓库地址、升级目标（Release/tag 或分支 commit）与基线、前端升级分支名、合并方式（git-merge / three-way）与冲突处理结果、lockfile 刷新与类型检查/构建验证的实际结果、是否留了未提交改动。
   - 遗留事项（`manualConfirm`、未执行的 SQL、业务代码适配建议）与回滚方式（见 `references/migration-playbook.md` §4）。
   - 明确声明：所有改动保留在当前升级分支（未自动合并回原分支、未 push），由用户验证业务无误后自行决定是否提交、合并与推送。

## 8. 前端底座同步升级（用户选择「更新前端」后执行）

> 触发前提：在 §3 阶段 0 已询问过「是否同步更新升级前端底座」，且用户选择了更新。若用户选「暂不升级前端」则直接跳过后端流程之外的本节全部内容。

### 8.1 定位前端目录与自动判断底座类型

1. 确定前端目录：若用户给了前端路径直接用；若给的是后端项目根目录，先跑探测脚本拿 `frontendCandidates`（或在同级目录常见 `web` / `*-web` / `ui` / `frontend` 里找）。候选有多个或找不到时，用 `AskUserQuestion` 让用户指定前端目录，不要猜一个写进去。
2. 运行只读识别：
   ```bash
   python <skill>/scripts/inspect_frontend_base.py --dir <前端目录>
   ```
3. 看返回的 `detectedType` 与 `needUserChoose`：
   - `needUserChoose=false`：类型已可靠识别（依据在 `evidence`），简短告知用户识别结果与依据。
   - `needUserChoose=true`（`detectedType="unknown"`）：**必须用 `AskUserQuestion` 询问用户底座类型**，固定两个选项（不要加其他自定义底座选项）：
     - `gx-web-monorepo-template`（说明：更新仓库 `https://gitee.com/taybct/gx-web-monorepo-template`，pnpm monorepo 底座）
     - `vue-pure-admin`（说明：更新仓库 `https://gitee.com/mangocrisp/vue-pure-admin`，mangocrisp 适配版 pure-admin）
     用户选定的值作为后续 `--type`。若脚本提示有 `@pureadmin` 依赖但 remote 指向官方原版等非纯 taybct 特征，把识别到的线索一并向用户说明。

### 8.2 AI 判断仓库 Release 与最新分支状态，让用户确认目标与基线

1. 运行分析脚本（gx 是私有库：若本机 git 凭据已登录可直接拉取；返回 `needToken=true` 时请用户提供只读 token，用 `--token` 或环境变量 `TAYBCT_FRONTEND_TOKEN` 重跑，token 不回显、不写入任何仓库 config）：
   ```bash
   python <skill>/scripts/frontend_release.py --type <gx-web-monorepo-template|vue-pure-admin> --dir <前端目录>
   ```
2. 结合 JSON 向用户汇报并展示选择依据（用 `AskUserQuestion` 让用户选目标 ref）：
   - **Gitee Release 与推荐 tag**：看 `giteeReleases`、`giteeReleasesNote` 与 `recommendedTarget.reason`。
     - `vue-pure-admin`：`recommendedTarget` 默认取 `taybct-*` 正式 Release/tag（如 `taybct-3.5.2`，对应上游 pure-admin 版本在 `packageVersion`）。`upstreamOfficialTagsExcluded` 里的 `v*` 是上游原版 pure-admin 未适配 tag，**不放进默认推荐选项**，除非用户主动要求合原版并知悉风险。
     - `gx-web-monorepo-template`：官方 `docs/architecture.md` 以 tag 为正式升级单位。若 `hasTags=true` 优先选 tag；若 `hasTags=false`（上游当前无 tag），必须明确告知「上游暂未发布 tag」，把 `recommendedTarget`（`main` 最新 commit）作为「分支最新提交」选项并附 `recentDefaultBranchCommits` 供用户挑选具体提交，同时展示 `recommendedWarning`。
   - **最新分支状态**：展示 `branchStatus` 各分支的提交日期、`aheadOfTarget`/`behindTarget` 与 `note`。不要按分支名判断新旧——若某分支比推荐目标多未发布修复（如 pure 的 `dev` 分支），可作为「含未发布修复的分支 HEAD」选项让用户选；完全落后的历史分支（如过时的 `spring-taybct`）明确标为不推荐。
3. 确认基线 `base`（仅三方合并必需，但 git-merge 也用于展示差异）：
   - 优先展示 `baseline.suggestedBase`（`.template-origin` 精确记录 > 文件 blob 哈希匹配 > `package.json.version` 匹配），以及 `baseToTargetDiff`（领先提交数 `commitsCount`、`shortStat` 改动统计、`breakingCommits` 破坏性提交列表）。
   - 如果 `suggestedBase` 为 null 或置信度不高（`hashMatchCandidates` 里 `score` 接近的两个候选），列出候选 tag/commit 让用户确认基线。
4. 用 `AskUserQuestion` 一并确认是否执行安装与构建验证（默认建议安装+构建验证），以及是否 `--sync-remote`（前端仓库有 `origin` 且用户希望先合自己远端最新代码时选上）。

### 8.3 预演与执行

1. 先 dry-run 预演（不写盘），查看 `mode`（`git-merge` 或 `three-way`）、`modeReason` 与三方合并冲突预览 `threeWayPreview`：
   ```bash
   python <skill>/scripts/upgrade_frontend.py --dir <前端目录> --type <类型> --target <确认的tag或分支或commit>      [--base <确认的基线>] [--mode auto] [--sync-remote]
   ```
   若三方合并基线不明确导致返回 `needsBaseConfirm=true`，回到上一步确认 `--base` 后重跑 dry-run。
2. 把预演摘要（目标 sha、基线、预计更新/新增/冲突文件数、当前分支将切到的新分支名）给用户确认后执行 `--yes`（按需附 `--sync-remote` `--install` `--build`）：
   ```bash
   python <skill>/scripts/upgrade_frontend.py --dir <前端目录> --type <类型> --target <确认目标>      [--base <确认基线>] --sync-remote --install --build --yes
   ```
   - 私有库鉴权失败（`needToken`）：带 `--token <token>`（或先设环境变量）重跑；不要把 token 写进任何配置文件。
   - 若前端目录无 `.git`：询问用户是否允许先 `git init` + 基线提交（推荐，加 `--init-git` 最便于回滚），用户拒绝则依靠 `.taybct/backup` 备份回滚（脚本同样能跑）。
   - 若返回 `phase="sync-remote"` 退出码 2：这是合并用户自己的远端业务代码冲突，先帮用户解决并完成这次合并提交（经用户确认后 commit），再继续底座合并。
   - 若退出码 2 且 `codeConflicts` 非空：按 §8.4 语义解决冲突。解决完后，对于 `git-merge` 模式直接带相同 `--install --build --yes` 再跑一次本脚本——脚本检测到 `MERGE_HEAD` 会自动续跑、不重复执行 `git merge`，只检查剩余冲突并做安装构建（仍不自动 commit）。若续跑报「MERGE_HEAD 指向另一个目标」，说明目标参数与上次不一致，核对正确 target 或先让用户决定是否 `git merge --abort`。

### 8.4 前端冲突处理与验证要点

- 冲突解决前先读合并进来的 `AGENTS.md` / `AGENT.md`（若有）与 `docs/architecture.md`，并查看预演/执行结果里 `baseToTargetDiff.breakingCommits` 中带 `!` 或 `BREAKING CHANGE` 的提交说明。
- 环境配置红线：`.env` / `.env.*` 冲突保留用户后端接口地址、代理目标、端口与业务自定义 `VITE_*` 变量；`.npmrc` 里的 token 不被覆盖；`.env.*.local` 脚本已自动保护。
- lockfile：脚本已避免 lockfile 冲突标记（`three-way` 直接取上游版；`git-merge` 冲突 lockfile 自动取上游并 stage；pure 的 `merge=union` 也已通过 `mergedLockfiles` 标记）。冲突解决后 `install` 会重新生成一致的 lockfile，绝不手工保留 `<<<<<<<`。
- 业务代码：gx 新版有 `packages/biz` 契约工厂、`AGENTS.md` 纯度纪律、`@gx-web/*` catalog 版本与 `ep-comp` 升级等范式变化；解决 `src/views` / `apps/web/src/views` / `packages/biz` / 路由 / store 冲突时保留用户业务逻辑，同时按新版范式适配 API 调用与组件用法（详见 `references/frontend-base-upgrade.md` §7）。
- 验证脚本由脚本真实执行：
  - gx：必过 `web:ts-check` 与 `web:build`。若 `web:ts-check` 报错，先对比基线或上游目标干净快照是否本身就有这些错（上游未打 tag 的 main 提交可能存在 `ElMessage` 等历史类型问题），区分后如实汇报；合并引入的错误必须修好。
  - pure：必过 `build`；`typecheck` 为非阻断参考项（上游 `online-doc` 的 `DocsAPI` 等 TS 报错在纯净 tag 就存在），`buildOk=true` 且非新增类型错误即可如实说明通过，若 `build` 失败（退出码 4）必须先读 `verification.steps` 的 `outputTail` 修到通过或向用户报告真实阻塞原因。
  - pnpm 版本：若输出含 `packageManagerNote`（说明因旧配置语法自动改用了 `npx pnpm@10`），把这一点告诉用户；不要擅自把用户项目配置文件重写成新语法。Node/pnpm 环境缺失时复用 `spring-taybct-init` 的 `setup_frontend_env.py` 思路引导，不擅自改全局环境。

## 参考文档

- `references/projects.json`：cloud / single 的 Git 仓库、archetype 坐标、保护文件与基线分支名注册表，以及 `frontends` 两个前端底座的仓库与验证脚本配置。
- `references/migration-playbook.md`：跨线手工版本字段校准、本地 tag 快照导出（`git archive`）、三方冲突分类处理细则与回滚手册。遇到对应场景时阅读。
- `references/frontend-base-upgrade.md`：前端底座官方机制（`.template-origin`、tag 策略）、Release/tag 与分支新旧判断规则、基线哈希匹配、pnpm 10/11 配置差异、lockfile 与 `.env` 保护及回滚细则。执行 §8 前阅读。
