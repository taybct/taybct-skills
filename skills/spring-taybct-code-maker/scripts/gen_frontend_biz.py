#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 gx-web 新版 AGENT.md / AGENTS.md「biz 契约包 + 端侧薄壳 + 模型驱动页面」架构生成前端代码。

生成物（路径相对 monorepoRoot / 应用 srcDir，遵循 AGENTS.md 的目录与编码约定）：
- packages/biz/src/model/<domain>/<fileStem>.ts：
  <Cls>Entity（@ClassName/@FieldName，不继承已遗弃的 BaseEntity/BaseModel）、
  <Cls>SearchModel、<Cls>TableModel（extends Entity）、<Cls>FormModel。
- packages/biz/src/api/<domain>/<fileStem>.ts：
  create<Cls>Api(request) 工厂，URL 使用模块真实外部前缀（--module-path），
  分页接口 POST ${URL}/page（params 传 pageNum/pageSize/pageOrder，body 传 {<camel>QueryDTO: query}），
  与官方 controller.ftl 的 SqlPageParams + XxxQueryBody 契约完全一致。
- barrel 桶文件幂等补 export：model/index.ts、model/<domain>/index.ts、api/index.ts、api/<domain>/index.ts。
- <appSrcDir>/api/<domain>/<fileStem>.ts：端侧薄壳 `export const <Cls>Api = create<Cls>Api(request)`。
- <appSrcDir>/views/<viewKebab>/index.vue + components/add.vue：
  useStateRef / useTablePage / useToggle / useTemplateRef + GxSearch + GxPaginationTable + GxDialog + GxForm，
  按钮 v-perm 使用与 menu_sql.py 默认一致的 btnPrefix（默认 <camel>）：add/delBatch/edit/del。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

AUDIT_EXCLUDE_ENTITY = {
    "id", "createUser", "createTime", "updateUser", "updateTime", "isDeleted", "uniqueKey",
}
AUDIT_EXCLUDE_SEARCH = {
    "id", "createUser", "createTime", "updateUser", "updateTime", "isDeleted", "uniqueKey",
}
NUMERIC_JAVA_TYPES = {"Integer", "Long", "BigDecimal", "Double", "Float", "Short", "Byte"}
STANDARD_BACKEND_ENDPOINTS = {
    ("POST", ""), ("POST", "/page"), ("POST", "/list"), ("POST", "/total"),
    ("GET", "/{id}"), ("PUT", ""), ("DELETE", "/{id}"), ("DELETE", "/batch"),
    ("POST", "/batch"), ("PUT", "/batch"),
}


