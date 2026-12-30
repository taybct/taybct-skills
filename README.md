# taybct-skills

taybct 的 WorkBuddy / AI Agent 技能集合，采用 **一个仓库多个技能（monorepo）** 的方式统一管理、版本化与分发。

- 仓库地址：<https://gitee.com/taybct/taybct-skills>
- 许可证：[Apache License 2.0](./LICENSE)

## 技能清单

| 技能 | 作用 | 典型触发场景 | 入口 |
|------|------|--------------|------|
| [java-doc-checker](./skills/java-doc-checker/SKILL.md) | JavaDoc 生成检查与修复（注释/注解/HTML/引用/编码/构建配置）：只读检查 → 新建修复分支 → 分支内修复与验证 → 同步远端基线 → 合并回基线分支 | 检查或修复 JavaDoc 生成报错与警告、doclint 报错、@param/@return/@throws 缺失、HTML 标签不闭合、@link/@see 引用失效、注解与文档冲突、中文乱码 | `skills/java-doc-checker/` |
| [license-compliance](./skills/license-compliance/SKILL.md) | 开源许可证与版权合规审计、修复（LICENSE / NOTICE / 源码文件头 / 复制代码归属 / THIRD-PARTY / 打包产物许可） | 检查或修复项目的 LICENSE、版权声明、Apache 2.0 规范、NOTICE、THIRD-PARTY 清单、版权链接与开发者邮箱统一（口语里说的“版本问题”也算） | `skills/license-compliance/` |
| [spring-boot-maven-archetype](./skills/spring-boot-maven-archetype/SKILL.md) | 通过 Maven Archetype 脚手架创建可运行的 Spring Boot 工程 | 新建 Spring Boot 项目 / 生成工程骨架 / `mvn archetype:generate` / 指定 groupId、包名、Java 与 Spring Boot 版本 | `skills/spring-boot-maven-archetype/` |
| [spring-taybct-manager](./skills/spring-taybct-manager/SKILL.md) | spring-taybct 项目经理/技术负责人角色的业务开发统一入口与路由：整合 init（初始化跑通）、code-maker（需求生成前后端/建表/权限/需求变更/预览）、MybatisX-maker（已有表纯后端 12 文件 CRUD 与规范检查）、upgrader（框架与前端底座升级）、packaging-tool（前后端打包与部署交付文档）、uninstaller（按 init 台账删除项目并清理 AI 安装的环境与配置、保留用户原有环境）6 个业务开发与生命周期技能；只做意图识别、子技能分发、缺失检查与按需安装引导、跨阶段上下文交接，不重复实现子技能逻辑（不含 release 发版及独立 JavaDoc / 许可证 / 普通 Spring Boot 脚手架） | 开发 spring-taybct / taybct 项目但不确定用哪个子技能 / 希望统一入口统筹开发全流程 / 跨阶段连续开发（初始化后写业务、升级后做功能、做完后打包、不用后卸载清理） / 检查并按需安装 taybct 业务开发子技能 / `spring-taybct-manager` | `skills/spring-taybct-manager/` |
| [spring-taybct-code-maker](./skills/spring-taybct-code-maker/SKILL.md) | spring-taybct 组合代码生成与运行演示闭环（衔接 spring-taybct-init）：支持文字、Word(.doc/.docx)、图片原型/流程图、Excel、PDF（含扫描件）多格式业务需求解析与视觉识读，梳理字段与编号业务规则；模块落点遵循“默认 business/run 放通用小需求、大需求按文档标题或语义细分大类”，优先复用已有业务模块，cloud 以 `module-business` 为模板新建独立业务微服务模块（自动分配端口、挂载构建，每模块检查网关路由配置与 knife4j OpenAPI 聚合配置），single 在 `module-system` 同级的 `modules` 目录下新建非启动 jar 子模块并检查 `application-taybct.yml` 的 `taybct.serve` 请求前缀配置（自动同步 Controller 映射），前端 `modulePath`、接口权限 `url_perm` 前缀与重启范围（网关改动时含网关重启）随模块精准联动；生成前后端业务代码的同时生成正式建表 SQL 代码落盘项目 `sql/business/` 并自动读取后端数据库配置（dynamic primary、ENC(...) SM4 自动解密）建业务表、插测试数据；同步配置菜单（`sys_menu`）与接口访问权限（`sys_permission` 的 `url_perm`/`btn_perm` + `sys_role_permission` 角色授权 + Redis 权限缓存刷新）；后续需求变更支持增量同步改表结构（加列/改名保数据/改精度长度/授权删列前备份）与刷写存量数据、upsert 测试数据、同步接口权限并输出迁移与回滚 SQL，再基于自动备份 diff 合并业务代码 → 编译验证 → cloud 保 4 基础服务精准重启本次涉及模块（single 重启唯一后端）+ 重启前端 → 浏览器预览 | 在 taybct 项目里按需求或需求文档（Word/图片/Excel/PDF）生成前后端功能与表代码并跑起来 / 大需求按业务大类拆分或新建业务模块 / 按后端配置生成业务表和测试数据 / 配置菜单和接口访问权限 / 后续需求变更同步修改表结构和数据并更新业务代码 / 接着 spring-taybct-init 初始化的项目做业务功能 | `skills/spring-taybct-code-maker/` |
| [spring-taybct-init](./skills/spring-taybct-init/SKILL.md) | spring-taybct 项目初始化与本地启动闭环：按需安装 Docker、JDK 21、Python、Git、Maven、Node、nvm；选择 cloud（微服务）/ single（单体）、源码来源（Gitee 克隆保留更新源 / Maven archetype 生成）与框架版本（默认最新，可选历史版本如 3.5.5）；支持私有前端模板仓库 token 拉取或本地前端；执行 init → run → verify；全程用 `ai_record.py` 记录 AI 操作台账（基线 vs AI 新增），供后续清理还原依据 | 初始化 taybct 项目 / 本地启动 cloud 或 single / 从零安装 Docker 与 Java 环境 / 用 archetype 生成 taybct 项目 / 用指定版本初始化 / 启动前端并跑通 verify / 查看 init 操作台账 | `skills/spring-taybct-init/` |
| [spring-taybct-uninstaller](./skills/spring-taybct-uninstaller/SKILL.md) | 按 `spring-taybct-init` 的 AI 操作台账（`~/.taybct/ai-records/` 与 `.taybct/ai-record.json`）删除/卸载 init 安装的项目，并清理台账记录由 AI 安装的环境组件（Java/Docker/Maven/nvm/Node 等）、init 启动的 Docker 中间件容器/网络与可选卷/镜像、`daemon.json` 镜像源配置、init 新建/修改的配置文件与克隆前端目录；严格只清「有记录 + AI 新增 + 非基线原有」的内容，用户原有工具/容器/目录/前端/配置一律保护；默认只读输出「待清理 + 严格保护 + 人工跟进」计划，确认范围后才执行 | 删除 taybct 项目 / 卸载 spring-taybct-init 安装的项目 / 删除项目并把 init 装的环境一起清掉 / 删除项目并还原环境 / 清理 init 创建的 Docker 容器与镜像源配置 / `spring-taybct-uninstaller` | `skills/spring-taybct-uninstaller/` |
| [spring-taybct-MybatisX-maker](./skills/spring-taybct-MybatisX-maker/SKILL.md) | 按项目内 MyBatisX 模板（Controller-Service-Mapper-MP3，已固化 12 条规则）从数据库表生成整套后端 CRUD 代码（domain、controller、service 接口/实现、mapper 接口/XML、Add/Update/QueryDTO、QueryBody、POI 导入/导出，共 12 个文件）；自动执行阿里巴巴 Java 规范排版与 12 条规则检查，再由 AI 按复核清单逐项复核、修复并完成编译验证 | 用 MyBatisX 生成代码 / 按模板生成 CRUD / 生成 t_xxx 的 domain、controller、service、mapper、DTO / 生成后按阿里规范排版并检查 / 指定表重建后端代码 | `skills/spring-taybct-MybatisX-maker/` |
| [spring-taybct-packaging-tool](./skills/spring-taybct-packaging-tool/SKILL.md) | Spring Boot / TayBct 项目打包与交付：询问项目路径，双构建默认 Gradle、复用已有打包配置或按分支规约补齐；询问是否将源码打进可执行 jar 与 resources 排除项、是否打包前端（选是再按 `config.json` 等配置选择打包配置，前端 dist+zip 与 jar 一起交付）；手动部署时再询问是否交付 `*-sources.jar`；按手动/Docker/自定义包仓库/自定义方式交付，并始终生成完整部署方案文档（环境、中间件、启动脚本、前端部署方案与注意事项） | 打包项目 / 打 jar 包 / 打包前端 / config.json 打包配置 / 前端 dist / 构建产物 / 排除 resources 文件 / 手动部署 / 发送到 Docker 或自定义包仓库 / 生成部署文档 | `skills/spring-taybct-packaging-tool/` |
| [spring-taybct-release](./skills/spring-taybct-release/SKILL.md) | taybct 框架版本发布（tools → cloud / single）：先问发布模式——仅本地测试（版本同步、本地安装、archetype 与示例验证，不推远端/不上 Central/不写日志）或正式发线上（Maven 中央仓库上传与校验、archetype 发布、tag 与多平台 Release、博客发布日志）；分支收口后必过开源协议与 JavaDoc 两道门禁（复用 license-compliance / java-doc-checker），线上发布收尾清理分支规约临时分支并切回 dev / cloud / single | 发版 / 本地发布 / 本地测试 / 升版本号 / 发布到 Maven 中央仓库 / 打 tag 与写 Release 发布日志 / 更新博客发布日志 | `skills/spring-taybct-release/` |
| [spring-taybct-upgrader](./skills/spring-taybct-upgrader/SKILL.md) | 升级已有的 spring-taybct cloud / single 项目到新版框架：覆盖 git 克隆与 Maven archetype 两种来源，提供「git 上游 tag 合并」「双版本 archetype 同坐标三方合并」「生成新版干净项目迁移」三条路线；补齐 `taybct.py upgrade` 管不到的模板工程文件演进与跨线半自动升级；SQL 与 Nacos 变更先出差异清单、确认后执行；可选同步升级前端底座（先询问，自动识别或二选一确认 gx-web-monorepo-template / vue-pure-admin，按 Gitee Release 与分支最新状态选目标合并）；全程新建分支隔离并完成验证闭环 | 升级 taybct 项目 / cloud/single 升到新版本 / taybct 框架版本更新 / archetype 生成的项目升级框架 / 合并 spring-taybct 新版模板 / 同步升级前端底座 | `skills/spring-taybct-upgrader/` |

