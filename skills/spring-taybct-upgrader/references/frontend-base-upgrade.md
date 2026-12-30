# 前端底座同步升级手册（gx-web-monorepo-template / vue-pure-admin）

本文是 `SKILL.md` §8 的配套细则。**文中的远端仓库示例快照仅用于说明机制，实际升级时一律以 `frontend_release.py` 实时查询结果为准。**

## 1. 两个底座的仓库与官方约定

| 底座类型 | 更新仓库 | 仓库性质 | 官方来源/基线记录 | 正式升级单位与参考文档 |
|---|---|---|---|---|
| `gx-web-monorepo-template` | `https://gitee.com/taybct/gx-web-monorepo-template` | Gitee 私有仓库（匿名 Releases API 返回 404；本机已配 git 凭据时可直接拉取，否则需 token） | 下游根目录 `.template-origin`（`.npmrc` 风格键值对：`repo=`、`tag=`；由 `gx-cloud-cli create-monorepo` 写入），并建立 `upstream` remote、`main` / `dev` / `template-base` 分支 | 官方 `docs/architecture.md`「下游项目升级策略」明确**以 git tag 为正式升级单位**，commit 级同步（`cherry-pick` 等）只是补充手段；官方 `AGENTS.md` 说明根目录无 `.template-origin` 的是上游维护仓库 |
| `vue-pure-admin` | `https://gitee.com/mangocrisp/vue-pure-admin` | 公开仓库（mangocrisp 维护的 taybct 适配 fork） | 根目录 `package.json` 的 `name` 为 `vue-pure-admin`，`version` 是**上游 pure-admin 版本**（如 `6.3.0`），不是 taybct 适配版本号；部分项目可能有自定义 `.template-origin` 或纯 git tag | Gitee Releases 与 `taybct-*` git tag（如 `taybct-3.5.2`，其 Release 说明写的是「升级/合并原框架版本 6.3.0」） |

### `.template-origin` 更新规则（gx）

- 目标为 tag：`tag=<目标tag>` 更新，`repo=` 若缺失则补 `https://gitee.com/taybct/gx-web-monorepo-template`，保留其他已有行。
- 目标为分支或 commit（上游暂无 tag 时的回退方式）：写入 `branch=<分支名>`（分支目标时）与 `commit=<精确40位commit>`，原有 `tag` 键保持不动（不伪造 tag 号），`repo=` 保留。脚本 `write_template_origin` 已按此规则实现。

## 2. 类型识别与何时问用户

运行 `inspect_frontend_base.py --dir <目录>`：
- 若传入的是后端根目录（无 `package.json`），脚本会搜索深度 ≤3 的子目录，把含 `package.json` 的候选列在 `frontendCandidates` 中。从候选里挑最像用户前端工程的，多个不确定时问用户确认前端路径。
- 打分证据：
  - gx 证据：`.template-origin`（+5，其 `repo` 含 gx 仓库再 +3）、`package.json.name` 为 `gx-web-monorepo-template`（+4）、依赖含 `@gx-web/*`（+3）、`pnpm-workspace.yaml` + `apps/web`（+2）、git remote 指向 gx 仓库（+4）。
  - pure 证据：`package.json.name == "vue-pure-admin"`（+5）、依赖含 `@pureadmin/*`（+3）、`src/views` + `vite.config.ts` 单应用结构（+2）、remote 指向 `mangocrisp/vue-pure-admin`（+4）或普通 `vue-pure-admin`（+2）。
- 判定为已知类型的条件：某类得分 ≥ 5 且领先另一类 ≥ 3。否则 `detectedType="unknown"`、`needUserChoose=true`。
- **`needUserChoose=true` 时必须用 `AskUserQuestion` 让用户二选一**，选项原样使用：
  1. `gx-web-monorepo-template`（说明更新仓库 `https://gitee.com/taybct/gx-web-monorepo-template`）
  2. `vue-pure-admin`（说明更新仓库 `https://gitee.com/mangocrisp/vue-pure-admin`）
  不要自己猜一个类型硬上。

## 3. Release 与分支状态判断（核心要求：AI 判断 release + 最新分支状态）

脚本 `frontend_release.py --type <type> [--dir <前端目录>]` 输出三部分关键信息：

### 3.1 Gitee Releases 与 tag 分类

