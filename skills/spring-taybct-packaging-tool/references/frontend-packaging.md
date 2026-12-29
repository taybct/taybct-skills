# 前端打包参考（config.json / .env / scripts）

适用于 Spring TayBct 配套前端（如 `gx-web-monorepo-template` monorepo、`vue-pure-admin` 或用户自有 Vue/React/Vite 前端）。

## 1. 交互顺序（固定）

1. 阶段 2 问「**是否同时打包前端**」。
2. 用户选「是」：
   - **确认前端目录**（优先探测后端仓库内 `ui/`、`frontend/`、`apps/` 或同级前端目录，不确定就问绝对路径；monorepo 含多个可构建子包时让用户选一个子包目录）。
   - **询问选择前端的打包配置**：先运行 `build_frontend.py --inspect-only`，把返回的 `options` 列给用户。
     - 优先展示 `kind=config-json` 的项（来自 `config.json`）。
     - 项目没有 `config.json` 时（`config_json_files` 为空），如实告知并展示 `.env.*` 环境项（`kind=env`）与 `package.json` 的 `build*` 脚本（`kind=script`）。

## 2. `config.json` 识别规则（脚本已实现）

脚本只读检查以下位置的 `config.json`（不进入 `node_modules`）：
`<前端根>/config.json`、`<前端根>/public/config.json`、`apps/*/config.json`、`packages/*/config.json`。

解析为候选配置项的优先级：
1. 顶层对象含 `environments` / `configs` / `builds` / `profiles` / `modes` / `env` 字典键 → 以该字典的每个 key 作为一项；
2. 顶层对象大部分 value 是对象 → 每个顶层 key 作为一项；
3. 顶层是数组 → 每项取 `name` / `id` / `env` / `key` / `label` 作为名称；
4. 顶层像单个扁平配置（如只有 `title`、`baseURL` 等标量）→ 作为 `default` 一项。

每个候选在 `label` 中附带摘要（`baseURL`/`api`/`url`/`title`/`outDir` 等前 4 个字段），方便用户一眼区分环境。

## 3. 构建命令如何映射用户选择

`build_frontend.py --config <id> --config-kind auto|config-json|env|script`：

| 用户选择的 kind | 命令生成规则 |
|---|---|
| `script`（如 `web:build`、`build:staging`） | 直接执行 `<pm> run <script>`（如 `pnpm run web:build`） |
| `env`（如 `production`、`staging`） | 若存在 `build:<mode>` 脚本则执行它；否则执行默认 build 脚本，非 production 时追加 `-- --mode <mode>` |
| `config-json` | 若选中项含 `script` 字段且在 `scripts` 中 → 执行该 script；否则执行 `build:<id>`（无则 `build` 或 monorepo 的 `web:build`），必要时追加 `-- --mode <id>`，同时向子进程注入环境变量 `TAYBCT_BUILD_CONFIG` / `BUILD_ENV` / `VITE_BUILD_CONFIG` |

> **为什么只传参不直接覆盖 `config.json`**：不同项目消费 `config.json` 的方式不同（构建脚本读取、运行时读取 `public/config.json`、或自定义 Node 脚本选择环境）。
> - 若项目是**构建时读取环境变量**或**Vite `--mode` 加载配置**，上面的映射直接生效。
> - 若项目构建脚本只认特定环境变量名（如 `APP_ENV`）或要求把 `config.json` 的某段内容写入 `public/config.json` 再打包，AI 应先读 `package.json` scripts、`vite.config.*` / `build/` 下配置确认消费机制，然后按红线 4 在前端仓库新建本地分支做最小适配（如调整传入的环境变量名，或在分支内临时写入对应环境配置后打包），并在交付说明里写明改了什么。**不要在原分支直接改用户的 `config.json`。**

## 4. 包管理器与 Node 环境

- 优先级：`package.json` 的 `packageManager` 字段 > `pnpm-lock.yaml`/`pnpm-workspace.yaml`（pnpm）> `yarn.lock`（yarn）> `bun.lockb`（bun）> `npm`。
- Windows 下 `pnpm`/`npm`/`yarn` 是 `.cmd` 脚本，脚本已统一通过 `cmd /c` 调用。
- 默认 `--install auto`：`node_modules` 不存在时先执行 `<pm> install`；已存在则直接 build（避免重复安装耗时）。
- 若 Node 版本不满足 `engines.node`（如 monorepo 要求 `>= 22.0.0`、`pnpm >= 11`），先用系统 `nvm` 切到匹配版本或征求用户同意后安装；构建机内存不足出现 OOM 时，可在运行环境加 `NODE_OPTIONS=--max-old-space-size=8192` 后重跑（或提示用户）。

## 5. 输出目录定位（关键）

前端实际产物不一定在 `<前端根>/dist`，脚本按以下顺序解析：
1. 选中 `config.json` 配置项或选项详情中的 `outDir`；
2. 解析 `package.json` 脚本中的 `--filter=./apps/web` 确定实际子包目录，再读子包的 `.env.<mode>` / `.env.production` / `.env` 中的 **`VITE_OUT_DIR`**（例如 `apps/web/.env` 的 `VITE_OUT_DIR = ../../dist/gx-cloud-pc-template` 会解析为 `<monorepo根>/dist/gx-cloud-pc-template`）；
3. 脚本参数 `--outDir`；
4. 子包默认 `dist`。

随后在候选目录（或其下唯一子目录）中找到含 **`index.html`** 的目录作为最终 `dist`；找不到时报告 `status=no_dist` 并附构建日志尾部，绝不拿空目录或错误目录交付。

## 6. 交付物形态

- 目录：`<out>/<name>-dist/`（覆盖式复制更新，不做整目录删除，避免批量删除文件触发安全拦截或误伤）。
- 压缩包：`<out>/<name>-dist.zip`，直接从本次构建的源 `dist` 打包（保证不含历史残留文件），**zip 根目录直接是 `index.html`、`assets/` 等文件**（解压到 Nginx `root` 即可用，无需再进一层子目录）；部署时优先使用 zip 包。
- 用 `present_files` 将前端 zip 与后端 jar 一起交付；部署文档通过 `generate_deploy_doc.py --frontend-artifacts <frontend-artifacts.json>` 自动包含前端部署章节。
