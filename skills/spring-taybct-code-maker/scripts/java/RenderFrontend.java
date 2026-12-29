import freemarker.template.Configuration;
import freemarker.template.Template;

import java.io.File;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 按 MyBatisX 前端模板渲染非 domain（Java 实体）部分文件。
 *
 * 注意：VUE3-TS-Template 与 vue-pure-admin-template 的 .meta.xml 里都包含 configName=domain 的 Java domain.ftl，
 * 那是 MyBatisX 插件强制生成实体用的，前端生成时必须跳过（后端 domain 已由后端模板生成）。
 *
 * 用法：
 * java RenderFrontend --templates <模板目录> --staging <暂存 src 根，如 .../staging/src> --kind <gx|pure>
 * 依赖同目录/同 classpath 下由 emit_model.py 生成的 ModelData。
 */
public class RenderFrontend {

    public static class Ref {
        public final String packageName;
        public final String fileName;

        public Ref(String packageName, String fileName) {
            this.packageName = packageName;
            this.fileName = fileName;
        }

        public String getPackageName() { return packageName; }
        public String getFileName() { return fileName; }
    }

    public static class TableView {
        private final ModelData.Table t;
        private final List<ModelData.Field> pk = new ArrayList<>();
        private final List<ModelData.Field> others = new ArrayList<>();

        public TableView(ModelData.Table t) {
            this.t = t;
            for (int i = 0; i < t.fields.size(); i++) {
                boolean isPk = false;
                for (int idx : t.pkIndexes) {
                    if (idx == i) {
                        isPk = true;
                        break;
                    }
                }
                if (isPk) {
                    pk.add(t.fields.get(i));
                } else {
                    others.add(t.fields.get(i));
                }
            }
        }

        public String getTableName() { return t.tableName; }
        public String getShortClassName() { return t.className; }
        public String getFullClassName() { return ModelData.BASE_PACKAGE + ".domain." + t.className; }
        public String getRemark() { return t.remark == null ? "" : t.remark; }
        public List<ModelData.Field> getPkFields() { return pk; }
        public List<ModelData.Field> getBaseFields() { return others; }
        public List<ModelData.Field> getBaseBlobFields() { return others; }
        public List<ModelData.Field> getAllFields() {
            List<ModelData.Field> all = new ArrayList<>(pk);
            all.addAll(others);
            return all;
        }
        public List<String> getImportList() { return t.importList; }
    }

    private static Map<String, Object> vars(Object... kv) {
        Map<String, Object> map = new HashMap<>();
        for (int i = 0; i + 1 < kv.length; i += 2) {
            map.put((String) kv[i], kv[i + 1]);
        }
        return map;
    }

    private static void render(Configuration cfg, String ftl, Map<String, Object> data, Path out) throws Exception {
        Template template = cfg.getTemplate(ftl);
        StringWriter writer = new StringWriter();
        template.process(data, writer);
        Files.createDirectories(out.getParent());
        // 前端统一 LF 换行，避免 CRLF 影响 prettier/eslint
        String content = writer.toString().replace("\r\n", "\n");
        Files.writeString(out, content, StandardCharsets.UTF_8);
        System.out.println("[render] OK\t" + out.toAbsolutePath());
    }

    public static void main(String[] args) throws Exception {
        String templatesDir = null;
        String staging = null;
        String kind = "gx";
        for (int i = 0; i + 1 < args.length; i += 2) {
            switch (args[i]) {
                case "--templates" -> templatesDir = args[i + 1];
                case "--staging" -> staging = args[i + 1];
                case "--kind" -> kind = args[i + 1];
                default -> throw new IllegalArgumentException("未知参数: " + args[i]);
            }
        }
        if (templatesDir == null || staging == null) {
            throw new IllegalArgumentException("usage: RenderFrontend --templates <dir> --staging <srcDir> --kind <gx|pure>");
        }
        File tplDir = new File(templatesDir);
        if (!tplDir.isDirectory()) {
            throw new IllegalArgumentException("模板目录不存在: " + templatesDir);
        }
        Configuration cfg = new Configuration(Configuration.VERSION_2_3_33);
        cfg.setDirectoryForTemplateLoading(tplDir);
        cfg.setDefaultEncoding("UTF-8");
        cfg.setNumberFormat("0.######");

        String base = ModelData.BASE_PACKAGE;
        String author = ModelData.AUTHOR;
        Path src = Paths.get(staging);
        int total = 0;

        for (ModelData.Table table : ModelData.tables()) {
            String cls = table.className;
            String camel = cls.substring(0, 1).toLowerCase() + cls.substring(1);
            TableView tv = new TableView(table);
            Ref domainRef = new Ref(base + ".domain", cls);
            Ref apiRef = new Ref("src.api." + camel, camel);
            Ref typesRef = new Ref("src.types", camel + "-types");

            if ("gx".equals(kind)) {
                render(cfg, "types.ftl",
                        vars("author", author, "baseInfo", typesRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("types").resolve(camel + "-types.d.ts"));
                render(cfg, "api.ftl",
                        vars("author", author, "baseInfo", apiRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("api").resolve(camel).resolve(camel + ".ts"));
                render(cfg, "selectionExport.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("views").resolve(camel).resolve("selectionExport.vue"));
                render(cfg, "edit.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("views").resolve(camel).resolve("edit.vue"));
                render(cfg, "index.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("views").resolve(camel).resolve("index.vue"));
                total += 5;
            } else if ("pure".equals(kind)) {
                render(cfg, "types.d.ftl",
                        vars("author", author, "baseInfo", typesRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("types").resolve(camel + "-types.d.ts"));
                render(cfg, "api.ftl",
                        vars("author", author, "baseInfo", apiRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("api").resolve(camel).resolve(camel + ".ts"));
                render(cfg, "form.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("views").resolve(camel).resolve("form.vue"));
                render(cfg, "index.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        src.resolve("views").resolve(camel).resolve("index.vue"));
                Path utils = src.resolve("views").resolve(camel).resolve("utils");
                render(cfg, "hook.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        utils.resolve("hook.tsx"));
                render(cfg, "rule.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        utils.resolve("rule.ts"));
                render(cfg, "types.ftl",
                        vars("author", author, "baseInfo", domainRef, "domain", domainRef, "tableClass", tv),
                        utils.resolve("types.ts"));
                total += 7;
            } else {
                throw new IllegalArgumentException("未知 kind: " + kind + "（支持 gx / pure）");
            }
        }
        System.out.println("[render] DONE\t" + total + " files");
    }
}