- `giteeReleases`：调用 Gitee v5 API `/releases?per_page=50&direction=desc`（剔除 draft），返回 tag、创建时间、`body`（前 1500 字）等。私有库匿名 404 时 `giteeReleasesNote` 如实说明并自动回退 git tag 分析。
- `vue-pure-admin` 的 tag 分两堆：
  - `releaseTags`：`taybct-*` tag（含 `prerelease` 标记、`sha`、`date`、该 tag 下 `package.json.version` 即上游 pure 版本）。**这才是默认推荐池。**
  - `upstreamOfficialTagsExcluded`：`v*`（如 `v6.0.0`）上游官方 pure-admin tag。**不默认推荐**——它们是未经 taybct 适配的原版源码，直接合并可能覆盖 taybct 的登录认证、请求层、菜单/权限改造。只有用户明确要求「直接合并上游官方 pure-admin 原版」时才允许把 `v*` tag 作为 `--target`，且必须提前说明风险。
- `gx-web-monorepo-template` 的 tag：`preferTags=true`。若上游有 tag，推荐最新稳定 tag；**若上游一个 tag 都没有（当前实测即如此）**：`hasTags=false`、`recommendedTarget.mode="branch-head"`、`recommendedTarget.ref="main"`、`sha=<main HEAD>`，并带 `recommendedWarning`。此时必须把「上游暂无 tag，本次将按分支最新提交 `<sha>` 升级，属于非正式 tag 基线」明确告知用户并征得其同意（也可让用户指定 `recentDefaultBranchCommits` 中的某个历史 commit）。

### 3.2 分支新旧状态（绝不凭分支名猜最新）

`branchStatus` 对关键分支计算 `sha`、最后提交时间 `date`、相对推荐目标 `aheadOfTarget`/`behindTarget` 及中文 `note`：
- 实测参考快照（仅作说明，运行时重查）：
  - `vue-pure-admin`：`main` 与最新 Release `taybct-3.5.2` 完全一致；`dev` 比 `main` **领先 1 个未发布修复提交**（websocket url 替换修复）；名为 `spring-taybct` 的分支最后提交在 2025-10，**落后 `main` 53 个提交**（历史遗留分支，名字看着像专用线但早已过时）。
- AI 选择建议：
  - 默认推荐 `recommendedTarget`（正式 Release / tag，或 gx 无 tag 时的 main HEAD）。
  - 若 `branchStatus` 显示某分支（如 `dev`）领先推荐目标少量未发布提交，可在给用户的选择项里列出「目标 tag（稳定）」与「分支 HEAD（含最新未发布修复，列出提交摘要）」供用户挑选。
  - 完全落后推荐目标的分支（如 `spring-taybct`）明确标注为「过时分支，不建议作为升级目标」。

## 4. 基线（base）怎么定

`three-way` 模式必须有基线快照 A 与目标快照 B 才能做三方合并（`git-merge` 模式由 git 自动找共同祖先，基线只用于展示差异）：

优先级：
1. `--base` 显式传入（用户确认的 tag / 分支 / commit）：永远接受。
2. `.template-origin` 中的 `tag=` 或 `commit=`（在 `frontend_release.py` 的 `baseline.suggestedBase` 中优先级最高，`confidence="exact"`）。
3. **文件 blob 哈希自动匹配**（`find_best_base_commits`）：计算本地非产物文件（跳过 `node_modules/dist/.git/.turbo/.cache/.codegraph` 等）的 git blob SHA1（**先做 CRLF→LF 归一化**，否则 Windows 检出文件与上游 LF blob 全部失配），与候选 tag commit + 目标历史 first-parent 最近 45 个 commit 的 `git ls-tree` 做 Jaccard 相似度匹配。实测对干净 3.2.4 快照只改两行 `.env` 也能匹配到 `taybct-3.2.4`（score ≈ 0.99）。
4. `package.json.version` 与 `taybct-*` tag 的版本匹配（仅作兜底，`confidence` 标 medium/low）。

安全门禁：`upgrade_frontend.py` 在未传 `--base` 时，只有自动匹配最高 `score >= 0.75` 才会直接执行三方合并；低于 0.75 时拒绝盲合，返回 `needsBaseConfirm=true` 和 `base.autoCandidates`，由 AI 拿候选列表问用户确认基线后带 `--base` 重跑。

## 5. 两种升级执行路径（`upgrade_frontend.py`）

