#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""加工 spring-taybct-cloud / single 的 Maven archetype 生成产物。

在项目根执行 `mvn clean archetype:create-from-project -Darchetype.properties=./archetype.properties`
后，运行本脚本修改 target/generated-sources/archetype（可重复执行）。

用法:
  python archetype_postprocess.py cloud [--repo <仓库根路径>]
  python archetype_postprocess.py single [--repo <仓库根路径>]
"""
import argparse
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

TARGETS = {
    "cloud": r"D:/dev/projects/gitee/spring-taybct/spring-taybct-cloud",
    "single": r"D:/dev/projects/gitee/spring-taybct/spring-taybct-single",
}
_ap = argparse.ArgumentParser(description="Post-process generated Maven archetype for spring-taybct")
_ap.add_argument("project", nargs="?", default="cloud", choices=sorted(TARGETS))
_ap.add_argument("--repo", help="repository root (default: built-in path for the project)")
_args = _ap.parse_args()
PROJECT = _args.project
ROOT = _args.repo or TARGETS[PROJECT]
if not os.path.isdir(ROOT):
    print("repo root not found:", ROOT)
    sys.exit(2)
ARCH = os.path.join(ROOT, "target", "generated-sources", "archetype")
RES = os.path.join(ARCH, "src", "main", "resources", "archetype-resources")
META = os.path.join(ARCH, "src", "main", "resources", "META-INF", "maven", "archetype-metadata.xml")

TEXT_EXT = {".java", ".xml", ".yml", ".yaml", ".properties", ".gradle", ".md", ".txt", ".sql", ".sh", ".bat", ".py", ".ftl"}


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def walk_files(exts=None):
    for root, dirs, files in os.walk(RES):
        dirs[:] = [d for d in dirs if d not in {"build", ".gradle", "target", ".taybct"}]
        for fn in files:
            p = os.path.join(root, fn)
            if exts is None or os.path.splitext(fn)[1].lower() in exts:
                yield p


NON_SHIPPING = (".gradle", "build", "target", "assets", ".taybct", "__pycache__")


def clean_non_shipping():
    """模板根目录不得带构建缓存 / 构建产物 / README 截图 / 本地运行状态。

    - .gradle / build / target：本机构建副产物，archetype.properties 的 excludePatterns 已排除，此处兜底；
    - .taybct：taybct.py run 的本地运行状态与 single 解包目录，不应随生成项目分发；
    - assets：README 截图（使用文档站 https://mangocrisp.github.io/assets/images/taybct/readme/），
      不应随生成项目分发给客户；若源头误加回来，阶段 4 必须拦下。
    仅处理模板根目录，不碰模块内的合法静态资源（如 gateway 的 static/pureadmin/assets）。
    """
    for name in NON_SHIPPING:
        p = os.path.join(RES, name)
        if os.path.isdir(p):
            shutil.rmtree(p)
            print("[clean] removed archetype-resources/%s/" % name)
        elif os.path.isfile(p):
            os.remove(p)
            print("[clean] removed archetype-resources/%s" % name)


# 1) Maven 依赖坐标还原：tools 坐标固定为 io.github.taybct:spring-taybct-tool*
DEP_RE = re.compile(r"<dependency>.*?</dependency>", re.S)
BOM_VER_RE = re.compile(r"(<artifactId>spring-taybct-tools-dependencies</artifactId>\s*<version>)\$\{version\}(</version>)")


def fix_poms():
    count = 0
    for p in walk_files({".xml"}):
        if os.path.basename(p) != "pom.xml":
            continue
        s = read(p)

        def repl(m):
            nonlocal count
            blk = m.group(0)
            if "${rootArtifactId}-tool" not in blk:
                return blk
            new = blk.replace("<groupId>${groupId}</groupId>", "<groupId>io.github.taybct</groupId>")
            new = new.replace("<artifactId>${rootArtifactId}-tool", "<artifactId>spring-taybct-tool")
            new = BOM_VER_RE.sub(r"\1${spring-taybct-tools.version}\2", new)
            if new != blk:
                count += 1
            return new

        ns = DEP_RE.sub(repl, s)
        if ns != s:
            write(p, ns)
    print(f"[poms] fixed tool dependency blocks: {count}")


# 2) Java/XML 中工具包还原：${package}.tool. -> io.github.taybct.tool.
def fix_tool_package():
    files = 0
    n = 0
    for p in walk_files({".java", ".xml", ".kt"}):
        s = read(p)
        if "${package}.tool." not in s and "${package}.taybct.tool." not in s:
            continue
        c = s.count("${package}.taybct.tool.") + s.count("${package}.tool.")
        ns = s.replace("${package}.taybct.tool.", "io.github.taybct.tool.").replace("${package}.tool.", "io.github.taybct.tool.")
        write(p, ns)
        files += 1
        n += c
    print(f"[java/xml] restored tool package refs: {n} in {files} files")


# 3) yml：标记过滤 + task.job 包名参数化，其余 ${...} 转义保留
def fix_yml():
    task_re = re.compile(r"(?m)^(\s*-\s*)io\.github\.taybct\.\*\*\.task\.job(\s*)$")
    files = 0
    task_hits = 0
    for p in walk_files({".yml"}):
        s = read(p)
        s2, k = task_re.subn(r"\1@@PACKAGE@@.**.task.job\2", s)
        task_hits += k
        # 转义原有 ${...}（避免被 Velocity 吃掉），再还原 @@PACKAGE@@
        s2 = s2.replace("${", "${symbol_dollar}{")
        s2 = s2.replace("@@PACKAGE@@", "${package}")
        if s2 != s:
            if "${symbol_dollar}" in s2 or "${package}" in s2:
                if not s2.startswith("#set("):
                    s2 = "#set( $symbol_dollar = '$' )\n" + s2
            write(p, s2)
            files += 1
    print(f"[yml] task.job placeholder hits: {task_hits}; modified files: {files}")


# 4) gradle.properties：修正被错误参数化的属性名/值
def fix_gradle_properties():
    p = os.path.join(RES, "gradle.properties")
    s = read(p)
    # 从源仓库 gradle.properties 读取真实版本（项目版本可能与 spring-boot 版本相同而被 archetype 误参数化）
    repo_props = {}
    for line in read(os.path.join(ROOT, "gradle.properties")).splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        repo_props[k.strip()] = v.strip()
    repl = {
        "taybct-project.groupId=${package}": "taybct-project.groupId=${groupId}",
        "taybct-project.url=https://github.com/taybct/${artifactId}-tools": "taybct-project.url=https://github.com/taybct/spring-taybct-tools",
        "taybct-project.organization.name=${package}": "taybct-project.organization.name=${groupId}",
        "taybct-project.scm.connection=scm:git:https://github.com/taybct/${artifactId}-tools.git": "taybct-project.scm.connection=scm:git:https://github.com/taybct/spring-taybct-tools.git",
        "taybct-project.scm.developerConnection=scm:git:https://github.com/taybct/${artifactId}-tools.git": "taybct-project.scm.developerConnection=scm:git:https://github.com/taybct/spring-taybct-tools.git",
        "taybct-project.scm.url=https://github.com/taybct/${artifactId}-tools": "taybct-project.scm.url=https://github.com/taybct/spring-taybct-tools",
    }
    for a, b in repl.items():
        if a not in s:
            print("  [WARN] gradle.properties pattern not found:", a)
        s = s.replace(a, b)
    # cloud / single 源仓库的 registry.name 分别带 -cloud / -single 后缀，生成项目统一改为 ${artifactId}
    reg = "taybct-project.docker.registry.name="
    for suffix in ("-cloud", "-single"):
        s = s.replace(reg + "${artifactId}" + suffix, reg + "${artifactId}")
    tools_key = "taybct-project.spring-taybct-tools.version"
    boot_key = "taybct-project.spring-boot.version"
    tools_ver = repo_props.get(tools_key, "3.5.6")
    boot_ver = repo_props.get(boot_key, "3.5.6")
    tpl_tools = "taybct-project.${artifactId}-tools.version=${version}"
    tpl_boot = f"{boot_key}=${{version}}"
    if tpl_tools in s:
        s = s.replace(tpl_tools, f"{tools_key}={tools_ver}")
        print(f"  [gradle.properties] restored {tools_key}={tools_ver}")
    else:
        print("  [WARN] gradle.properties pattern not found:", tpl_tools)
    if tpl_boot in s:
        s = s.replace(tpl_boot, f"{boot_key}={boot_ver}")
        print(f"  [gradle.properties] restored {boot_key}={boot_ver}")
    write(p, s)
    print("[gradle.properties] patched")


# 5) Gradle 文件：内部模块名参数化，原有 ${...} 转义
def escape_keep_placeholders(s, placeholders):
    tokens = {}
    for i, ph in enumerate(placeholders):
        key = f"@@PH{i}@@"
        tokens[key] = ph
        s = s.replace(ph, key)
    s = s.replace("${", "${symbol_dollar}{")
    for key, ph in tokens.items():
        s = s.replace(key, ph)
    return s


def fix_gradle():
    # settings.gradle
    p = os.path.join(RES, "settings.gradle")
    s = read(p)
    s = re.sub(r"rootProject\.name\s*=\s*'spring-taybct-(?:cloud|single)'", "rootProject.name = '${artifactId}'", s)
    s = s.replace("spring-taybct", "${rootArtifactId}")
    if "${" in s and "#set(" not in s:
        s = "#set( $symbol_dollar = '$' )\n" + s
    write(p, s)
    print("[settings.gradle] patched")

    # root build.gradle
    p = os.path.join(RES, "build.gradle")
    s = read(p)
    for m in ("common", "api"):
        s = s.replace(f"'spring-taybct-{m}'", f"'${{rootArtifactId}}-{m}'")
    s = escape_keep_placeholders(s, ["${rootArtifactId}", "${artifactId}", "${groupId}", "${package}"])
    if "${symbol_dollar}" in s and not s.startswith("#set("):
        s = "#set( $symbol_dollar = '$' )\n" + s
    write(p, s)
    print("[build.gradle root] patched")

    # module build.gradle
    proj_re = re.compile(r"project\('(:[^']*)'\)")
    cnt = 0
    for p in walk_files({".gradle"}):
        if os.path.basename(p) in ("build.gradle",) and os.path.dirname(p) == RES:
            continue
        if os.path.basename(p) == "settings.gradle":
            continue
        s = read(p)

        def prepl(m):
            nonlocal cnt
            path = m.group(1)
            if "spring-taybct" not in path:
                return m.group(0)
            cnt += 1
            return "project('" + path.replace("spring-taybct", "${rootArtifactId}") + "')"

        s2 = proj_re.sub(prepl, s)
        s2 = escape_keep_placeholders(s2, ["${rootArtifactId}", "${artifactId}", "${groupId}", "${package}"])
        if "${symbol_dollar}" in s2 and not s2.startswith("#set("):
            s2 = "#set( $symbol_dollar = '$' )\n" + s2
        if s2 != s:
            write(p, s2)
    print(f"[gradle module] project refs parameterized: {cnt}")


# 6) metadata：gradle/yml 的 fileSet 改为 filtered=true（混合 fileSet 自动拆分）
def rewrite_metadata():
    s = read(META)
    fs_re = re.compile(r"<fileSet\b([^>]*)>(.*?)</fileSet>", re.S)
    split_count = 0
    changed = 0

    def build_block(attrs, body, incs):
        body2 = re.sub(r"\s*<includes>.*?</includes>", "", body, flags=re.S)
        inc_xml = "\n        " + "\n        ".join(f"<include>{i}</include>" for i in incs) + "\n      "
        return f"<fileSet{attrs}>\n      <includes>{inc_xml}</includes>{body2}\n    </fileSet>"

    def repl(m):
        nonlocal split_count, changed
        attrs = m.group(1)
        body = m.group(2)
        incs = re.findall(r"<include>(.*?)</include>", body)
        target = [i for i in incs if i in ("build.gradle", "settings.gradle") or i.endswith(".yml")]
        if not target:
            return m.group(0)
        if 'filtered="true"' in attrs:
            return m.group(0)
        changed += 1
        if len(target) == len(incs):
            new_attrs = attrs if "filtered=" in attrs else ' filtered="true"' + attrs
            return f"<fileSet{new_attrs}>{body}</fileSet>"
        # mixed: split
        split_count += 1
        rest = [i for i in incs if i not in target]
        blk1 = build_block(attrs, body, rest)
        blk2 = build_block(' filtered="true" encoding="UTF-8"', body, target)
        return blk1 + "\n    " + blk2

    ns = fs_re.sub(repl, s)

    # AGENTS.md / llms.txt / spec/** 必须按原文分发，不能被 Velocity 过滤：
    # 过滤会把 io.github.taybct 错替换成 ${package}，把 Markdown 标题改写成 #set 指令。
    def unfilter_ai_specs(text):
        cnt = 0

        def urepl(m):
            nonlocal cnt
            attrs, body = m.group(1), m.group(2)
            if 'filtered="true"' not in attrs:
                return m.group(0)
            # spec 目录整体不参与过滤（目录 fileSet 的 includes 只有扩展名通配，需按 directory 识别）
            if re.search(r"<directory>\s*spec\s*</directory>", body):
                cnt += 1
                clean_attrs = attrs.replace(' filtered="true"', "").replace('filtered="true"', "")
                return f"<fileSet{clean_attrs}>{body}</fileSet>"
            incs = re.findall(r"<include>(.*?)</include>", body)
            ai = [i for i in incs if i in ("AGENTS.md", "llms.txt")]
            if not ai:
                return m.group(0)
            cnt += 1
            rest = [i for i in incs if i not in ai]
            clean_attrs = attrs.replace(' filtered="true"', "").replace('filtered="true"', "")
            ai_attrs = clean_attrs if "encoding=" in clean_attrs else clean_attrs + ' encoding="UTF-8"'
            ai_block = build_block(ai_attrs, body, ai)
            if not rest:
                return ai_block
            return build_block(attrs, body, rest) + "\n    " + ai_block

        return fs_re.sub(urepl, text), cnt

    ns, ai_unfiltered = unfilter_ai_specs(ns)
    # 校验 XML 合法性
    ET.fromstring(ns)
    write(META, ns)
    print(f"[metadata] fileSets updated={changed}, split={split_count}, ai-unfiltered={ai_unfiltered}")


# 7) archetype 自身的 pom（A/pom.xml）：补 organization + central/gpg 发布配置
def fix_archetype_pom():
    p = os.path.join(ARCH, "pom.xml")
    s = read(p)
    if "central-publishing-maven-plugin" not in s:
        org = """  <organization>
    <name>io.github.taybct</name>
    <url>https://github.com/taybct</url>
  </organization>

