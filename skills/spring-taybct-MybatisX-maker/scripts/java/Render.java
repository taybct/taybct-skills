import freemarker.template.Configuration;
import freemarker.template.Template;

import java.io.File;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 按 MyBatisX Controller-Service-Mapper-MP3 模板渲染 12 个文件。
 *
 * 用法：java Render --templates <模板目录> --java-out <src/main/java 根> --xml-out <src/main/resources 根>
 * 数据来源：同包的 ModelData（由 emit_model.py 根据 model.json 生成）。
 */
public class Render {

    /** 简单的包名+文件名引用对象，供模板 ${xxx.packageName}/${xxx.fileName} 使用。 */
    public static class Ref {
        public final String packageName;
        public final String fileName;

        public Ref(String packageName, String fileName) {
            this.packageName = packageName;
            this.fileName = fileName;
        }

        public String getPackageName() {
            return packageName;
        }

        public String getFileName() {
            return fileName;
        }
    }

    /** 供模板 tableClass.* 使用的视图。baseBlobFields 约定为“非主键全部字段”。 */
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

        public String getTableName() {
            return t.tableName;
        }

        public String getShortClassName() {
            return t.className;
        }

        public String getFullClassName() {
            return ModelData.BASE_PACKAGE + ".domain." + t.className;
        }

        public String getRemark() {
            return t.remark == null ? "" : t.remark;
        }

        public List<ModelData.Field> getPkFields() {
            return pk;
        }

        public List<ModelData.Field> getBaseFields() {
            return others;
        }

        public List<ModelData.Field> getBaseBlobFields() {
            return others;
        }

        public List<ModelData.Field> getAllFields() {
            List<ModelData.Field> all = new ArrayList<>(pk);
            all.addAll(others);
            return all;
        }