### 5.1 路径选择（`--mode auto`）
- `git-merge`：本地有 `.git` 且本地 `HEAD` 与目标 commit 存在共同祖先。新建 `chore/upgrade-frontend-<target>` 分支后，配置/复用指向上游的 remote（名字默认 `taybct-base`，若已有 remote 指向同一仓库则复用其名字；**绝不覆盖已有 `upstream` 指向其他仓库的配置**），fetch 后执行 `git merge --no-ff --no-commit <targetSha>`。
- `three-way`：无 `.git`（可加 `--init-git` 先建基线 commit）、squash 重写过历史导致无共同祖先、或用户显式指定 `--mode three-way`。导出基线 A 与目标 B 快照（`git archive` 安全解压，保留 `.env` 等点文件），调用 `three_way_apply.py --preset frontend`。

### 5.2 分支与远端基线同步（与用户全局规约对齐）
- 不在 `main`/`master`/`dev`/`develop` 等主干上直接写：当前在主干或其他业务分支时一律 `git checkout -b chore/upgrade-frontend-...`。若升级分支已存在且未在当前分支上，报错让 AI 换名或确认 checkout，不强行覆盖分支。
- 工作区有已跟踪文件未提交改动时拒绝执行（`--force-branch` 需用户明确同意）。**例外**：若已处于本次目标的 `MERGE_HEAD` 未提交合并中（即第一次合并后 AI 已解决冲突来跑验证），允许续跑且不重复执行 `git merge`。若 `MERGE_HEAD` 指向的不是本次 target，报错让用户先完成或中止上一次合并。
- 加 `--sync-remote` 时：建升级分支后 `git fetch origin` 并把 `origin/<升级前分支>` 合并进升级分支；若这一步与用户自己的远端业务代码冲突，返回 `phase: "sync-remote"` 退出码 2，提示用户先解决业务代码远端合并再继续。
- `--init-git`：非 git 目录先补最小 `.gitignore`（若原本没有）防止 `node_modules` 被 commit，执行 `git init` + 基线 commit，再切升级分支。

### 5.3 lockfile 与环境文件保护细则

- **lockfile 绝不出现 `<<<<<<<` 冲突标记**：
  - 三方合并模式（`three_way_apply --preset frontend`）：lockfile 有变动时直接写上游 B 版本并备份本地旧版（状态 `lockfile-update`），后续 `install` 校准。
  - git-merge 模式：冲突文件中的 lockfile（如 `pnpm-lock.yaml`）自动 `git checkout --theirs` 取上游版本并 `git add`，不列入 `codeConflicts`；另外注意 pure 仓库 `.gitattributes` 给 `pnpm-lock.yaml` 配了 `merge=union`（并集合并也可能让 lockfile 语义不一致），所以脚本输出 `mergedLockfiles` 与 `lockfilesNeedInstallRefresh`，**合并后务必跑 install 重新生成 lockfile**。
- 跳过 `node_modules`、`dist`、`.turbo`、`.cache`、`.vite`、`coverage`，但**保留源码 `build/` 和 `assets/` 目录**（pure 和 gx 根下 `build/` 存的是 vite 构建配置源码，后端模式的 `build` 排除规则绝不能套到前端！）。
- `.env.local` / `.env.*.local` 永不覆盖（`protected-env-local`）。
- `.env` / `.env.development` / `.env.production` 走三方合并或 git merge，冲突解决红线：**保留用户后端接口地址、网关代理目标、端口、自定义 `VITE_*` 业务变量**，`.npmrc` 里的私有 registry token 也不得冲掉。

## 6. 依赖安装与构建验证（真实跑、如实报）

加 `--install` / `--build`（`--build` 会自动先跑 `install`）时，脚本按以下策略执行（只输出真实结果，不改用户项目配置文件）：

