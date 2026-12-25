# 发布日志、tag、Release 与博客

> 仅正式发线上模式使用本文件。仅本地测试模式不写发布日志、不建 tag/Release、不改博客（见 `release-steps.md` 的“本地测试模式收尾”）。


## 1. 发布日志（中英对照，不入库）

- 只在工作区写草稿：`<工作区>/tmp/release-notes/<project>-<version>.md`（**禁止**在仓库创建 `docs/releases/*.md` 等文件）。
- 草稿结构：中文半部分 + 英文半部分（`---` 分隔），各包含以下章节，无内容可省略：

| 章节 | 中文 | English |
|---|---|---|
| 版本信息表 | 项目 / 版本 / 发布日期 / Tag / Commit / GroupId / 构建 / JDK | Project / Version / Release Date / Tag / Commit / GroupId / Build / JDK |
| 主要更新 | 主要更新 | Highlights |
| 依赖升级 | 依赖升级 | Dependency Upgrades |
| 安全 | 安全 | Security |
| 关键代码修改 | 关键代码修改 | Key Code Changes |
| 开源合规 | 开源合规 | Open Source Compliance |
| 构建与发布 | 构建与发布 | Build & Release |
| 数据库结构变化 | 数据库结构变化 | Database Changes |
| 升级说明 | 升级说明 | Upgrade Notes |

- `Commit` 字段写 **tag 指向的提交**；如要写代码基线，把字段名改为「基线提交 / Code Baseline」，不要仍叫 Commit。
- 版本信息以实际发布为准：Maven/Gradle 产物坐标、archetype 坐标、JDK 21、发布日期。
- 博客版正文用中文，结构按博客惯例：`主要更新 / 工具包 / 微服务框架 / 单体框架 / 数据库结构变化 / 升级说明`（未发布 single 时可不写单体章节或注明“暂未发布”）。

## 2. tag

```bash
# 正文去掉第一行 # 标题后作为 tag message
git tag -a <version> -F <工作区>/tmp/release-notes/<project>-<version>.body.md
git push <发版远端> <version>
```

- annotated tag；tag 名为版本号（如 `3.5.6`）。
- 推送范围：tools → `origin`/`github`/`gitcode`；cloud → `origin-cloud`/`github-cloud`/`gitcode-cloud`；single → `origin-single`/`github-single`/`gitcode-single`。**`origin`（gitee `spring-taybct`）不推 tag、不建 Release**。
- 若需删 tag 重建：先删远端 tag（GitCode 删 tag 会自动删除对应 Release；Gitee/GitHub 需再删 Release），再重新推 tag 并建 Release。

## 3. 三平台 Release API

通用：正文取草稿去掉 H1 的内容；`name` 用 `<project> <version>` 或版本号；`prerelease=false`。

### Gitee

- 创建：`POST https://gitee.com/api/v5/repos/taybct/<repo>/releases`，`Content-Type: application/x-www-form-urlencoded`（**JSON 会返回 400**），参数：`access_token`、`tag_name`、`name`、`body`、`prerelease=false`、`target_commitish=<branch>`。
- 更新：`PATCH .../releases/<id>` 必须带齐 `access_token`、`tag_name`、`name`、`body`、`prerelease`、`target_commitish`（缺少返回 406）。
- 查询：`GET .../releases?access_token=...&per_page=20`、`GET .../releases/latest?access_token=...`（无 `release_status` 概念，最新按发布判定）。

### GitHub

- 创建：`POST https://api.github.com/repos/taybct/<repo>/releases`，`Authorization: Bearer $GITHUB_TOKEN`，JSON：`tag_name`、`target_commitish`、`name`、`body`、`draft=false`、`prerelease=false`、`make_latest="true"`。
- 查询：`/releases/latest`、`/releases?per_page=20`（`draft=false`、`prerelease=false` 自动成为 latest）。

### GitCode