        public List<String> getImportList() {
            return t.importList;
        }
    }

    private static String pkgPath(String pkg) {
        return pkg.replace('.', '/');
    }

    private static Map<String, Object> vars(Object... kv) {
        Map<String, Object> map = new HashMap<>();
        for (int i = 0; i + 1 < kv.length; i += 2) {
            map.put((String) kv[i], kv[i + 1]);
        }
        return map;
    }

    private static void render(Configuration cfg, String templateName, Map<String, Object> data, Path out)
            throws Exception {
        Template template = cfg.getTemplate(templateName);
        StringWriter writer = new StringWriter();
        template.process(data, writer);
        if (out.getParent() != null) {
            Files.createDirectories(out.getParent());
        }
        Files.writeString(out, writer.toString(), StandardCharsets.UTF_8);
        System.out.println("[render] OK\t" + out.toAbsolutePath());
    }

    public static void main(String[] args) throws Exception {
        String templatesDir = null;
        String javaOut = null;
        String xmlOut = null;
        for (int i = 0; i + 1 < args.length; i += 2) {
            switch (args[i]) {
                case "--templates" -> templatesDir = args[i + 1];
                case "--java-out" -> javaOut = args[i + 1];
                case "--xml-out" -> xmlOut = args[i + 1];
                default -> throw new IllegalArgumentException("未知参数: " + args[i]);
            }
        }
        if (templatesDir == null || javaOut == null || xmlOut == null) {
            System.err.println("usage: Render --templates <dir> --java-out <dir> --xml-out <dir>");
            System.exit(1);
        }
        File tplDir = new File(templatesDir);
        if (!tplDir.isDirectory()) {
            System.err.println("[render] 模板目录不存在: " + templatesDir);
            System.exit(1);
        }
        Configuration cfg = new Configuration(Configuration.VERSION_2_3_33);
        cfg.setDirectoryForTemplateLoading(tplDir);
        cfg.setDefaultEncoding("UTF-8");
        cfg.setNumberFormat("0.######");

        String base = ModelData.BASE_PACKAGE;
        String author = ModelData.AUTHOR;
        String baseService = ModelData.BASE_SERVICE == null ? "" : ModelData.BASE_SERVICE;
        Path javaRoot = Paths.get(javaOut);
        Path xmlRoot = Paths.get(xmlOut);
        int total = 0;

        for (ModelData.Table table : ModelData.tables()) {
            String cls = table.className;
            TableView tableView = new TableView(table);

            Ref domain = new Ref(base + ".domain", cls);
            Ref controller = new Ref(base + ".controller", cls + "Controller");
            Ref serviceInterface = new Ref(base + ".service", "I" + cls + "Service");
            Ref serviceImpl = new Ref(base + ".service.impl", cls + "ServiceImpl");
            Ref mapperInterface = new Ref(base + ".mapper", cls + "Mapper");
            Ref addDTO = new Ref(base + ".dto.add", cls + "AddDTO");
            Ref updateDTO = new Ref(base + ".dto.update", cls + "UpdateDTO");
            Ref queryDTO = new Ref(base + ".dto.query.dto", cls + "QueryDTO");
            Ref queryBody = new Ref(base + ".dto.query.body", cls + "QueryBody");
            Ref poiDTO = new Ref(base + ".poi.imp", cls + "ImpDTO");
            Ref poiVO = new Ref(base + ".poi.exp", cls + "ExpVO");

            // 1. domain
            render(cfg, "domain.ftl",
                    vars("author", author, "baseInfo", domain, "domain", domain, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(domain.packageName)).resolve(cls + ".java"));
            total++;

            // 2. controller
            render(cfg, "controller.ftl",
                    vars("author", author, "baseInfo", controller, "tableClass", tableView,
                            "poiVO", poiVO, "poiDTO", poiDTO, "addDTO", addDTO,
                            "updateDTO", updateDTO, "queryBody", queryBody),
                    javaRoot.resolve(pkgPath(controller.packageName)).resolve(cls + "Controller.java"));
            total++;

            // 3. service interface
            render(cfg, "serviceInterface.ftl",
                    vars("author", author, "baseInfo", serviceInterface, "tableClass", tableView,
                            "baseService", baseService),
                    javaRoot.resolve(pkgPath(serviceInterface.packageName)).resolve("I" + cls + "Service.java"));
            total++;

            // 4. service impl
            render(cfg, "serviceImpl.ftl",
                    vars("author", author, "baseInfo", serviceImpl, "tableClass", tableView,
                            "serviceInterface", serviceInterface, "mapperInterface", mapperInterface,
                            "baseService", baseService),
                    javaRoot.resolve(pkgPath(serviceImpl.packageName)).resolve(cls + "ServiceImpl.java"));
            total++;

            // 5. mapper interface
            render(cfg, "mapperInterface.ftl",
                    vars("author", author, "baseInfo", mapperInterface, "mapperInterface", mapperInterface,
                            "tableClass", tableView),
                    javaRoot.resolve(pkgPath(mapperInterface.packageName)).resolve(cls + "Mapper.java"));
            total++;

            // 6. mapper xml（baseInfo 复用 mapperInterface，namespace 取 mapperInterface.packageName + fileName）
            render(cfg, "mapperXml.ftl",
                    vars("author", author, "baseInfo", mapperInterface, "mapperInterface", mapperInterface,
                            "tableClass", tableView),
                    xmlRoot.resolve("mapper").resolve(cls + "Mapper.xml"));
            total++;

            // 7. add DTO
            render(cfg, "addDTO.ftl",
                    vars("author", author, "baseInfo", addDTO, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(addDTO.packageName)).resolve(cls + "AddDTO.java"));
            total++;

            // 8. update DTO
            render(cfg, "updateDTO.ftl",
                    vars("author", author, "baseInfo", updateDTO, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(updateDTO.packageName)).resolve(cls + "UpdateDTO.java"));
            total++;

            // 9. query DTO
            render(cfg, "queryDTO.ftl",
                    vars("author", author, "baseInfo", queryDTO, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(queryDTO.packageName)).resolve(cls + "QueryDTO.java"));
            total++;

            // 10. query body
            render(cfg, "queryBody.ftl",
                    vars("author", author, "baseInfo", queryBody, "tableClass", tableView, "queryDTO", queryDTO),
                    javaRoot.resolve(pkgPath(queryBody.packageName)).resolve(cls + "QueryBody.java"));
            total++;

            // 11. poi import DTO
            render(cfg, "poiDTO.ftl",
                    vars("author", author, "baseInfo", poiDTO, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(poiDTO.packageName)).resolve(cls + "ImpDTO.java"));
            total++;

            // 12. poi export VO
            render(cfg, "poiVO.ftl",
                    vars("author", author, "baseInfo", poiVO, "tableClass", tableView),
                    javaRoot.resolve(pkgPath(poiVO.packageName)).resolve(cls + "ExpVO.java"));
            total++;
        }
        System.out.println("[render] DONE\t" + total + " files");
    }
}
