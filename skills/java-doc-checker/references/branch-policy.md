# JavaDoc 修复分支规约

本规约来自用户的强制协作约定：**AI 修改任何项目文件之前，必须先新建本地分支再动手，不得直接在主干/开发分支上改；修改完成后先在本地合并远端对应基线分支的最新代码，确认无冲突后才能提交并推送到远端。**

## 1. 基线分支映射

| 仓库 | 基线分支 | 远端默认 | 说明 |
|---|---|---|---|
| `spring-taybct-tools` | `dev` | `origin` | 从 `dev` 切修复分支，最终合并回 `dev` |
| `spring-taybct-cloud` | `cloud` | `origin` | 从 `cloud` 切修复分支，最终合并回 `cloud` |
| `spring-taybct-single` | `single` | `origin` | 从 `single` 切修复分支，最终合并回 `single` |
| `mangocrisp`、`taybct-skills` 等其余仓库 | 各自默认主干分支 | `origin` | 本地/远端存在 `main` 用 `main`，否则 `master`；可用 `--base` 显式覆盖 |

判定顺序：先按仓库目录名精确匹配上表；未命中则按顺序探测 `main`、`master` 的本地分支与 `origin/<branch>`；仍无法确定时向用户询问，不自行假设。

## 2. 修复分支命名

- 默认：`fix/javadoc-docs`
- 已存在：`fix/javadoc-docs-2`、`fix/javadoc-docs-3`……
- 用户指定：使用 `--branch <name>`，仍须符合 `fix/...` 或 `docs/...` 语义，禁止直接复用基线分支名。
- 每个仓库独立分支，不把多个仓库的改动混进同一分支或同一 commit。

## 3. 标准命令序列

以 `<repo>` 为仓库根目录，`<base>` 为基线分支，`<fix>` 为修复分支，`<remote>` 为远端名：

```bash
# 0. 只读现状（不建分支）
git -C <repo> branch --show-current
git -C <repo> status --short
git -C <repo> remote -v

# 1. 发现问题后，从基线分支新建本地修复分支（必须先于任何文件修改）
git -C <repo> checkout <base>
git -C <repo> checkout -b <fix>

# 2. 在 <fix> 上修复 JavaDoc 问题，反复执行生成检查直到 error 清零

# 3. 合并远端基线分支最新代码到本地修复分支
git -C <repo> fetch <remote> <base>
git -C <repo> merge <remote>/<base>      # 或 rebase <remote>/<base>
# 同步后重跑 JavaDoc 检查与编译验证

# 4. 切回基线分支，把修复分支合并回来
git -C <repo> checkout <base>
git -C <repo> merge --no-ff <fix> -m "docs(javadoc): fix javadoc generation issues"
# 合并后在基线分支再跑一次 JavaDoc 检查

# 5. 提交（如有未提交改动）并在用户确认远端后推送
git -C <repo> status --short
git -C <repo> push <remote> <base>
```

也可通过 `scripts/git_flow.py` 的 `status` / `start` / `sync` / `finish` 子命令执行；默认 dry-run 仅打印命令，加 `--apply` 才执行。

## 4. 红线与例外处理

1. **先建分支再改文件**：哪怕只是一行注释，也不得在基线分支上直接修改。
2. **严禁 `git add -A`**：只暂存本次 JavaDoc 相关文件；未跟踪文件与构建副产物（`target/`、`build/`、报告文件）一律不动。
3. **工作区已有改动**：切分支前先记录；若与 JavaDoc 修复无关，提示用户先处理或明确允许带改动切分支，避免把他人/自己的无关改动混入提交。
4. **冲突处理**：
   - 保留冲突现场，逐文件分析；只解决与本次修复相关的冲突。
   - 涉及他人新增代码、业务实现或文档语义冲突时，先报告用户，不擅自采用 `--ours` / `--theirs`。
   - 冲突解决后必须重跑 JavaDoc 检查与编译验证。
5. **推送确认**：taybct 系列仓库可能配置多个远端（origin / github / gitcode / origin-cloud 等）；推送前列出远端与分支让用户确认，不擅自推送到多个远端。
6. **合并完成后**：汇报基线分支、修复分支、同步的远端提交、合并方式、commit 与推送状态；若用户要求保留修复分支，不擅自删除。
