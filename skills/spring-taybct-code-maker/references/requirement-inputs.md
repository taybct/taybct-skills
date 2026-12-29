# 多格式业务需求输入解析与结构化梳理规范

当用户的业务需求不是一句话文字，而是以 **Word、图片、Excel、PDF、txt/md** 或其组合上传时，必须先按本规范提取与视觉识读全部材料，再进入建表与代码生成阶段。

## 1. 支持的输入格式与提取原理

脚本：`scripts/extract_requirements.py`（Python 标准库为主，第三方工具缺失时自动降级，无需强制 pip 安装库）。

| 输入类型 | 扩展名 | 提取方式（已实测） | AI 后续动作 |
|---|---|---|---|
| 纯文本/标记 | `.txt` `.md` `.json` `.yaml` | 自动识别编码（utf-8/gb18030 等）转 UTF-8 Markdown | 用 `Read` 阅读 |
| Word 新版 | `.docx` | 优先 Pandoc `-t gfm --wrap=none --extract-media` 保留表格并导出全部内嵌图；Pandoc 不可用回退标准库 `zipfile+XML` 解析段落/表格/媒体 | 读 Markdown + 用 `ViewImage` 查看内嵌图 |
| Word 旧版 | `.doc` | Windows 下用 Office/WPS COM（`Word.Application`/`KWPS.Application`，`-EncodedCommand` 传参支持中文路径）只读静默转 `.docx` 再走上述流程；回退 LibreOffice | 同上；若转换失败按提示让用户另存为 `.docx` |
| Excel | `.xlsx` | 标准库解析所有 Sheet（共享字符串/内联字符串/公式缓存值），每 Sheet 完整导出 UTF-8 CSV + Markdown 前 60 行预览；自动识别“字段定义/数据字典”类 Sheet | 读 Markdown，行数超预览时 `Read` 对应 CSV 核对完整字段 |
| Excel 旧版 / CSV | `.xls` `.csv` `.tsv` | `.xls` 用 Excel/WPS COM（`Excel.Application`/`KET.Application`）转 `.xlsx` 再解析；`.csv` 支持分隔符嗅探与 GBK 编码 | 同上 |
| PDF（文字型） | `.pdf` | 优先内置 `workbuddy-pdf` CLI `-f md --image-dir` 提取 Markdown 与内嵌图，并统一转存为 UTF-8；非空白字符过少（<200，疑似扫描/图片型）或提取失败时自动追加渲染整页 PNG | 读 Markdown；若有页面图必须用 `ViewImage` 逐页核对 |
| PDF（扫描件/纯图） | `.pdf` | `workbuddy-pdf` 提取失败或文字稀薄时：先试 `-f png`，失败自动回退 **Windows 10/11 原生 WinRT `Windows.Data.Pdf`（`LoadFromStreamAsync`）** 渲染整页 PNG（离线、无 OCR 依赖、支持中文路径） | **必须用 `ViewImage` 逐页查看所有 `pageImages`**，识读文字、字段表、流程与原型标注 |
| 图片 | `.png` `.jpg` `.jpeg` `.webp` `.bmp` `.gif` | 直接复制到 `images/` 并列入 `allImagesForVision`（不按大小过滤，用户特意上传的小图标/按钮说明也保留） | **必须用 `ViewImage` 逐张查看**，识读原型字段、按钮、流程节点、表结构截图 |

其它约定：
- 自动跳过 Office 临时锁文件（`~$` 开头）。
- 目录输入默认不递归，加 `--recursive` 递归子目录；同时传入目录和文件会自动去重。
- 支持文件路径带引号、`file:///C:/...` URL（自动 URL 解码）。

## 2. 标准调用命令

工作目录建议统一放在后端项目外的缓存目录（不污染业务 Git 仓库），例如：
`<后端项目根>/.workbuddy-cache/...` 或 `~/.workbuddy/.cache/spring-taybct-code-maker/work/<模块名>/`（推荐后者，与 `gen_backend.py` 默认 `work_dir` 一致）。