> 每个技能目录下的 `SKILL.md` 是唯一入口：YAML front matter 中的 `name` 与 `description` 决定技能的加载与触发；`references/` 按需读取，`scripts/` 为可执行脚本，`assets/` 为模板资源。

## 目录结构

```text
taybct-skills/
├── README.md                       # 本文件：技能清单与使用说明
├── LICENSE                         # Apache License 2.0 全文
├── NOTICE                          # 版权与许可声明
├── .gitignore
└── skills/
    ├── java-doc-checker/
    │   ├── SKILL.md                # 技能入口（红线、检查与修复分支流程）
    │   ├── scripts/
    │   │   ├── run_javadoc_check.py # JavaDoc 生成检查与诊断报告（Markdown/JSON）
    │   │   └── git_flow.py          # 基线推断、建分支/同步远端/合并回基线辅助
    │   └── references/
    │       ├── javadoc-diagnostics.md # 注释/注解/编码/构建配置问题分类与修复手册
    │       └── branch-policy.md       # 基线分支映射、分支命名与合并规约
    ├── license-compliance/
    │   ├── SKILL.md                # 技能入口（front matter + 工作流程）
    │   ├── scripts/
    │   │   ├── audit_license.py    # 多仓库许可证合规审计
    │   │   └── apply_headers.py    # 补齐源码 Apache 2.0 文件头
    │   └── references/
    │       ├── checklist.md
    │       ├── apache-2.0-obligations.md
    │       ├── file-header.txt
    │       ├── notice-template.md
    │       └── modifications-template.md
    ├── spring-boot-maven-archetype/
    │   ├── SKILL.md
    │   ├── scripts/
    │   │   └── create_spring_boot_project.py
    │   ├── assets/
    │   │   └── spring-boot-starter-archetype/   # 内置 Maven archetype 模板
    │   └── references/
    │       ├── customizing-archetype.md
    │       └── troubleshooting.md
    ├── spring-taybct-code-maker/
    │   ├── SKILL.md                # 技能入口（多格式需求解析 → 大类模块拆分/复用 → 分支 → 生成建表 SQL 代码+读配置建表+测试数据+CRUD → 业务规则定制 → 后续需求增量改表/改数据/合并代码 → 重启 → 预览）
    │   ├── scripts/
    │   │   ├── module_manager.py     # 模块盘点/复用/新建（cloud 模板克隆+网关路由与 knife4j 检查；single modules 下与 module-system 同级建子模块+application-taybct 前缀检查）与分组拆分
    │   │   ├── extract_requirements.py # 多格式需求提取（Word/Excel/PDF/图片/txt，含 Office COM 与 WinRT 扫描页渲染回退）
    │   │   ├── db_config.py          # 后端数据源配置发现、SM4 解密 ENC(...)、列结构详情与统一 DB 执行器
    │   │   ├── prepare_database.py   # 幂等建业务表与业务测试数据生成插入
    │   │   ├── migrate_schema.py     # 后续需求增量改表结构+数据刷写+种子 upsert（dry-run 预览/自动备份/迁移与回滚 SQL）
    │   │   ├── resolve_templates.py  # 解析/拉取缓存 MyBatisX 后端与前端 ftl 模板目录
    │   │   ├── spec_to_model.py      # 需求 JSON → model.json + 建表 DDL（PG/MySQL/SQLite，含精度与索引）
    │   │   ├── gen_backend.py        # 后端 12 文件 CRUD 生成流水线（建表 SQL 落盘 sql/business/建表/种子/排版/检查/覆盖自动备份/编译）
    │   │   ├── gen_frontend.py       # 前端基础 CRUD 生成（优先遵循底座 AGENT.md/AGENTS.md；无规范时走 ftl 模板并修复缺陷、注入 modulePath、覆盖自动备份）
    │   │   ├── agent_rules.py        # 前端底座 AGENT.md/AGENTS.md 查找、引用文档/技能/类型检查命令提取与架构档案识别
    │   │   ├── gen_frontend_biz.py   # 按 AGENT.md biz 契约架构生成 biz model/api 工厂/桶导出/端侧薄壳/GxSearch+GxPaginationTable 页面
    │   │   ├── restart_services.py   # cloud 保 4 基础服务精准重启本次目标模块（支持多模块及 --restart-gateway）/ single 重启 / 前端重启
    │   │   ├── menu_sql.py           # 生成菜单(sys_menu)+接口权限(sys_permission)+角色授权 SQL 并支持 --apply 写库与刷新 Redis 权限缓存
    │   │   ├── common.py             # 公共工具（进程/端口/包路径/构建探测）
    │   │   └── java/RenderFrontend.java # 前端 FreeMarker 渲染器（跳过 Java domain.ftl）
    │   └── references/
    │       ├── requirement-inputs.md  # 多格式需求提取与视觉识读、spec/seed/规则清单模板
    │       ├── database-and-seed.md   # 后端数据库配置自动发现、SM4 解密与测试数据规范
    │       ├── schema-evolution.md    # 后续需求表结构/存量数据/测试数据/接口权限/前后端代码同步演进规范
    │       ├── menu-and-permission.md # 菜单(sys_menu)与接口权限(sys_permission/sys_role_permission)模型、url_perm 规则与权限缓存刷新
    │       ├── module-splitting.md   # 大需求按业务大类复用或新建模块规范、module-plan.json 与多模块全流程命令
    │       ├── templates-and-paths.md   # 模板变量、模块落点、端口与网关路由前缀说明
    │       └── business-customization.md # 业务扩展编码规范与 Git 分支规约
    ├── spring-taybct-init/
    │   ├── SKILL.md                # 技能入口（选择流程、红线、阶段总览、AI 留痕规则）
    │   ├── scripts/
    │   │   ├── check_env.py        # 只读环境探测（Docker/JDK 21/Python/Git/Maven/Node/nvm/前端）
    │   │   ├── install_env.py      # 按系统安装缺失组件（默认只打印计划，--record 留痕）
    │   │   ├── ai_record.py        # AI 操作台账：baseline 基线、scan-init 对比、show、cleanup-plan、list
    │   │   ├── docker_mirror.py    # Docker 国内镜像源顺序探测与备份写入（--record 留痕）
    │   │   ├── clone_frontend.py   # 用 token 拉取私有前端模板仓库（token 不落盘，--record 留痕）
    │   │   ├── setup_frontend_env.py # 通过 nvm 安装/切换项目所需 Node 并激活包管理器
    │   │   ├── create_project.py   # 按注册表 git 克隆或 Maven archetype 生成项目（支持 --framework-version）
    │   │   ├── list_versions.py    # 列出可选框架版本（git tag / archetype 版本）
    │   │   └── frontend_info.py    # 探测本地前端文件夹（包管理器/端口/代理/Node 版本）
    │   └── references/
    │       ├── projects.json       # 项目注册表（cloud/single，后续项目在此追加）
    │       ├── environment.md      # Windows/macOS/Linux 环境安装与验证
    │       ├── workflow.md         # 创建、init 顺序、run、前端、verify、升级
    │       └── troubleshooting.md  # 常见问题与排查
    ├── spring-taybct-uninstaller/
    │   ├── SKILL.md                # 技能入口（红线、只读计划→确认范围→执行→复核四阶段、保护用户原有环境）
    │   ├── scripts/
    │   │   └── uninstall.py        # 按 init 台账生成只读清理计划并在确认后执行（三重保护校验、幂等、报告与台账归档）
    │   └── references/
    │       └── safety-and-ledger.md # 台账字段与清理映射、daemon.json 三分支策略、sudo/UAC/共享环境等边界说明
    ├── spring-taybct-MybatisX-maker/
    │   ├── SKILL.md                # 技能入口（红线、确认参数 → 生成流水线 → AI 复核 → 交付）
    │   ├── scripts/
    │   │   ├── run.py              # 总控：模板校验 → 读库 → 渲染 → 排版 → 检查 → 可选编译验证
    │   │   ├── dump_model.py       # 读取 PG/MySQL 表元数据生成 model.json
    │   │   ├── emit_model.py       # 由 model.json 生成 FreeMarker 数据类 ModelData.java
    │   │   ├── java/Render.java    # FreeMarker 按 12 个 ftl 1:1 渲染 12 个文件
    │   │   ├── format.py           # 阿里规范排版（Javadoc/import/JDT/超长注解折行/XML 缩进）
    │   │   ├── java/JdtFmt.java    # Eclipse JDT 代码格式化器
    │   │   ├── check_rules.py      # 12 条规则 + 排版自动检查，输出 check-report.md
    │   │   ├── check_template.py   # 校验模板是否固化 12 条规则
    │   │   └── prepare_deps.py     # 下载缓存 FreeMarker 2.3.33 与 JDT 3.33.0 依赖
    │   └── references/
    │       ├── rules.md            # 12 条固化规则、继承判定、类型映射、产物路径与模板变量
    │       ├── ai-review.md        # 生成后 AI 复核清单、WARN/语义问题处理与复查命令
    │       ├── template-rules.md   # 模板固化要求（check_template 失败时按此修复 ftl）
    │       └── alibaba-format.md   # 排版流水线、JDT 配置、STYLE 校验项与依赖缓存
    ├── spring-taybct-packaging-tool/
    │   ├── SKILL.md                # 技能入口（红线、阶段 0–6 流程）
    │   ├── scripts/
    │   │   ├── inspect_project.py      # 只读探测构建工具/配置/资源/文档/Git 基线
    │   │   ├── build_package.py        # Gradle 优先打包、配置检查与产物收集
    │   │   ├── build_frontend.py       # 前端 config.json/env/script 配置探测、构建与 dist+zip 收集
    │   │   └── generate_deploy_doc.py  # 生成完整部署方案 Markdown（含前端部署章节）
    │   └── references/
    │       ├── build-config.md         # Maven/Gradle 打包配置补齐模板
    │       ├── frontend-packaging.md   # 前端 config.json/.env/脚本打包配置与产物定位细则
    │       ├── deploy-guide.md         # 环境/中间件/启动脚本/前端部署/注意事项
    │       └── docker-and-registry.md  # Docker 与自定义包仓库交付细则
    ├── spring-taybct-manager/
    │   ├── SKILL.md                # 技能入口（6 个业务开发与生命周期子技能路由矩阵、歧义澄清、缺失安装引导与交接红线）
    │   ├── scripts/
    │   │   └── skill_hub.py        # 子技能只读安装检查与按需稀疏拉取安装（--force 覆盖自动备份到技能目录外）
    │   └── references/
    │       └── routing-playbook.md # 话术速查、跨阶段交接检查清单、组合剧本与安装/降级执行排查
    ├── spring-taybct-release/
    │   ├── SKILL.md                # 技能入口（红线、阶段总览）
    │   ├── scripts/
    │   │   ├── archetype_postprocess.py   # 加工 archetype 生成产物
    │   │   ├── pg_to_sqlite.py            # PostgreSQL → SQLite 转换
    │   │   ├── nacos_export_config.py     # 导出 Nacos 配置到 nacos-config.zip
    │   │   └── create_release.py          # 三平台 Release 创建/更新（GitCode 自动 latest）
    │   └── references/
    │       ├── release-steps.md            # 阶段 0–9（含 1.5）详解
    │       ├── compliance-gates.md         # 阶段 1.5 开源协议与 JavaDoc 门禁细则
    │       ├── project-matrix.md           # 仓库/远端/分支/模块/端口矩阵
    │       ├── local-testing.md            # 环境探测、启动与关闭
    │       ├── archetype-and-central.md    # archetype 与 Maven 中央仓库
    │       ├── releases-and-blog.md        # 发布日志、tag、Release API、博客
    │       └── troubleshooting.md          # 已知坑与排查
    └── spring-taybct-upgrader/
        ├── SKILL.md                # 技能入口（10 条红线、git / archetype 后端升级路线、前端底座同步升级与验证闭环）
        ├── scripts/
        │   ├── upg_common.py           # 后端公共工具（pom 解析、文件遍历排除规则、输出规范）
        │   ├── inspect_project.py      # 只读探测来源模式、当前版本、坐标/包名、git 状态
        │   ├── release_meta.py         # 查询远端 tag / Maven Central 版本，拉取并合并官方 changelog
        │   ├── prepare_branch.py       # 建升级分支、可选 init-git、同步远端基线、配置 upstream 合并 tag
        │   ├── generate_pair.py        # 按项目同坐标生成旧/新 archetype 参照工程
        │   ├── three_way_apply.py      # 三方合并模板差异（backend/frontend 双预设，保护密钥/.env.local、写前备份）
        │   ├── migration_diff.py       # 汇总迁移项、SQL 与 nacos-config.zip 差异清单
        │   ├── apply_confirmed.py      # 用户确认后执行 Nacos 配置发布（带备份）与 SQL 迁移
        │   ├── fe_common.py            # 前端公共模块（上游缓存仓库、token 脱敏、blob 哈希基线匹配、快照导出）
        │   ├── inspect_frontend_base.py # 只读识别前端底座类型（证据打分，无法判断时给出二选一选项）
        │   ├── frontend_release.py     # 分析前端底座 Gitee Release / tag / 分支新旧状态与基线差异
        │   └── upgrade_frontend.py     # 执行前端底座升级（git-merge 或快照三方合并，安装与构建验证）
        └── references/
            ├── projects.json           # cloud/single 与两个前端底座的注册表、验证脚本与保护规则
            ├── migration-playbook.md   # 跨线手工校准、tag 快照导出、冲突处理与回滚手册
            └── frontend-base-upgrade.md # 前端底座官方约定、Release/分支判断、pnpm 版本差异与冲突细则
```