def to_kebab(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", str(name))
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1-\2", s)
    s = re.sub(r"[\s_]+", "-", s)
    return re.sub(r"-+", "-", s).strip("-").lower()


def ts_type(f: dict) -> str:
    st = str(f.get("shortTypeName") or "")
    jdbc = str(f.get("jdbcType") or "").upper()
    fn = str(f.get("fieldName") or "")
    if fn == "id":
        return "string"
    if st == "Long":
        # 框架 Long 默认 ToStringSerializer 序列化为字符串，避免精度丢失
        return "string"
    if st in ("Integer", "BigDecimal", "Double", "Float", "Short", "Byte") or jdbc in ("INTEGER", "SMALLINT", "DECIMAL", "NUMERIC", "REAL", "DOUBLE", "FLOAT"):
        return "number"
    if st == "Boolean" or jdbc == "BOOLEAN":
        return "boolean"
    return "string"


def esc_sq(s: str) -> str:
    return str(s or "").replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")


def build_api_base_url(module_path: str, controller_base: str, camel: str) -> str:
    mp = (module_path or "").strip()
    mp = "/" + mp.strip("/") if mp.strip("/") else ""
    cb = (controller_base or "").strip()
    cb = "/" + cb.strip("/") if cb.strip("/") else ""
    if cb:
        if mp and (cb == mp or cb.startswith(mp + "/")):
            return cb
        return f"{mp}{cb}" if mp else cb
    return f"{mp}/v1/{camel}"


def parse_controller_for_api(controller_path: str) -> tuple[str, list[tuple[str, str, str, str]]]:
    if not controller_path:
        return "", []
    from menu_sql import extract_endpoints_from_controller, strip_java_comments  # noqa: F401
    return extract_endpoints_from_controller(Path(controller_path))


def render_model_ts(cls: str, remark: str, fields: list[dict]) -> str:
    biz_fields = [f for f in fields if f.get("fieldName") not in AUDIT_EXCLUDE_ENTITY]

    def deco(f: dict) -> str:
        return f"  @FieldName('{esc_sq(f.get('remark') or f.get('fieldName'))}')\n"

    lines = ["import { ClassName, FieldName } from '@gx-web/core'", "", f"@ClassName('{esc_sq(remark)}')", f"export class {cls}Entity {{"]
    lines.append("  /** 主键 */")
    lines.append("  @FieldName('主键')")
    lines.append("  id!: string")
    for f in biz_fields:
        lines.append("")
        lines.append(f"  /** {f.get('remark') or f.get('fieldName')} */")
        lines.append(deco(f).rstrip("\n"))
        lines.append(f"  {f['fieldName']}!: {ts_type(f)}")
    lines.append("}")
    lines.append("")

    lines.append(f"/** {remark}查询参数 */")
    lines.append(f"export class {cls}SearchModel {{")
    s_fields = [f for f in fields if f.get("fieldName") not in AUDIT_EXCLUDE_SEARCH]
    for i, f in enumerate(s_fields):
        if i > 0:
            lines.append("")
        lines.append(f"  /** {f.get('remark') or f.get('fieldName')} */")
        lines.append(f"  @FieldName('{esc_sq(f.get('remark') or f.get('fieldName'))}')")
        lines.append(f"  {f['fieldName']}?: {ts_type(f)}")
    lines.append("}")
    lines.append("")

    lines.append(f"/** {remark}列表展示 */")
    lines.append(f"export class {cls}TableModel extends {cls}Entity {{")
    lines.append("  /** 创建人 */")
    lines.append("  @FieldName('创建人')")
    lines.append("  createUser?: string")
    lines.append("")
    lines.append("  /** 创建时间 */")
    lines.append("  @FieldName('创建时间')")
    lines.append("  createTime?: string")
    lines.append("")
    lines.append("  /** 更新时间 */")
    lines.append("  @FieldName('更新时间')")
    lines.append("  updateTime?: string")
    lines.append("}")
    lines.append("")

    lines.append(f"/** {remark}新增/编辑表单 */")
    lines.append(f"export class {cls}FormModel {{")
    lines.append("  /** 主键（编辑时传） */")
    lines.append("  id?: string")
    for f in biz_fields:
        lines.append("")
        lines.append(f"  /** {f.get('remark') or f.get('fieldName')} */")
        lines.append(f"  @FieldName('{esc_sq(f.get('remark') or f.get('fieldName'))}')")
        lines.append(f"  {f['fieldName']}?: {ts_type(f)}")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def render_api_factory_ts(
    cls: str,
    camel: str,
    remark: str,
    api_url: str,
    controller_eps: list[tuple[str, str, str, str]],
) -> str:
    q_dto_key = f"{camel[:1].lower() + camel[1:]}QueryDTO"
    lines = [
        "import type { ApiRequest, Res, ResPage } from '../../types'",
        f"import type {{ {cls}FormModel, {cls}SearchModel, {cls}TableModel }} from '../../model'",
        "",
        f"const URL = '{esc_sq(api_url)}'",
        "",
        f"/** {remark}管理 */",
        f"export const create{cls}Api = (request: ApiRequest) => ({{",
        f"  /** {remark}分页查询（POST 分页参数在 query，业务条件在 QueryBody.{q_dto_key}） */",
        "  page: (params?: { pageNum?: number; pageSize?: number; pageOrder?: string; query?: Partial<" + cls + "SearchModel> }) =>",
        "    request<ResPage<" + cls + "TableModel>>({",
        "      method: 'post',",
        "      url: `${URL}/page`,",
        "      params: {",
        "        pageNum: params?.pageNum ?? 1,",
        "        pageSize: params?.pageSize ?? 10,",
        "        pageOrder: params?.pageOrder ?? 'update_time desc'",
        "      },",
        f"      data: {{ {q_dto_key}: params?.query ?? {{}} }}",
        "    }),",
        "",
        f"  /** {remark}列表查询 */",
        f"  list: (query?: Partial<{cls}SearchModel>) =>",
        f"    request<Res<{cls}TableModel[]>>({{",
        "      method: 'post',",
        "      url: `${URL}/list`,",
        "      params: { pageNum: 1, pageSize: 1000 },",
        f"      data: {{ {q_dto_key}: query ?? {{}} }}",
        "    }),",
        "",
        "  /** 详情查询 */",
        "  detail: (id: string) =>",
        f"    request<Res<{cls}TableModel>>({{",
        "      method: 'get',",
        "      url: `${URL}/${id}`",
        "    }),",
        "",
        "  /** 新增 */",
        f"  add: (data: {cls}FormModel) =>",
        f"    request<Res<{cls}TableModel>>({{",
        "      method: 'post',",
        "      url: URL,",
        "      data",
        "    }),",
        "",
        "  /** 编辑 */",
        f"  update: (data: {cls}FormModel) =>",
        f"    request<Res<{cls}TableModel>>({{",
        "      method: 'put',",
        "      url: URL,",
        "      data",
        "    }),",
        "",
        "  /** 删除 */",
        "  remove: (id: string) =>",
        "    request<Res<unknown>>({",
        "      method: 'delete',",
        "      url: `${URL}/${id}`",
        "    }),",
        "",
        "  /** 批量删除 */",
        "  batchRemove: (ids: string[]) =>",
        "    request<Res<unknown>>({",
        "      method: 'delete',",
        "      url: `${URL}/batch`,",
        "      data: ids",
        "    })",
    ]

    # 追加 Controller 中非标准 CRUD 的自定义业务接口
    std_methods = {"page", "list", "detail", "add", "update", "remove", "batchRemove"}
    used_names = set(std_methods)
    extra_lines: list[str] = []
    for http_m, sub, label, action in controller_eps or []:
        sub_clean = ("/" + sub.strip("/")) if sub and sub.strip("/") else ""
        if (http_m.upper(), sub_clean) in STANDARD_BACKEND_ENDPOINTS:
            continue
        name = re.sub(r"[^A-Za-z0-9_]", "", action or "") or "customAction"
        if not name[0].isalpha():
            name = "do" + name[:1].upper() + name[1:]
        if name in std_methods:
            name = name + "Custom"
        base_name = name
        idx = 2
        while name in used_names:
            name = f"{base_name}{idx}"
            idx += 1
        used_names.add(name)

        raw_sub = sub.strip("/")
        # 将路径参数 {id} 替换为模板字符串占位
        parts = re.split(r"(\{[A-Za-z_][A-Za-z0-9_]*\})", raw_sub)
        url_tail = "".join(
            ("${params?." + p[1:-1] + " ?? ''}" if p.startswith("{") and p.endswith("}") else p)
            for p in parts
        )
        suffix = ("/" + url_tail) if url_tail else ""
        hm = http_m.lower()
        label_s = (label or name).strip()
        extra_lines.append("")
        extra_lines.append(f"  /** {label_s}（自定义业务接口，阶段 4 可按实际出入参细化类型） */")
        extra_lines.append(f"  {name}: (params?: Record<string, unknown>) =>")
        extra_lines.append(f"    request<Res<unknown>>({{")
        extra_lines.append(f"      method: '{hm}',")
        extra_lines.append(f"      url: `${{URL}}{suffix}`,")
        if hm in ("get", "delete"):
            extra_lines.append("      params: params ?? {}")
        else:
            extra_lines.append("      data: params ?? {}")
        extra_lines.append("    }),")

    # 修正最后一个标准方法后的逗号（JS/TS 允许尾随逗号，直接给标准最后一项补逗号更整洁）
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == "})" and lines[i - 1].strip() == "data: ids":
            lines[i] = "    }),"
            break
    return "\n".join(lines + extra_lines + ["})", ""])


def render_thin_shell_ts(factory_name: str, api_name: str, request_import: str) -> str:
    return "\n".join([
        f"import {{ {factory_name} }} from '@gx-web/biz'",
        f"import request from '{request_import}'",
        "",
        f"export const {api_name} = {factory_name}(request)",
        "",
    ])


def _form_item_config(f: dict) -> str:
    prop = f["fieldName"]
    st = str(f.get("shortTypeName") or "")
    col_name = str(f.get("columnName") or "")
    length = int(f.get("columnLength") or 0)
    remark = str(f.get("remark") or prop)
    is_remark = prop in ("remark", "description", "desc", "content") or length >= 300 or "text" in (f.get("jdbcType") or "").lower()
    if st in ("LocalDateTime", "OffsetDateTime", "ZonedDateTime"):
        return f"  {{ prop: '{prop}', type: 'date-time', col: {{ span: 12 }} }}"
    if st == "LocalDate":
        return f"  {{ prop: '{prop}', type: 'date', col: {{ span: 12 }} }}"
    if is_remark:
        return f"  {{ prop: '{prop}', col: {{ span: 24 }}, props: {{ type: 'textarea', autosize: {{ minRows: 3, maxRows: 6 }} }} }}"
    return f"  {{ prop: '{prop}', col: {{ span: 12 }} }}"


def render_view_index_vue(
    cls: str,
    camel: str,
    view_kebab: str,
    remark: str,
    fields: list[dict],
    btn_prefix: str,
    api_import: str,
) -> str:
    pk_kebab = to_kebab(camel)
    pk_style_name = pk_kebab  # class 名使用 kebab-case 与目录一致
    comp_tag = f"{camel[:1].lower() + camel[1:]}Add"
    comp_tag_pascal = f"{cls}Add"

    # 查询字段：优先短字符串业务字段（最多 4 个）
    search_candidates = [
        f for f in fields
        if f.get("fieldName") not in AUDIT_EXCLUDE_SEARCH
        and str(f.get("shortTypeName") or "") == "String"
        and int(f.get("columnLength") or 255) <= 200
        and f.get("fieldName") not in ("remark", "content", "description")
    ]
    search_props = [f["fieldName"] for f in search_candidates[:4]]
    search_arr = ", ".join(f"'{p}'" for p in search_props)

    # 列表列：最多 10 个业务字段 + createTime
    col_fields = [f for f in fields if f.get("fieldName") not in AUDIT_EXCLUDE_SEARCH][:10]
    col_items: list[str] = []
    for f in col_fields:
        st = str(f.get("shortTypeName") or "")
        if st in ("LocalDateTime", "LocalDate"):
            col_items.append(f"  {{ prop: '{f['fieldName']}', label: '{esc_sq(f.get('remark') or f['fieldName'])}', width: 180 }}")
        elif len(str(f.get("remark") or "")) <= 6:
            col_items.append(f"  {{ prop: '{f['fieldName']}', label: '{esc_sq(f.get('remark') or f['fieldName'])}', minWidth: 130 }}")
        else:
            col_items.append(f"  {{ prop: '{f['fieldName']}', minWidth: 150 }}")
    col_items.append("  { prop: 'createTime', label: '创建时间', width: 180 }")
    cols_text = ",\n".join(col_items)

    bp = btn_prefix or camel

    return f"""<script setup lang="ts">
import {{ onMounted, useTemplateRef }} from 'vue'
import {{ getModelFromJson }} from '@gx-web/core'
import {{ useStateRef, useTablePage }} from '@gx-web/tool'
import {{
  GxPaginationTable,
  GxSearch,
  generateFormItems,
  generateTableColumns
}} from '@gx-web/ep-comp'
import {{ {cls}SearchModel, {cls}TableModel }} from '@gx-web/biz'
import {comp_tag_pascal} from './components/add.vue'
import useTableSelection from '@/hooks/web/useTableSelection'
import {{ {cls}Api }} from '{api_import}'

defineOptions({{
  name: '{cls}List'
}})

const [form, , resetForm] = useStateRef(() => getModelFromJson({cls}SearchModel, {{}}))

const searchItems = generateFormItems({cls}SearchModel, [{search_arr}])

const columns = generateTableColumns({cls}TableModel, [
{cols_text}
])

const [list, {{ page, loading, setLoading, loadList, reloadList, onChange }}] = useTablePage(
  ({{ current, size }}) =>
    {cls}Api.page({{
      pageNum: current,
      pageSize: size,
      query: {{ ...form.value }}
    }}).then(({{ data }}) => ({{
      records: data.records,
      total: data.total
    }}))
)

const {{ selectionRows, setSelectionRows, clearSelectionRows }} =
  useTableSelection<{cls}TableModel>()

const {comp_tag}Ref = useTemplateRef('{comp_tag}Ref')

const handleAdd = () => {{
  {comp_tag}Ref.value?.init()
}}

const handleEdit = (row: {cls}TableModel) => {{
  {comp_tag}Ref.value?.initEdit(row)
}}

const handleDel = async (row: {cls}TableModel) => {{
  setLoading(true)
  try {{
    const {{ message }} = await {cls}Api.remove(row.id)
    ElMessage.success(message)
    clearSelectionRows()
    reloadList()
  }} catch (error) {{
    console.error('error =>', error)
  }} finally {{
    setLoading(false)
  }}
}}

const handleBatchDel = async () => {{
  if (selectionRows.length === 0) {{
    ElMessage.warning('请至少勾选一条数据!')
    return
  }}
  setLoading(true)
  try {{
    const {{ message }} = await {cls}Api.batchRemove(selectionRows.map((item) => item.id))
    ElMessage.success(message)
    clearSelectionRows()
    reloadList()
  }} catch (error) {{
    console.error('error =>', error)
  }} finally {{
    setLoading(false)
  }}
}}

const handleReset = () => {{
  resetForm()
  clearSelectionRows()
  reloadList()
}}

const handleSubmitted = () => {{
  clearSelectionRows()
  reloadList()
}}

onMounted(loadList)
</script>

<template>
  <div class="{pk_style_name}-manage">
    <GxPaginationTable
      v-model:page="page.current"
      v-model:limit="page.size"
      :columns="columns"
      :data="list"
      :loading="loading"
      :total="page.total"
      :table-props="{{ selection: true, actionWidth: 200 }}"
      @pagination="onChange"
      @selection-change="setSelectionRows"
    >
      <template #header>
        <GxSearch v-model="form" :items="searchItems" @submit="loadList" @reset="handleReset" />
      </template>

      <template #action-bar>
        <ElButton v-perm="['{bp}:add']" type="primary" @click="handleAdd">
          <Icon icon="ep:plus" class="mr-5px" /> 新增
        </ElButton>
        <ElPopconfirm title="是否批量删除勾选数据?" placement="right" @confirm="handleBatchDel">
          <template #reference>
            <ElButton v-perm="['{bp}:delBatch']" type="danger" plain>
              <Icon icon="ep:delete" class="mr-5px" /> 删除
            </ElButton>
          </template>
        </ElPopconfirm>
      </template>

      <template #action="{{ row }}">
        <ElButton v-perm="['{bp}:edit']" type="primary" link @click="handleEdit(row)">编辑</ElButton>
        <ElPopconfirm title="是否删除该数据?" placement="left" @confirm="handleDel(row)">
          <template #reference>
            <ElButton v-perm="['{bp}:del']" type="danger" link>删除</ElButton>
          </template>
        </ElPopconfirm>
      </template>
    </GxPaginationTable>

    <{comp_tag_pascal} ref="{comp_tag}Ref" @submitted="handleSubmitted" />
  </div>
</template>

<style lang="scss" scoped>
@import '@/styles/base-table';
</style>
"""


def render_view_add_vue(
    cls: str,
    remark: str,
    fields: list[dict],
    api_import: str,
) -> str:
    form_fields = [f for f in fields if f.get("fieldName") not in AUDIT_EXCLUDE_SEARCH]
    items_text = ",\n".join(_form_item_config(f) for f in form_fields)
    set_fields = ["id: row.id"] + [f"{f['fieldName']}: row.{f['fieldName']}" for f in form_fields]
    set_body = ",\n    ".join(set_fields)

    required_lines: list[str] = []
    number_slots: list[str] = []
    for f in form_fields:
        prop = f["fieldName"]
        rmk = str(f.get("remark") or prop)
        st = str(f.get("shortTypeName") or "")
        is_remark = prop in ("remark", "description", "desc", "content") or int(f.get("columnLength") or 0) >= 300
        if f.get("nullable") is False and not is_remark:
            trig = "change" if st in ("Integer", "BigDecimal", "Double", "Float", "LocalDate", "LocalDateTime") else "blur"
            required_lines.append(f"  {prop}: [{{ required: true, message: '请输入{esc_sq(rmk)}', trigger: '{trig}' }}],")
        if st in ("Integer", "BigDecimal", "Double", "Float", "Short") and not is_remark:
            number_slots.append(f"""
      <template #form-item-{to_kebab(prop)}>
        <ElInputNumber v-model="form.{prop}" class="w-full" :min="0" placeholder="请输入{esc_sq(rmk)}" />
      </template>""")

    rules_block = "const rules: FormRules = {\n" + "\n".join(required_lines) + "\n}" if required_lines else "const rules: FormRules = {}"
    slots_text = "".join(number_slots)

    return f"""<script setup lang="ts">
import {{ computed, useTemplateRef }} from 'vue'
import type {{ FormRules }} from 'element-plus'
import {{ getModelFromJson }} from '@gx-web/core'
import {{ useStateRef, useToggle }} from '@gx-web/tool'
import {{ GxDialog, GxForm, generateFormItems }} from '@gx-web/ep-comp'
import {{ {cls}FormModel }} from '@gx-web/biz'
import type {{ {cls}TableModel }} from '@gx-web/biz'
import {{ {cls}Api }} from '{api_import}'

defineOptions({{
  name: '{cls}Add'
}})

const emit = defineEmits<{{
  submitted: []
}}>()

const [visible, setVisible] = useToggle(false)
const [loading, setLoading] = useToggle(false)

const [form, setForm, resetForm] = useStateRef(() => getModelFromJson({cls}FormModel, {{}}))

const isEdit = computed(() => !!form.value.id)

const dialogTitle = computed(() => `${{isEdit.value ? '编辑' : '新增'}}{remark}`)

const FormRef = useTemplateRef('FormRef')

{rules_block}

const formItems = generateFormItems({cls}FormModel, [
{items_text}
])

const init = () => {{
  setVisible(true)
}}

const initEdit = (row: {cls}TableModel) => {{
  setVisible(true)
  setForm({{
    {set_body}
  }})
}}

const handleSubmit = async () => {{
  try {{
    await FormRef.value?.validate()
    setLoading(true)
    const {{ message }} = await (isEdit.value ? {cls}Api.update : {cls}Api.add)(form.value)
    ElMessage.success(message)
    setVisible(false)
    emit('submitted')
  }} catch (error) {{
    console.error('handleSubmit => error', error)
  }} finally {{
    setLoading(false)
  }}
}}

defineExpose({{
  init,
  initEdit
}})
</script>

<template>
  <GxDialog v-model="visible" :title="dialogTitle" width="840px" @closed="resetForm">
    <GxForm
      ref="FormRef"
      v-model="form"
      v-loading="loading"
      :items="formItems"
      :rules="rules"
      :row="{{ gutter: 20 }}"
      label-width="140px"
      @cancel="setVisible(false)"
      @submit="handleSubmit"
    >{slots_text}
    </GxForm>
  </GxDialog>
</template>

<style lang="scss" scoped></style>
"""


def compute_barrel_update(path: Path, export_specifier: str) -> str:
    line = f"export * from '{export_specifier}'"
    if not path.is_file():
        return line + "\n"
    orig = path.read_text(encoding="utf-8", errors="replace")
    pattern = re.compile(r"^\s*export\s+\*\s+from\s+['\"]" + re.escape(export_specifier) + r"['\"];?\s*$", re.M)
    if pattern.search(orig):
        return orig
    sep = "" if orig.endswith("\n") or not orig else "\n"
    return orig + sep + line + "\n"


def run_ts_check_command(monorepo_root: Path, check_commands: list[str], timeout: int = 300) -> dict:
    candidates: list[str] = []
    for c in check_commands:
        cl = c.lower()
        if any(k in cl for k in ("ts-check", "type-check", "typecheck", "tsc")) and "lint" not in cl:
            if c not in candidates:
                candidates.append(c)
    if not candidates and (monorepo_root / "package.json").is_file():
        candidates.append("pnpm web:ts-check" if (monorepo_root / "pnpm-lock.yaml").is_file() else "npm run web:ts-check")
    if not candidates:
        return {"ran": False, "command": "", "passed": None, "outputTail": "", "error": "未识别到类型检查命令"}

    cmd = candidates[0]
    try:
        p = subprocess.run(
            cmd, shell=True, cwd=str(monorepo_root),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
        out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
        return {
            "ran": True,
            "command": cmd,
            "passed": p.returncode == 0,
            "exitCode": p.returncode,
            "outputTail": out[-6000:],
        }
    except Exception as e:
        return {"ran": True, "command": cmd, "passed": False, "error": str(e), "outputTail": str(e)}


def generate_biz_contract(
    ctx: dict,
    model: dict,
    module_path: str,
    domain: str,
    view_dir_override: str,
    btn_prefix_override: str,
    controller_path: str,
    work_dir: Path,
    overwrite: bool,
    dry_run: bool,
    no_prettier: bool,
    run_ts_check_flag: bool,
    prettier_runner,
) -> tuple[int, dict]:
    monorepo_root = Path(ctx["monorepoRoot"])
    biz_src = Path(ctx["bizSrcDir"]) if ctx["bizSrcDir"] else monorepo_root / "packages" / "biz" / "src"
    src_dir = Path(ctx["appSrcDir"])

    domain_clean = re.sub(r"[^a-z0-9-]", "-", domain.strip().lower()).strip("-") or "business"
    controller_base, controller_eps = parse_controller_for_api(controller_path)

    planned_files: dict[Path, str] = {}
    barrels: dict[Path, str] = {}
    per_table_info: list[dict] = []

    tables = model.get("tables") or []
    for t in tables:
        cls = t.get("shortClassName") or t.get("className")
        camel = cls[:1].lower() + cls[1:]
        remark = t.get("remark") or cls
        file_stem = to_kebab(cls)
        view_dir = view_dir_override.strip("/") if (view_dir_override and len(tables) == 1) else to_kebab(cls)
        btn_prefix = (btn_prefix_override or "").strip() or camel

        api_url = build_api_base_url(module_path, controller_base, camel)

        model_rel = f"model/{domain_clean}/{file_stem}"
        api_rel = f"api/{domain_clean}/{file_stem}"
        api_import = f"@/api/{domain_clean}/{file_stem}"

        p_model = biz_src / f"{model_rel}.ts"
        p_api = biz_src / f"{api_rel}.ts"
        p_thin = src_dir / f"{api_rel}.ts"
        p_index = src_dir / f"views/{view_dir}/index.vue"
        p_add = src_dir / f"views/{view_dir}/components/add.vue"

        planned_files[p_model] = render_model_ts(cls, remark, t.get("fields") or [])
        planned_files[p_api] = render_api_factory_ts(cls, camel, remark, api_url, controller_eps)
        planned_files[p_thin] = render_thin_shell_ts(f"create{cls}Api", f"{cls}Api", ctx["requestImport"])
        planned_files[p_index] = render_view_index_vue(cls, camel, view_dir, remark, t.get("fields") or [], btn_prefix, api_import)
        planned_files[p_add] = render_view_add_vue(cls, remark, t.get("fields") or [], api_import)

        for bp, spec in [
            (biz_src / "model" / domain_clean / "index.ts", f"./{file_stem}"),
            (biz_src / "model" / "index.ts", f"./{domain_clean}"),
            (biz_src / "api" / domain_clean / "index.ts", f"./{file_stem}"),
            (biz_src / "api" / "index.ts", f"./{domain_clean}"),
        ]:
            barrels[bp] = compute_barrel_update(bp, spec)

        per_table_info.append({
            "className": cls,
            "viewDir": view_dir,
            "viewHint": f"views/{view_dir}/index.vue",
            "componentForMenuSql": f"views/{view_dir}/index",
            "btnPrefix": btn_prefix,
            "apiUrl": api_url,
            "bizModel": str(p_model),
            "bizApi": str(p_api),
            "thinShell": str(p_thin),
            "indexVue": str(p_index),
            "addVue": str(p_add),
            "btnPermSample": {
                "add": f"{btn_prefix}:add",
                "edit": f"{btn_prefix}:edit",
                "del": f"{btn_prefix}:del",
                "delBatch": f"{btn_prefix}:delBatch",
            },
        })

    # 冲突检测（内容相同视为幂等跳过，不算冲突）
    unchanged: list[Path] = []
    to_write: dict[Path, str] = {}
    conflicts: list[Path] = []
    for p, content in planned_files.items():
        if p.exists():
            old = p.read_text(encoding="utf-8", errors="replace")
            if old.replace("\r\n", "\n") == content.replace("\r\n", "\n"):
                unchanged.append(p)
            else:
                to_write[p] = content
                conflicts.append(p)
        else:
            to_write[p] = content

    changed_barrels: dict[Path, str] = {}
    for bp, content in barrels.items():
        old = bp.read_text(encoding="utf-8", errors="replace") if bp.is_file() else ""
        if content != old:
            changed_barrels[bp] = content

    if conflicts and not overwrite and not dry_run:
        return 3, {
            "ok": False,
            "exitCode": 3,
            "stage": "conflict",
            "generator": "agent-biz-contract",
            "agentMdPath": ctx["primaryPath"],
            "error": f"AGENT.md biz 模式已存在 {len(conflicts)} 个同名前端文件，未加 --overwrite 已中止（须用户确认覆盖）",
            "conflicts": [str(p) for p in conflicts],
        }

    backup_dir: Path | None = None
    warnings: list[str] = []
    target_files: list[Path] = list(to_write.keys())

    if not dry_run:
        backup_targets = conflicts + [bp for bp in changed_barrels if bp.is_file()]
        if backup_targets:
            backup_dir = work_dir / "backup" / datetime.now().strftime("%Y%m%d%H%M%S")
            for orig in backup_targets:
                try:
                    rel_b = orig.relative_to(monorepo_root)
                except ValueError:
                    rel_b = Path(orig.name)
                dest = backup_dir / rel_b
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(orig, dest)
            warnings.append(f"--overwrite 前已备份 {len(backup_targets)} 个原有前端文件到 {backup_dir}，可用 diff 合并定制业务交互")

        for p, content in to_write.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8", newline="\n")
        for bp, content in changed_barrels.items():
            bp.parent.mkdir(parents=True, exist_ok=True)
            bp.write_text(content, encoding="utf-8", newline="\n")
            target_files.append(bp)

        prettier_ok = None
        if not no_prettier:
            prettier_ok = prettier_runner(monorepo_root, src_dir, target_files, warnings)
    else:
        prettier_ok = None

    ts_result = None
    if run_ts_check_flag and not dry_run:
        ts_result = run_ts_check_command(monorepo_root, ctx["checkCommands"])
        if ts_result.get("passed") is False:
            warnings.append("ts-check 未通过，请查看 tsCheck.outputTail 修复后再交付（AGENT.md 要求类型检查全绿）")

    summary = {
        "ok": True,
        "generator": "agent-biz-contract",
        "profile": "biz-contract",
        "agentMdPath": ctx["primaryPath"],
        "monorepoRoot": str(monorepo_root),
        "srcDir": str(src_dir),
        "bizDomain": domain_clean,
        "modulePath": module_path,
        "apiBaseUrls": {i["className"]: i["apiUrl"] for i in per_table_info},
        "btnPrefixRule": "默认 <camel>，与 menu_sql.py 默认 btn_prefix 一致；自定义 --btn-prefix 时 menu_sql.py 也要传同一个 --btn-prefix",
        "files": [str(p) for p in target_files] if not dry_run else [str(p) for p in to_write],
        "barrelFilesUpdated": [str(p) for p in changed_barrels] if not dry_run else [],
        "skippedUnchangedFiles": [str(p) for p in unchanged],
        "fileCount": len(target_files),
        "dryRun": dry_run,
        "backupDir": str(backup_dir) if backup_dir else "",
        "prettierApplied": prettier_ok,
        "tsCheck": ts_result,
        "perTable": per_table_info,
        # 与 menu_sql.py --component 对齐：menu_sql 的 component 不含 views/ 前缀，传 "<viewDir>/index"
        "viewHints": [i["viewHint"] for i in per_table_info],
        "menuComponentHints": [i["viewDir"] + "/index" for i in per_table_info],
        "warnings": warnings,
        "agentRules": {
            "primaryPath": ctx["primaryPath"],
            "files": ctx["files"],
            "referencedDocs": ctx["referencedDocs"],
            "mentionedOnlyDocs": ctx["mentionedOnlyDocs"],
            "referencedSkills": ctx["referencedSkills"],
            "checkCommands": ctx["checkCommands"],
            "hasTemplateOrigin": ctx["hasTemplateOrigin"],
        },
        "nextStepsForAI": [
            "阅读 AGENT.md 全文及其引用的架构文档/技能，确认本批次业务字段的查询项、表单项、字典编码与权限编码",
            "在阶段 4 用项目字典注册表 DICT_META 与 DICT 组件替换状态类字段的展示/筛选（若底座要求）",
            f"配菜单时 --component 传 '<viewDir>/index'（本批次见 menuComponentHints），--btn-prefix 默认传 '{(per_table_info[0]['btnPrefix'] if per_table_info else 'camel')}' 保持与 v-perm 一致",
            "运行 AGENT.md 规定的类型检查命令（如 " + (ctx["checkCommands"][0] if ctx["checkCommands"] else "pnpm web:ts-check") + "）确保全绿，再编写业务规则交互",
        ],
    }
    return 0, summary