- 创建：`POST https://gitcode.com/api/v5/repos/taybct/<repo>/releases`，`Authorization: Bearer $GITCODE_TOKEN`，`Content-Type: application/x-www-form-urlencoded`，参数：`tag_name`、`name`、`body`、`prerelease=false`、`target_commitish=<branch>`、**`release_status=latest`**。
- 更新：`PATCH .../releases/<tag>`，带齐 `tag_name`、`name`、`body`、`prerelease`、`target_commitish` 并加 `release_status=latest`。
- 限制：没有 release id、不支持 DELETE（删 tag 时平台自动移除 Release）；改造后旧版本的 `release_status` 自动降为 `none`。
- 查询：`GET .../releases?per_page=100`（看每项 `release_status`）、`GET .../releases/latest?type=latest`（返回最新；注意 `/releases/tags/<tag>` 不存在时也会返回 200 空对象，不能用来判断存在性）。
- 若创建时漏传 latest：用 `scripts/create_release.py ... --update-latest` 或 PATCH 修复，正文保持原样。

### 一键脚本

```bash
python <skill>/scripts/create_release.py \
  --project cloud --repo <发版仓库名，如 spring-taybct-cloud> \
  --tag <version> --title "spring-taybct-cloud <version>" --body-file <草稿.md> \
  --platforms gitee,github,gitcode --target-commitish main
# 只把 GitCode 标为 latest：--gitcode-latest-only（配合 --platforms gitcode）
```

- 令牌来源：环境变量 `GITEE_TOKEN`、`GITHUB_TOKEN`、`GITCODE_TOKEN`；缺失时尝试读取 Windows 用户环境变量（注册表 `HKCU\Environment`）。
- 脚本会去掉正文首个 `# ` 标题；打印每个平台的结果与返回 id / html_url。

## 4. 核验

1. 三平台 `/releases/latest` 均返回新版本（Gitee/GitHub 有该接口；GitCode 用 `?type=latest`）。
2. 取回正文与草稿比对（长度、关键字符串一致，如标题行、坐标、`3.5.6`）。
3. Release 页面 HTTP 200（Gitee：`https://gitee.com/taybct/<repo>/releases/tag/<version>`；GitHub：`.../releases/tag/<version>`；GitCode：`https://gitcode.com/taybct/<repo>/releases/tag/<version>`）。
4. GitCode 列表里新版本 `release_status=latest`，旧版本为 `none`。
5. 记录每个平台的 release id / html_url 到发布记录。

## 5. 博客发布日志（mangocrisp）

- 仓库：`D:/dev/projects/gitee/mangocrisp`，目标目录 `src/code/taybct/3.5.x/release/`。
- 文件名 `<version>.md`；frontmatter 仿既有版本：

```yaml
---
shortTitle: 3.5.6
title: 3.5.6
description: Spring-Taybct 发布版本 3.5.6
icon: "mingcute:version-fill"
date: 2026-12-24
category:
  - 版本发布
tag:
  - 发布日志
  - Spring-Taybct
# 指定当前页面在侧边栏或目录中的排序
order: -12
dir:
  order: -12
---
```

（`category`/`tag` 取值以相邻旧版本为准；`order`/`dir.order` 新版本递减：如 3.5.3=-9、3.5.4=-10、3.5.5=-11、3.5.6=-12。）

- 开头版本基线按各仓库实际 `gradle.properties` 写 Spring Boot / Spring Cloud 版本，同一版本下 tools/cloud 与 single 可能不同；禁止照抄上一版本。
- 正文结构：`主要更新 / 工具包 / 微服务框架 / 单体框架 / 数据库结构变化 / 升级说明`，内容来自各项目发布日志。
- 顺带检查历史版本是否缺失，如有可在用户同意时补齐。
- 构建与发布：
  ```bash
  cd D:/dev/projects/gitee/mangocrisp
  NODE_OPTIONS=--max-old-space-size=8192 pnpm run docs:build
  git add src/code/taybct/3.5.x/release/<version>.md
  git commit -m "docs: 新增 <version> 发布日志"
  git push origin main && git push gitcode main && git push github main
  ```
- 等待 GitHub Actions：`GET https://api.github.com/repos/mangocrisp/mangocrisp.github.io/actions/runs?per_page=5`，确认「部署文档」与「pages build and deployment」均 `completed/success`。
- 线上验证：`https://mangocrisp.github.io/code/taybct/3.5.x/release/<version>.html` 返回 200 且含关键文本（如版本标题、archetype 坐标），目录页出现该版本链接。