"""
        s = s.replace("  <build>", org + "  <build>", 1)
        plugins = """    <plugins>
      <!--central 发布插件-->
      <plugin>
        <groupId>org.sonatype.central</groupId>
        <artifactId>central-publishing-maven-plugin</artifactId>
        <version>0.8.0</version>
        <extensions>true</extensions>
        <configuration>
          <publishingServerId>taybct</publishingServerId>
        </configuration>
      </plugin>
      <!-- Gpg Signature -->
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-gpg-plugin</artifactId>
        <version>3.2.8</version>
        <executions>
          <execution>
            <id>sign-artifacts</id>
            <phase>verify</phase>
            <goals>
              <goal>sign</goal>
            </goals>
            <configuration>
              <useAgent>true</useAgent>
            </configuration>
          </execution>
        </executions>
      </plugin>
    </plugins>
"""
        s = s.replace("    </extensions>\n  </build>", "    </extensions>\n" + plugins + "  </build>", 1)
    write(p, s)
    ET.parse(p)
    print("[archetype pom] deployment config merged")


MAX_VERSION_PROPS = 12


def verify_version_contract():
    """规约门禁：依赖版本必须由 spring-taybct-tools-dependencies BOM 管理。

    源头（cloud / single 根 pom.xml 与 gradle.properties）已收敛，模板里只允许保留
    插件版本、构建属性与框架版本；若重新生成时带回大量第三方版本属性，说明源头改漏了，
    必须让阶段 4 失败，不能带着冗余属性发版。
    """
    errs = []
    root_pom = os.path.join(RES, "pom.xml")
    if not os.path.isfile(root_pom):
        return ["模板根 pom 不存在: " + root_pom]
    s = read(root_pom)
    props = set(re.findall(r"<([A-Za-z0-9_.\-]+\.version)>", s))
    if len(props) > MAX_VERSION_PROPS:
        errs.append(
            "模板根 pom 仍有 %d 个版本属性（上限 %d），依赖版本应由 BOM 管理: %s"
            % (len(props), MAX_VERSION_PROPS, ", ".join(sorted(props)))
        )
    if "spring-taybct-tools-dependencies" not in s:
        errs.append("模板根 pom 缺少 spring-taybct-tools-dependencies BOM import")
    for p in walk_files({".xml"}):
        if os.path.basename(p) != "pom.xml" or read(p).lstrip().startswith("#set"):
            continue
        for m in re.finditer(r"<dependency>(.*?)</dependency>", read(p), re.S):
            b = m.group(1)
            if "spring-taybct-tools-dependencies" in b:
                continue
            v = re.search(r"<version>\$\{([A-Za-z0-9_.\-]+\.version)\}</version>", b)
            if v and v.group(1) != "project.version":
                errs.append("依赖仍显式指定版本属性 %s: %s" % (v.group(1), p))
    return errs


AI_FILES = ("AGENTS.md", "llms.txt")
SPEC_FILES = (
    "spec/framework-spec.json",
    "spec/compatibility-matrix.yaml",
    "spec/changelog.json",
)


def restore_ai_specs():
    """把 AGENTS.md / llms.txt / spec/** 按仓库原文还原进模板。

    create-from-project 会先按 filtered fileSet 用 Velocity 处理模板，把 llms.txt 里的
    io.github.taybct 错替换成 ${package}、Markdown 标题改写成 #set；spec/ 中的坐标与版本
    同样会被替换。metadata 拆分只影响下次生成，当前模板内容必须从源头重新覆盖，verify()
    再校验没有 ${ / #set( 残留且与仓库源文件逐字节一致。
    """
    for name in AI_FILES + SPEC_FILES:
        src = os.path.join(ROOT, name)
        dst = os.path.join(RES, name)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            print("[ai-specs] restored archetype-resources/%s" % name)
        else:
            print("[ai-specs] WARN source missing: %s" % src)


def _pom_property(name):
    p = os.path.join(RES, "pom.xml")
    if not os.path.isfile(p):
        return ""
    m = re.search(r"<%s>([^<]+)</%s>" % (re.escape(name), re.escape(name)), read(p))
    return m.group(1).strip() if m else ""


def _same_bytes(a, b):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read() == fb.read()


def verify_spec_contract():
    """spec/ 三件套门禁：存在、原文未被改写、与仓库源文件一致、版本/基线/脚手架自洽。

    规约文件必须随 archetype 进入生成项目的 spec/ 目录，供 AI 与后续工具读取；
    版本字段与根 pom 不一致时，说明发布前忘改 spec 或版本不同步，阶段 4 必须失败。
    """
    errs = []
    for rel in SPEC_FILES:
        p = os.path.join(RES, rel)
        if not os.path.isfile(p) or os.path.getsize(p) < 200:
            errs.append("模板缺少 spec 规约文件: archetype-resources/%s" % rel)
            continue
        t = read(p)
        if "${" in t or "#set(" in t:
            errs.append("spec 规约文件被 Velocity 过滤改写（应保持原文）: archetype-resources/%s" % rel)
        src = os.path.join(ROOT, rel)
        if os.path.isfile(src) and not _same_bytes(src, p):
            errs.append("spec 规约文件与仓库源文件不一致: archetype-resources/%s" % rel)
    if errs:
        return errs

    ver = _pom_property("spring-taybct-tools.version")
    boot = _pom_property("spring-boot.version")
    java = _pom_property("java.version")
    if not ver:
        return ["模板根 pom 缺少 spring-taybct-tools.version，无法校验 spec 版本一致性"]

    # framework-spec.json
    try:
        fs = json.loads(read(os.path.join(RES, "spec/framework-spec.json")))
    except Exception as e:
        return ["framework-spec.json 解析失败: %s" % e]
    fw = fs.get("framework", {})
    dist = fs.get("distribution", {})
    if fs.get("schema") != "taybct-framework-spec/1":
        errs.append("framework-spec.json schema 错误: %r" % fs.get("schema"))
    if fw.get("scaffold") != PROJECT:
        errs.append("framework-spec.json scaffold=%r 与项目 %r 不一致" % (fw.get("scaffold"), PROJECT))
    if str(fw.get("version")) != ver:
        errs.append("framework-spec.json framework.version=%r 与根 pom %r 不一致" % (fw.get("version"), ver))
    if not str(dist.get("bom", "")).endswith(":" + ver):
        errs.append("framework-spec.json distribution.bom 未指向当前版本: %r" % dist.get("bom"))
    expected_arch = "io.github.taybct:spring-taybct-%s-archetype:%s" % (PROJECT, ver)
    if dist.get("archetype") != expected_arch:
        errs.append("framework-spec.json distribution.archetype 应为 %r，实际 %r" % (expected_arch, dist.get("archetype")))
    base = fw.get("baseline", {})
    if java and str(base.get("jdk")) != java:
        errs.append("framework-spec.json baseline.jdk=%r 与根 pom java.version=%r 不一致" % (base.get("jdk"), java))
    if boot and str(base.get("springBoot")) != boot:
        errs.append("framework-spec.json baseline.springBoot=%r 与根 pom %r 不一致" % (base.get("springBoot"), boot))
    layers = fs.get("layers", {})
    for layer in ("L1", "L2", "L3"):
        if layer not in layers:
            errs.append("framework-spec.json 缺少 layers.%s" % layer)
    if layers.get("L1", {}).get("editable") is not False:
        errs.append("framework-spec.json layers.L1.editable 必须为 false")
    if layers.get("L3", {}).get("editable") is not True:
        errs.append("framework-spec.json layers.L3.editable 必须为 true")

    # compatibility-matrix.yaml（无 PyYAML 依赖：做关键字段的结构化检查 + 缩进基本校验）
    cm = read(os.path.join(RES, "spec/compatibility-matrix.yaml"))
    if "\t" in cm:
        errs.append("compatibility-matrix.yaml 不允许使用 Tab 缩进")
    if not re.search(r"(?m)^schema:\s*taybct-compatibility-matrix/1\s*$", cm):
        errs.append("compatibility-matrix.yaml 缺少 schema: taybct-compatibility-matrix/1")
    m = re.search(r"(?ms)^framework:\s*\n(?:[ \t]+[^\n]*\n)*?[ \t]+version:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", cm)
    if not m or m.group(1).strip() != ver:
        errs.append("compatibility-matrix.yaml framework.version 与根 pom %r 不一致" % ver)
    m = re.search(r"(?ms)^framework:\s*\n(?:[ \t]+[^\n]*\n)*?[ \t]+scaffold:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", cm)
    if not m or m.group(1).strip() != PROJECT:
        errs.append("compatibility-matrix.yaml framework.scaffold 必须为 %r" % PROJECT)
    if boot and not re.search(r'(?m)^\s*spring-boot:\s*"%s"\s*$' % re.escape(boot), cm):
        errs.append("compatibility-matrix.yaml baseline.spring-boot 与根 pom %r 不一致" % boot)
    if "local-dev:" not in cm or "production:" not in cm:
        errs.append("compatibility-matrix.yaml 必须同时提供 local-dev 与 production 段")
    if "middleware:" not in cm:
        errs.append("compatibility-matrix.yaml 缺少 middleware 段")
    arch_line = re.search(r"(?m)^\s*archetype:\s*\"?(io\.github\.taybct:[^\s\"]+)", cm)
    if not arch_line or arch_line.group(1) != expected_arch:
        errs.append("compatibility-matrix.yaml distribution.archetype 应为 %r" % expected_arch)

    # changelog.json
    try:
        cl = json.loads(read(os.path.join(RES, "spec/changelog.json")))
    except Exception as e:
        return errs + ["changelog.json 解析失败: %s" % e]
    if cl.get("schema") != "taybct-changelog/1":
        errs.append("changelog.json schema 错误: %r" % cl.get("schema"))
    if str(cl.get("current")) != ver:
        errs.append("changelog.json current=%r 与根 pom %r 不一致" % (cl.get("current"), ver))
    entries = cl.get("entries")
    if not isinstance(entries, list) or not entries:
        errs.append("changelog.json 缺少 entries")
    else:
        if str(entries[0].get("version")) != ver:
            errs.append("changelog.json 首条版本=%r 不是当前版本 %r" % (entries[0].get("version"), ver))
        seen = set()
        for e in entries:
            v = str(e.get("version"))
            if v in seen:
                errs.append("changelog.json 版本重复: %s" % v)
            seen.add(v)
            for k in ("version", "releasedAt", "breaking", "security", "changes", "migrations", "handover", "manualConfirm"):
                if k not in e:
                    errs.append("changelog.json %s 缺少字段 %s" % (v, k))
    return errs


def verify():
    errs = verify_version_contract()
    for name in NON_SHIPPING:
        if os.path.exists(os.path.join(RES, name)):
            errs.append("模板根目录残留不应入包的内容（清理失败）: archetype-resources/%s" % name)
    # 第 5 项：AI 原生规约必须随模板进入生成项目根目录，且按原文分发（不得被 Velocity 过滤改写）
    for name in AI_FILES:
        p = os.path.join(RES, name)
        if not os.path.isfile(p) or os.path.getsize(p) < 200:
            errs.append("模板根目录缺少 AI 开发规约文件: archetype-resources/%s" % name)
            continue
        t = read(p)
        if "${" in t or "#set(" in t:
            errs.append("AI 开发规约文件被 Velocity 过滤改写（应保持原文）: archetype-resources/%s" % name)
    # 第 6 项：spec/ 三件套
    errs.extend(verify_spec_contract())
    for p in walk_files({".xml"}):
        if os.path.basename(p) == "pom.xml":
            # docker/pom 下的 pom.xml 是带 #set 头的 Velocity 片段模板，不是独立 XML 文档
            if read(p).lstrip().startswith("#set"):
                continue
            try:
                ET.parse(p)
            except Exception as e:
                errs.append(f"XML invalid {p}: {e}")
    # 残留检查
    for p in walk_files({".xml"}):
        if os.path.basename(p) == "pom.xml":
            s = read(p)
            if "${rootArtifactId}-tool" in s:
                errs.append("unresolved tool coord in " + p)
            if "${groupId}</groupId>" in s and "io.github.taybct" in s and "tools-dependencies" in s:
                pass
    for p in walk_files({".java"}):
        if "${package}.tool." in read(p):
            errs.append("unresolved package.tool in " + p)
    if errs:
        print("\n".join(errs[:20]))
        sys.exit(1)
    print("[verify] OK")


if __name__ == "__main__":
    if not os.path.isdir(RES):
        print("archetype-resources not found:", RES)
        sys.exit(2)
    clean_non_shipping()
    fix_poms()
    fix_tool_package()
    fix_yml()
    fix_gradle_properties()
    fix_gradle()
    rewrite_metadata()
    fix_archetype_pom()
    restore_ai_specs()
    verify()