## 安装与使用

技能以目录为单位安装：把 `skills/<技能名>/` 整个目录复制到 WorkBuddy 的技能目录即可。

| 安装范围 | 存放路径 | 说明 |
|----------|----------|------|
| 用户级（推荐） | `~/.workbuddy/skills/<技能名>/` | 当前用户所有项目可用 |
| 项目级 | `<项目>/.workbuddy/skills/<技能名>/` | 仅该项目可用，可随项目提交共享 |

**克隆仓库**

```bash
git clone https://gitee.com/taybct/taybct-skills.git
```

**安装全部技能（Windows PowerShell）**

```powershell
$src = ".\taybct-skills\skills"
$dst = "$HOME\.workbuddy\skills"
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Get-ChildItem $src -Directory | ForEach-Object {
    Copy-Item $_.FullName -Destination $dst -Recurse -Force
}
```

**安装全部技能（bash / Git Bash）**

```bash
mkdir -p ~/.workbuddy/skills
cp -r taybct-skills/skills/* ~/.workbuddy/skills/
```

只装某一个技能时，把 `<技能名>` 换成上表中的目录名（如 `license-compliance`）单独复制即可。安装后新开对话，直接描述任务（或 `@技能名`）即可触发。

**更新技能**

```bash
cd taybct-skills
git pull
# 再执行上面的复制命令覆盖到 ~/.workbuddy/skills/
```

## 新增技能

1. 在 `skills/` 下新建目录，目录名用 kebab-case（与 `SKILL.md` 的 `name` 保持一致）。
2. 编写 `SKILL.md`：front matter 至少包含 `name`、`description`（写清“什么时候用 + 能做什么 + 不适用什么”）；正文写流程与约束。
3. 大段知识拆到 `references/`，可执行逻辑放 `scripts/`（仅依赖标准库优先），模板资源放 `assets/`。
4. 更新本 README 的「技能清单」。
5. 提交：`feat(skills): add <技能名>`。

## 许可证

本项目采用 [Apache License 2.0](./LICENSE) 许可，版权归 taybct 所有，详见 [NOTICE](./NOTICE)。
