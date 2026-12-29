import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import org.eclipse.jdt.core.JavaCore;
import org.eclipse.jdt.core.ToolFactory;
import org.eclipse.jdt.core.formatter.CodeFormatter;
import org.eclipse.jdt.core.formatter.DefaultCodeFormatterConstants;
import org.eclipse.jface.text.Document;
import org.eclipse.text.edits.TextEdit;

/**
 * 使用 Eclipse JDT Formatter 按阿里 Java 开发规范的核心排版要求格式化源码：
 * 4 空格缩进（禁止 Tab）、行宽 120、CRLF、空行最多保留 1 行、不重排注释内容。
 *
 * 用法：java JdtFmt <文件或目录>...
 */
public class JdtFmt {

    private static final String LINE_SEP = "\r\n";

    private static CodeFormatter newFormatter() {
        Map<String, String> options = new HashMap<>();
        options.put(JavaCore.COMPILER_SOURCE, "17");
        options.put(JavaCore.COMPILER_COMPLIANCE, "17");
        options.put(JavaCore.COMPILER_CODEGEN_TARGET_PLATFORM, "17");

        // 缩进：4 个空格，禁止 Tab
        options.put(DefaultCodeFormatterConstants.FORMATTER_TAB_CHAR, JavaCore.SPACE);
        options.put(DefaultCodeFormatterConstants.FORMATTER_TAB_SIZE, "4");
        options.put(DefaultCodeFormatterConstants.FORMATTER_INDENTATION_SIZE, "4");
        // 行宽 120
        options.put(DefaultCodeFormatterConstants.FORMATTER_LINE_SPLIT, "120");
        // 空行：最多保留 1 行；import 段前后各 1 行空行
        options.put(DefaultCodeFormatterConstants.FORMATTER_NUMBER_OF_EMPTY_LINES_TO_PRESERVE, "1");
        options.put(DefaultCodeFormatterConstants.FORMATTER_BLANK_LINES_BEFORE_PACKAGE, "0");
        options.put(DefaultCodeFormatterConstants.FORMATTER_BLANK_LINES_AFTER_PACKAGE, "1");
        options.put(DefaultCodeFormatterConstants.FORMATTER_BLANK_LINES_BEFORE_IMPORTS, "1");
        options.put(DefaultCodeFormatterConstants.FORMATTER_BLANK_LINES_AFTER_IMPORTS, "1");
        // 注释内容保持原样（Javadoc 规范化由脚本单独处理）
        options.put(DefaultCodeFormatterConstants.FORMATTER_COMMENT_FORMAT, JavaCore.DISABLED);
        options.put(DefaultCodeFormatterConstants.FORMATTER_COMMENT_FORMAT_JAVADOC_COMMENT, JavaCore.DISABLED);
        options.put(DefaultCodeFormatterConstants.FORMATTER_COMMENT_FORMAT_BLOCK_COMMENT, JavaCore.DISABLED);
        options.put(DefaultCodeFormatterConstants.FORMATTER_COMMENT_FORMAT_LINE_COMMENT, JavaCore.DISABLED);
        options.put(DefaultCodeFormatterConstants.FORMATTER_COMMENT_FORMAT_SOURCE, JavaCore.DISABLED);
        // 阿里规范要求 if/for/while 必须使用大括号，不允许单行无大括号写法
        options.put(DefaultCodeFormatterConstants.FORMATTER_KEEP_SIMPLE_IF_ON_ONE_LINE, "false");
        options.put(DefaultCodeFormatterConstants.FORMATTER_KEEP_SIMPLE_FOR_BODY_ON_SAME_LINE, "false");
        options.put(DefaultCodeFormatterConstants.FORMATTER_KEEP_SIMPLE_WHILE_BODY_ON_SAME_LINE, "false");
        options.put(DefaultCodeFormatterConstants.FORMATTER_KEEP_SIMPLE_DO_WHILE_BODY_ON_SAME_LINE, "false");
        options.put(DefaultCodeFormatterConstants.FORMATTER_KEEP_SIMPLE_GETTER_SETTER_ON_ONE_LINE, "false");
        return ToolFactory.createCodeFormatter(options);
    }

    private static String format(CodeFormatter formatter, String source) {
        // 统一用 LF 交给 JDT，避免 CRLF 在 Document 中被重复计为换行；输出时再还原 CRLF
        String normalized = source.replace("\r\n", "\n").replace("\r", "\n");
        TextEdit edit = formatter.format(CodeFormatter.K_COMPILATION_UNIT, normalized, 0, normalized.length(), 0, "\n");
        if (edit == null) {
            return null;
        }
        Document document = new Document();
        // 必须显式指定 LF 作为文档行分隔符，否则 Windows 下 Document 会把换行规范化为 CRLF 导致偏移错位出现空行
        document.setInitialLineDelimiter("\n");
        document.set(normalized);
        try {
            edit.apply(document);
        } catch (Exception e) {
            throw new IllegalStateException("apply edit failed: " + e.getMessage(), e);
        }
        String formatted = document.get();
        formatted = formatted.replace("\r\n", "\n").replace("\r", "\n");
        return formatted.replace("\n", "\r\n");
    }

    private static List<Path> collect(String[] args) throws IOException {
        List<Path> files = new ArrayList<>();
        for (String arg : args) {
            Path path = Paths.get(arg);
            if (Files.isDirectory(path)) {
                try (Stream<Path> stream = Files.walk(path)) {
                    stream.filter(p -> Files.isRegularFile(p) && p.toString().endsWith(".java")).sorted().forEach(files::add);
                }
            } else if (Files.isRegularFile(path)) {
                files.add(path);
            }
        }
        return files;
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            System.err.println("usage: JdtFmt <file|dir>...");
            System.exit(1);
        }
        CodeFormatter formatter = newFormatter();
        int failed = 0;
        for (Path file : collect(args)) {
            String source = Files.readString(file, StandardCharsets.UTF_8);
            String formatted;
            try {
                formatted = format(formatter, source);
            } catch (Exception e) {
                System.err.println("[jdt] ERROR " + file + ": " + e.getMessage());
                failed++;
                continue;
            }
            if (formatted == null) {
                System.err.println("[jdt] SKIP (unparseable) " + file);
                failed++;
                continue;
            }
            if (!formatted.equals(source)) {
                Files.writeString(file, formatted, StandardCharsets.UTF_8);
            }
        }
        if (failed > 0) {
            System.err.println("[jdt] " + failed + " file(s) failed");
            System.exit(2);
        }
    }
}
