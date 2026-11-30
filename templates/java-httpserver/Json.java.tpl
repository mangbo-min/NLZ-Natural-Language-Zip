// {{包}}：最小 JSON 编解码（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
package nlz;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 零第三方依赖的 JSON 子集：对象 / 数组 / 字符串 / 数字 / 布尔 / null。
 *
 * <p>只服务 CRUD 请求体与响应体，不是通用 JSON 库：不处理注释、不支持任意精度数字。
 * 解析结果用 Java 原生类型表示——对象是 {@link LinkedHashMap}（保持插入顺序，产物输出确定）、
 * 数组是 {@link java.util.List}、字符串是 String、整数是 Long、小数是 Double、布尔是 Boolean。
 */
public final class Json {
    /** JSON 嵌套深度上限：防恶意请求把递归解析打爆栈。 */
    private static final int MAX_DEPTH = 64;

    private Json() {
    }

    /** 请求体不是合法 JSON 时抛出；路由层把它转成 400。 */
    public static final class ParseError extends RuntimeException {
        private static final long serialVersionUID = 1L;

        public ParseError(String message) {
            super(message);
        }
    }

    /** 新建一个保持插入顺序的 JSON 对象。 */
    public static Map<String, Object> object() {
        return new LinkedHashMap<>();
    }

    /** 解析一段 JSON 文本。 */
    public static Object parse(String text) {
        if (text == null) {
            throw new ParseError("JSON 内容是 null");
        }
        Parser parser = new Parser(text);
        parser.skipWhitespace();
        Object value = parser.value(0);
        parser.skipWhitespace();
        if (!parser.atEnd()) {
            throw new ParseError("JSON 末尾有多余内容（第 " + parser.position() + " 个字符）");
        }
        return value;
    }

    /** 序列化成一行 JSON 文本。 */
    public static String render(Object value) {
        StringBuilder out = new StringBuilder();
        write(value, out);
        return out.toString();
    }

