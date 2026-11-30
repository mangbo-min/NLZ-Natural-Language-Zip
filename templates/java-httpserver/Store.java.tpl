// {{包}}：内存存储层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
package nlz;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 进程内存储：表名 → 记录列表 + 全局自增 id。
 *
 * <p>零依赖、不落盘，进程退出即清空。所有入口都是 {@code static synchronized}，
 * {@code com.sun.net.httpserver} 的线程池并发调用也安全。字段名是说明书里的名字
 * （允许中文），直接当 Map 的键用，不参与 Java 标识符。
 */
public final class Store {
    private Store() {
    }

    /** 一行记录：自增 id + 该实体的可写字段（键是说明书里的字段名，允许中文）。 */
    public static final class Record {
        public long id;
        public final Map<String, Object> values = new LinkedHashMap<>();

        public Record() {
        }

        /** 出参对象：id 在前，其余字段按写入顺序。 */
        public Map<String, Object> toMap() {
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("id", id);
            out.putAll(values);
            return out;
        }

        /** 出参 JSON 文本。 */
        public String toJson() {
            return Json.render(toMap());
        }
    }

    private static long nextId = 1;
    private static final Map<String, List<Record>> ROWS = new LinkedHashMap<>();

    public static synchronized Record insert(String table, Record record) {
        record.id = nextId++;
        ROWS.computeIfAbsent(table, key -> new ArrayList<>()).add(record);
        return record;
    }

    public static synchronized List<Record> list(String table) {
        List<Record> rows = ROWS.get(table);
        return rows == null ? new ArrayList<>() : new ArrayList<>(rows);
    }

    public static synchronized Record get(String table, long id) {
        List<Record> rows = ROWS.get(table);
        if (rows == null) {
            return null;
        }
        for (Record record : rows) {
            if (record.id == id) {
                return record;
            }
        }
        return null;
    }

    /** 局部更新：只覆盖 payload 里真的出现的字段。 */
    public static synchronized Record update(
            String table, long id, String[] fields, Map<String, Object> payload) {
        Record record = get(table, id);
        if (record == null) {
            return null;
        }
        for (String field : fields) {
            if (payload.containsKey(field)) {
                record.values.put(field, payload.get(field));
            }
        }
        return record;
    }

    public static synchronized boolean delete(String table, long id) {
        List<Record> rows = ROWS.get(table);
        if (rows == null) {
            return false;
        }
        for (int index = 0; index < rows.size(); index++) {
            if (rows.get(index).id == id) {
                rows.remove(index);
                return true;
            }
        }
        return false;
    }

    /** 清空全部表：验收用例用，保证从干净存储出发。 */
    public static synchronized void reset() {
        ROWS.clear();
        nextId = 1;
    }
}