```bash
# 单个或多个文件混传（Windows Git Bash 建议加 MSYS_NO_PATHCONV=1，路径加双引号）
MSYS_NO_PATHCONV=1 python <skill>/scripts/extract_requirements.py \
  --out-dir <工作目录>/req-extract \
  "D:/docs/图书管理系统需求说明书.docx" \
  "D:/docs/字段字典.xlsx" \
  "D:/docs/原型列表页.png" \
  "D:/docs/审批流程.pdf"

# 或直接给一个需求资料文件夹（可选 --recursive 递归）
MSYS_NO_PATHCONV=1 python <skill>/scripts/extract_requirements.py \
  --input-dir "D:/docs/图书项目资料" --out-dir <工作目录>/req-extract

# PDF 参数：
#   --pdf-mode auto   （默认）文字充足走 Markdown；扫描件/文字过少自动渲染 PNG
#   --pdf-mode pages  强制每页渲染 PNG 交给视觉模型查看（对版式复杂、图表多的需求 PDF 推荐）
#   --pdf-mode text   只提取文字与嵌入图，不渲染整页图
```

运行结束读取输出 JSON 中的 `manifest` 文件，核心字段：

- `allMarkdownFiles`：全部提取出的 UTF-8 Markdown 文本文件路径。
- `allCsvFiles`：Excel/CSV 每个 Sheet 的完整 CSV 路径。
- `allImagesForVision`：去重后的全部待视觉识读图片绝对路径（内嵌原型图、PDF 嵌入图、上传图、PDF 渲染页图）。
- `files[].notes`：每个文件的提取说明（如是否为字段定义表、是否走了扫描件渲染回退、跳过了哪些小图标等）。
- `warnings`：未能处理的文件及原因（AI 必须阅读并处理，例如提示用户补传或转换格式，不能默默忽略后继续）。

## 3. AI 识读红线（防止漏掉文档里的核心需求）

1. **文本与图片缺一不可**：必须先用 `Read` 阅读全部 `allMarkdownFiles`（以及必要的 CSV），再用 **`ViewImage` 逐张查看 `allImagesForVision` 中的图片**。
   - 严禁只凭图片文件名或 Markdown 中的文字臆测原型/流程图内容。
   - 图片较多时**分批读取**（每批 5–10 张），读完后在脑内/笔记中汇总每张图的来源与关键信息，直到全部覆盖。
   - 若图片中有带批注的字段框、按钮名称、下拉字典项、表头列顺序、必填星号 `*`、弹窗/抽屉交互，都要记录下来。
2. **扫描 PDF 页图**是唯一的原始信息源（文字层为空），每一页 `pageImages` 都必须看，不能只看第 1 页。
3. **大文件/长文档**：Markdown 很长时分段 `Read`（offset/limit）读完关键章节（数据字段、业务规则、流程说明、接口说明、非功能要求中的业务约束）；Excel 预览行数不够时读 CSV 或按关键词 `Grep` CSV 定位。

## 4. 多来源融合与三份标准产物

用户可能**同时给了文字补充 + 多份附件**。优先级原则：
- **用户在对话里最新明确提出的要求 > 文档/图片中的旧描述**。
- 同一字段在多份材料中出现冲突（如 Excel 里长度 32，Word 里写 64；或原型图有“库存预警值”字段但 Word 没提）→ 汇总到「待确认项」向用户指出差异并确认，不要静默丢掉一方信息。
- 能从原型图看出的字段（如搜索栏的“入库日期起止”）应同步补充到后端查询字段/业务查询接口设计中。

梳理后在 `<工作目录>/` 下形成三份产物（若命中大需求按大类拆分条件，另加第 4 份 `module-plan.json`，格式见 `references/module-splitting.md`）：

### 产物 1：`spec.json`（传给 `gen_backend.py --spec`）

```json
{
  "tables": [
    {
      "tableName": "t_book",
      "remark": "图书信息",
      "fields": [
        {"name": "title", "type": "string", "length": 128, "remark": "书名", "nullable": false},
        {"name": "isbn", "type": "string", "length": 32, "remark": "ISBN编号"},
        {"name": "price", "type": "decimal", "remark": "单价"},
        {"name": "status", "type": "int", "remark": "状态：0草稿 1已上架 2已下架"},
        {"name": "publishDate", "type": "date", "remark": "出版日期"}
      ]
    }
  ]
}
```