1. **pnpm 版本智能选择（`resolve_pm_runner`）**：
   - 显式 `--pnpm-version` 或 `package.json.packageManager`（如 `pnpm@10.x`）优先，用 `npx --yes pnpm@<ver>` 执行（无需全局安装或开启 corepack）。
   - 未指定版本时：若本机全局 pnpm ≥ 11，而项目仍依赖 pnpm 10 以前的配置写法（`package.json.pnpm.onlyBuiltDependencies` 或 `.npmrc shamefully-hoist`）且 `pnpm-workspace.yaml` 未用新版 `allowBuilds` → 自动改用 `npx --yes pnpm@10`（在 `verification.packageManagerNote` 说明原因）。
     - 原因：pnpm 10/11 不再读取 `package.json` 的 `"pnpm"` 字段和 `.npmrc` 里的提升/脚本审批配置；用全局 pnpm 11 直接装 pure 会导致 `vue-demi` 未按作者本意 hoist 和跑 postinstall，构建报 `modules: vue-demi package.json file does not exist`。实测切到 `pnpm@10` 后纯净及合并后的 pure 安装与生产构建均通过。
     - gx 上游已原生使用 `pnpm-workspace.yaml` 的 `allowBuilds` 字典格式且要求 `pnpm >= 11`，因此 gx 正常走全局 pnpm 11。
   - 所有 pnpm install 都带 `--config.confirmModulesPurge=false`，避免换 pnpm 大版本重建 `node_modules` 时弹出无 TTY 交互确认（`ABORTED_REMOVE_MODULES_DIR_NO_TTY`）而中止；不设置 `CI=true` 以免触发 `--frozen-lockfile` 阻止 lockfile 更新。
   - 若仍遇到 `ERR_PNPM_IGNORED_BUILDS`（pnpm 严格构建审批），非交互重试一次 `--config.strict-dep-builds=false`（只把拦截报错降级为警告，不擅自开启任何被拦脚本），并在 `installNote` 提示用户如需特定 postinstall 可自行在终端跑 `pnpm approve-builds` 或在 `pnpm-workspace.yaml` 配置。
2. **Windows 脚本语法兜底**：先用默认方式 `run <script>`；若输出含 `不是内部或外部命令` / `is not recognized`（如 Unix 环境变量赋值 `NODE_OPTIONS=...` 在 cmd 下不兼容），自动用 Git Bash 通过 `--config.script-shell=<bash路径>` 重跑一次（pure 在 pnpm 10 + `shell-emulator=true` 下通常一次就过，不需要重试）。
3. **验证脚本门禁**（均从合并后的 `package.json` `scripts` 过滤实际存在的脚本）：
   - `gx-web-monorepo-template`：必过项 `web:ts-check`、`web:build`（上游 `AGENTS.md` 官方验证策略）。实测注意：上游 `main` 某些未打 tag 的提交本身可能有 `web:ts-check` 报错（如 `system/user/index.vue` 的 `ElMessage` 未导入），而 `web:build` 正常通过——遇到这类情况要对比基线版本/目标 tag 干净快照的 ts-check 结果，区分上游基线噪音与合并引入错误，如实向用户汇报，不能隐瞒失败，也不能无差别全算成用户的错。
   - `vue-pure-admin`：必过项 `build`（生产构建）；非阻断参考项 `typecheck`（`informationalOk`）。上游纯净 tag 自带 `online-doc` 的 `DocsAPI` 全局变量等 TS 报错（`typecheck` 退出码 2 属上游基线现状），因此以 `build` 是否通过为必过门槛，`typecheck` 结果作为对比参考展示给用户。

## 7. 冲突解决要点与回滚

### 冲突解决步骤
1. `git diff --name-only --diff-filter=U`（git-merge）或 `threeWayResult.conflicts` 清单逐个处理，清除所有 `<<<<<<<` 标记；`add-conflict`/`binary-conflict` 对照 `.taybct/upgrade-report/sidecar/` 里的新版文件合并。
2. 先读新版模板带来的 `AGENTS.md` / `AGENT.md` 与 `docs/architecture.md`（gx 有官方 AI 导航规范，含架构纯度纪律与 biz 契约层范式）。
3. 查看 `baseToTargetDiff.breakingCommits` 与 `recentCommits`：subject 带 `!:`（如 `feat(web)!: 升级依赖基线至 ep-comp 3 并移除旧范式页面`）或 body 带 `BREAKING CHANGE` 的提交必须重点核对业务页面/组件用法是否需要按新范式重写。
4. 业务红线：保留用户新增/修改的 `src/views`、`apps/web/src/views` 业务页面、自定义路由、业务 store、自定义请求封装与菜单/权限配置；不要因为上游同文件范式调整就把用户业务功能整块删掉。

### 回滚对照（任何回滚操作前先经用户确认，绝不擅自 `reset --hard`）
| 场景 | 回滚方式 |
|---|---|
| git-merge 尚未 commit 且冲突不想继续 | `git merge --abort`（会回到合并前 HEAD；仅在有 MERGE_HEAD 时可用） |
| three-way 三方合并（无 MERGE_HEAD） | 有 `--init-git` 基线 commit 时，经用户同意恢复到基线 commit；或从 `.taybct/backup/upgrader-<时间戳>/` 把被覆盖/删除文件拷回 |
| 想换另一个目标版本重来 | 先处理/备份当前未提交改动并切回原分支，确认干净后重跑脚本（不删用户分支，由用户决定是否清理旧升级分支） |
