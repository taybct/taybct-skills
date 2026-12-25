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
import os
import re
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
        dirs[:] = [d for d in dirs if d not in {"build", ".gradle", "target"}]
        for fn in files:
            p = os.path.join(root, fn)
            if exts is None or os.path.splitext(fn)[1].lower() in exts:
                yield p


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
        "taybct-project.docker.registry.name=${artifactId}-cloud": "taybct-project.docker.registry.name=${artifactId}",
    }
    for a, b in repl.items():
        if a not in s:
            print("  [WARN] gradle.properties pattern not found:", a)
        s = s.replace(a, b)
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
        target = [i for i in incs if i in ("build.gradle", "settings.gradle") or i.endswith("*.yml")]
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
    # 校验 XML 合法性
    ET.fromstring(ns)
    write(META, ns)
    print(f"[metadata] fileSets updated={changed}, split={split_count}")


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


def verify():
    errs = verify_version_contract()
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
    fix_poms()
    fix_tool_package()
    fix_yml()
    fix_gradle_properties()
    fix_gradle()
    rewrite_metadata()
    fix_archetype_pom()
    verify()