    private static void write(Object value, StringBuilder out) {
        if (value == null) {
            out.append("null");
            return;
        }
        if (value instanceof String text) {
            writeString(text, out);
            return;
        }
        if (value instanceof Boolean || value instanceof Number) {
            out.append(value);
            return;
        }
        if (value instanceof Map<?, ?> map) {
            out.append('{');
            boolean first = true;
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!first) {
                    out.append(',');
                }
                first = false;
                writeString(String.valueOf(entry.getKey()), out);
                out.append(':');
                write(entry.getValue(), out);
            }
            out.append('}');
            return;
        }
        if (value instanceof Iterable<?> items) {
            out.append('[');
            boolean first = true;
            for (Object item : items) {
                if (!first) {
                    out.append(',');
                }
                first = false;
                write(item, out);
            }
            out.append(']');
            return;
        }
        writeString(String.valueOf(value), out);
    }

    private static void writeString(String text, StringBuilder out) {
        out.append('"');
        for (int index = 0; index < text.length(); index++) {
            char ch = text.charAt(index);
            switch (ch) {
                case '"':
                    out.append("\\\"");
                    break;
                case '\\':
                    out.append("\\\\");
                    break;
                case '\b':
                    out.append("\\b");
                    break;
                case '\f':
                    out.append("\\f");
                    break;
                case '\n':
                    out.append("\\n");
                    break;
                case '\r':
                    out.append("\\r");
                    break;
                case '\t':
                    out.append("\\t");
                    break;
                default:
                    if (ch < 0x20) {
                        out.append(String.format("\\u%04x", (int) ch));
                    } else {
                        out.append(ch);
                    }
                    break;
            }
        }
        out.append('"');
    }

    /** 手写递归下降解析器：只认 JSON 规范里 CRUD 会遇到的那部分。 */
    private static final class Parser {
        private final String text;
        private int pos;

        Parser(String text) {
            this.text = text;
        }

        int position() {
            return pos;
        }

        boolean atEnd() {
            return pos >= text.length();
        }

        void skipWhitespace() {
            while (pos < text.length()) {
                char ch = text.charAt(pos);
                if (ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r') {
                    pos++;
                } else {
                    return;
                }
            }
        }

        Object value(int depth) {
            if (depth > MAX_DEPTH) {
                throw new ParseError("JSON 嵌套超过上限");
            }
            if (atEnd()) {
                throw new ParseError("JSON 意外结束");
            }
            char ch = text.charAt(pos);
            switch (ch) {
                case '{':
                    return object(depth);
                case '[':
                    return array(depth);
                case '"':
                    return string();
                case 't':
                    keyword("true");
                    return Boolean.TRUE;
                case 'f':
                    keyword("false");
                    return Boolean.FALSE;
                case 'n':
                    keyword("null");
                    return null;
                default:
                    if (ch == '-' || (ch >= '0' && ch <= '9')) {
                        return number();
                    }
                    throw new ParseError("JSON 非法字符（第 " + pos + " 个字符）");
            }
        }

        private void keyword(String word) {
            if (!text.startsWith(word, pos)) {
                throw new ParseError("JSON 字面量不合法（第 " + pos + " 个字符）");
            }
            pos += word.length();
        }

        private Map<String, Object> object(int depth) {
            Map<String, Object> map = new LinkedHashMap<>();
            pos++;
            skipWhitespace();
            if (!atEnd() && text.charAt(pos) == '}') {
                pos++;
                return map;
            }
            while (true) {
                skipWhitespace();
                if (atEnd() || text.charAt(pos) != '"') {
                    throw new ParseError("JSON 对象的键必须是字符串（第 " + pos + " 个字符）");
                }
                String key = string();
                skipWhitespace();
                expect(':');
                skipWhitespace();
                map.put(key, value(depth + 1));
                skipWhitespace();
                if (atEnd()) {
                    throw new ParseError("JSON 对象没有闭合");
                }
                char ch = text.charAt(pos);
                if (ch == ',') {
                    pos++;
                    continue;
                }
                if (ch == '}') {
                    pos++;
                    return map;
                }
                throw new ParseError("JSON 对象里期待 , 或 }（第 " + pos + " 个字符）");
            }
        }

        private java.util.List<Object> array(int depth) {
            java.util.List<Object> items = new java.util.ArrayList<>();
            pos++;
            skipWhitespace();
            if (!atEnd() && text.charAt(pos) == ']') {
                pos++;
                return items;
            }
            while (true) {
                skipWhitespace();
                items.add(value(depth + 1));
                skipWhitespace();
                if (atEnd()) {
                    throw new ParseError("JSON 数组没有闭合");
                }
                char ch = text.charAt(pos);
                if (ch == ',') {
                    pos++;
                    continue;
                }
                if (ch == ']') {
                    pos++;
                    return items;
                }
                throw new ParseError("JSON 数组里期待 , 或 ]（第 " + pos + " 个字符）");
            }
        }

        private String string() {
            pos++;
            StringBuilder out = new StringBuilder();
            while (true) {
                if (atEnd()) {
                    throw new ParseError("JSON 字符串没有闭合");
                }
                char ch = text.charAt(pos);
                if (ch == '"') {
                    pos++;
                    return out.toString();
                }
                if (ch == '\\') {
                    pos++;
                    if (atEnd()) {
                        throw new ParseError("JSON 转义序列不完整");
                    }
                    char escape = text.charAt(pos);
                    switch (escape) {
                        case '"':
                            out.append('"');
                            break;
                        case '\\':
                            out.append('\\');
                            break;
                        case '/':
                            out.append('/');
                            break;
                        case 'b':
                            out.append('\b');
                            break;
                        case 'f':
                            out.append('\f');
                            break;
                        case 'n':
                            out.append('\n');
                            break;
                        case 'r':
                            out.append('\r');
                            break;
                        case 't':
                            out.append('\t');
                            break;
                        case 'u':
                            out.append(unicodeEscape());
                            break;
                        default:
                            throw new ParseError("不认识的 JSON 转义 \\" + escape);
                    }
                    pos++;
                    continue;
                }
                if (ch < 0x20) {
                    throw new ParseError("JSON 字符串里有未转义的控制字符（第 " + pos + " 个字符）");
                }
                out.append(ch);
                pos++;
            }
        }

        private char unicodeEscape() {
            if (pos + 4 >= text.length()) {
                throw new ParseError("JSON 的 \\u 转义不足 4 位");
            }
            int value = 0;
            for (int offset = 1; offset <= 4; offset++) {
                int digit = Character.digit(text.charAt(pos + offset), 16);
                if (digit < 0) {
                    throw new ParseError("JSON 的 \\u 转义不是十六进制");
                }
                value = value * 16 + digit;
            }
            pos += 4;
            return (char) value;
        }

        private Object number() {
            int start = pos;
            if (!atEnd() && text.charAt(pos) == '-') {
                pos++;
            }
            int digits = digits();
            if (digits == 0) {
                throw new ParseError("JSON 数字缺少整数部分（第 " + start + " 个字符）");
            }
            boolean floating = false;
            if (!atEnd() && text.charAt(pos) == '.') {
                floating = true;
                pos++;
                if (digits() == 0) {
                    throw new ParseError("JSON 数字的小数部分为空（第 " + start + " 个字符）");
                }
            }
            if (!atEnd() && (text.charAt(pos) == 'e' || text.charAt(pos) == 'E')) {
                floating = true;
                pos++;
                if (!atEnd() && (text.charAt(pos) == '+' || text.charAt(pos) == '-')) {
                    pos++;
                }
                if (digits() == 0) {
                    throw new ParseError("JSON 数字的指数部分为空（第 " + start + " 个字符）");
                }
            }
            String literal = text.substring(start, pos);
            if (!floating) {
                try {
                    return Long.parseLong(literal);
                } catch (NumberFormatException tooLarge) {
                    return Double.parseDouble(literal);
                }
            }
            return Double.parseDouble(literal);
        }

        private int digits() {
            int count = 0;
            while (!atEnd() && text.charAt(pos) >= '0' && text.charAt(pos) <= '9') {
                pos++;
                count++;
            }
            return count;
        }

        private void expect(char wanted) {
            if (atEnd() || text.charAt(pos) != wanted) {
                throw new ParseError("JSON 里期待 " + wanted + "（第 " + pos + " 个字符）");
            }
            pos++;
        }
    }
}