- `type` 支持：`string`/`varchar`、`char`、`text`、`int`/`integer`、`long`/`bigint`、`decimal`/`bigdecimal`、`double`、`float`、`date`、`datetime`/`timestamp`、`time`、`boolean`、`json`/`object`、`bytes`。
- 金额/单价类 `decimal` 建议显式写 `"precision": 12, "scale": 2`（默认 `18,2`）；表级可加 `"indexes": [{"name": "idx_...", "columns": ["status"], "unique": false}]`。
- **业务大类归属（可选）**：大需求拆分时可在表对象上写 `"module": "erp"`（英文模块短标识，不加 `module-` 前缀；也可写 `"business"` 或 single 的 `"run"` 落默认模块）。`module_manager.py split` 会优先按 `module-plan.json` 的 `tableNames` 显式分组，未显式分配的表再按此 `module` 字段分组，都未写的落入默认模块。
- 若是**后续需求变更**改表：字段改名务必写 `"renamedFrom": "旧列名"`（保留存量数据），新增必填字段建议写 `"defaultValue"` 用于存量回填；完整演进流程见 `references/schema-evolution.md`。
- `nullable` 默认 `true`（文档标必填或原型带 `*` 的字段设 `false`）。
- 主键默认自动补 `id`（Long 型）；审计字段（`create_user/create_time/update_user/update_time/is_deleted/unique_key`）自动补齐，不要在 `fields` 里重复手写（除非数据库已有表有特殊定义）。
- 字典/枚举值可写进 `remark`（如 `状态：0草稿 1已上架`），测试数据生成器会自动从 `remark` 提取 `0/1` 等枚举值循环填充，让演示数据状态分布符合业务。
- 若数据库已有对应表，改用 `--tables t_xxx` 读真实表元数据；若是已有业务表跟随后续需求改字段，用完整 `spec.json` + `migrate_schema.py`（见 `schema-evolution.md`）。

### 产物 2：`seed.json`（传给 `gen_backend.py --seed-file`）

按业务语义编写的示例数据（键为表名，值为对象数组；行内键名支持驼峰 `fieldName` 或下划线 `columnName`）：

```json
{
  "t_book": [
    {"title": "三体", "isbn": "9787536692930", "price": 68.0, "status": 1},
    {"title": "活着", "isbn": "9787530215593", "price": 45.0, "status": 1}
  ]
}
```

- **根据需求文档/Excel/原型里的真实样例数据来编**：文档给了示例就优先用文档的示例值；没给时编写 5–10 条贴近业务场景的中文真实感数据（避免 `test1`/`abc` 这类无意义假数据）。
- 只需写业务字段，不必手写 `id`/`create_time`/`is_deleted`/`unique_key`（脚本自动生成唯一 Long id、审计字段并填 `is_deleted=0`、`unique_key=0`）。
- 若某表需要预置特定编码/状态（如字典项、默认分类），在这里写全，未写全的剩余条数由脚本智能补齐。

### 产物 3：`requirement-summary.md`（业务需求总账，贯穿后续编码与验收）

推荐结构：

```markdown
# <功能名称> 需求理解与实现对照表

## 1. 需求来源清单
- 用户补充文字：……
- 文档：图书管理需求说明书.docx（字段表 1 张、业务规则 5 条）、原型列表页.png 等

## 2. 数据模型与字段字典
| 表名 | 表说明 | 关键字段（含类型/长度/必填/枚举） | 来源 |
|---|---|---|---|

## 3. 页面与交互要求
- 查询区：哪些查询条件（精确/模糊/区间/下拉字典）、重置/搜索行为
- 列表区：列展示、排序、状态标签颜色、操作列按钮
- 表单/详情：弹窗或抽屉、控件类型（日期选择、数字输入、富文本等）、联动校验

## 4. 业务规则清单（编号必写 R01、R02…）
- [ ] R01：ISBN 全局唯一，新增/修改时重复提示“ISBN 已存在”（来源：Word 第3节 / 规则R01）
- [ ] R02：只有“草稿(0)”状态的图书可编辑和删除，已上架(1)不可直接删除（来源：需求说明书 4.2）
- [ ] R03：上架操作将状态改为 1 并记录上架时间字段 xxx（来源：流程图 流程节点）

## 5. 权限、菜单与导入导出
- 菜单名称/路由建议、按钮权限点、是否需要 Excel 导入导出（模板已有基础导入导出能力，按需求扩展）

## 6. 假设与待用户确认项
- （无关键歧义时写“无”，或直接列假设供用户知悉）
```

## 5. 何时需要向用户提问

- **只问关键问题（1–3 个）**：字段名/表名冲突无法调和、核心业务规则（如状态流转条件、金额计算口径）在材料中完全缺失且无法合理推断、后端模块归属存在多个同等候选。
- **不要机械追问**：能从文档、Excel 字段表、原型图中明确得出的内容直接采用；常规字段长度、非关键展示文案采用合理默认并在交付总结中说明假设。
- 文档很清晰时，在对话里简要列出“我将生成的表（N 张）与核心规则（R01…）”摘要即可继续进入分支准备和代码生成，无需把已读文档再逐字复述一遍。
