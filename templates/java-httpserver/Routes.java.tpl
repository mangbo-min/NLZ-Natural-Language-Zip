// {{包}}：路由层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
package nlz;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * 每个实体一组 CRUD：
 *
 * <ul>
 *   <li>POST 集合 → 201（缺必填字段 422，规则不过 4xx，坏 JSON 400）</li>
 *   <li>GET 集合 → 200；GET 单项 → 200 / 404</li>
 *   <li>PATCH（及 PUT）单项 → 200 / 400 / 404 / 422；DELETE 单项 → 204 / 404</li>
 * </ul>
 *
 * <p>{@code handle(method, path, body) -> Result(status, jsonBody)} 是唯一入口，
 * Main 的 HTTP 服务只负责把结果写回 socket。
 */
public final class Routes {
    private Routes() {
    }

    /** 一次请求的结果：状态码 + JSON 响应体（204 时为空串）。 */
    public static final class Result {
        public final int status;
        public final String body;

        public Result(int status, String body) {
            this.status = status;
            this.body = body;
        }
    }

    /** 请求体不是 JSON 对象：路由层转成 400。 */
    private static final class BadRequest extends RuntimeException {
        private static final long serialVersionUID = 1L;

        BadRequest(String message) {
            super(message);
        }
    }

    /** 路径 → (实体, 单项 id)；id 为 null 表示集合路径。 */
    private static final class Match {
        final Models.Entity entity;
        final Long id;

        Match(Models.Entity entity, Long id) {
            this.entity = entity;
            this.id = id;
        }
    }

    public static Result handle(String method, String path, String body) {
        String clean = path == null ? "/" : path;
        int query = clean.indexOf('?');
        if (query >= 0) {
            clean = clean.substring(0, query);
        }
        while (clean.length() > 1 && clean.endsWith("/")) {
            clean = clean.substring(0, clean.length() - 1);
        }
        Match match = resolve(clean);
        if (match == null) {
            return new Result(404, error("not found"));
        }
        try {
            if (match.id == null) {
                return collection(match.entity, method, body);
            }
            return item(match.entity, method, match.id, body);
        } catch (BadRequest bad) {
            return new Result(400, error(bad.getMessage()));
        }
    }

    /** 路径 → 实体 + id。最长路由前缀优先，避免 /a 吃掉 /a/b。 */
    private static Match resolve(String path) {
        Match found = null;
        int best = -1;
        for (Models.Entity entity : Models.ENTITIES) {
            String route = entity.route;
            if (!path.startsWith(route)) {
                continue;
            }
            String rest = path.substring(route.length());
            Long id = null;
            if (!rest.isEmpty()) {
                if (rest.charAt(0) != '/') {
                    continue;
                }
                String digits = rest.substring(1);
                if (!allDigits(digits)) {
                    continue;
                }
                try {
                    id = Long.valueOf(digits);
                } catch (NumberFormatException overflow) {
                    continue;
                }
            }
            if (route.length() >= best) {
                best = route.length();
                found = new Match(entity, id);
            }
        }
        return found;
    }

    private static boolean allDigits(String text) {
        if (text.isEmpty()) {
            return false;
        }
        for (int index = 0; index < text.length(); index++) {
            char ch = text.charAt(index);
            if (ch < '0' || ch > '9') {
                return false;
            }
        }
        return true;
    }

    private static Result collection(Models.Entity entity, String method, String body) {
        String verb = verb(method);
        switch (verb) {
            case "GET":
                return new Result(200, listBody(entity));
            case "POST":
                return create(entity, body);
            default:
                return new Result(405, error("method not allowed"));
        }
    }

    private static Result item(Models.Entity entity, String method, long id, String body) {
        String verb = verb(method);
        switch (verb) {
            case "GET": {
                Store.Record record = Store.get(entity.table, id);
                return record == null
                        ? new Result(404, error(entity.missing))
                        : new Result(200, record.toJson());
            }
            case "PATCH":
            case "PUT":
                return update(entity, id, body);
            case "DELETE":
                return Store.delete(entity.table, id)
                        ? new Result(204, "")
                        : new Result(404, error(entity.missing));
            default:
                return new Result(405, error("method not allowed"));
        }
    }

    private static String verb(String method) {
        return method == null ? "" : method.toUpperCase(Locale.ROOT);
    }

    private static Result create(Models.Entity entity, String body) {
        Map<String, Object> payload = payloadOf(body);
        String missing = missingRequired(entity, payload);
        if (missing != null) {
            return new Result(422, error(missing));
        }
        Result invalid = validate(entity, payload);
        if (invalid != null) {
            return invalid;
        }
        Store.Record record = new Store.Record();
        for (String field : entity.fields) {
            if (payload.containsKey(field)) {
                record.values.put(field, payload.get(field));
            }
        }
        applyDefaults(entity, record);
        Store.insert(entity.table, record);
        return new Result(201, record.toJson());
    }

    private static Result update(Models.Entity entity, long id, String body) {
        Map<String, Object> payload = payloadOf(body);
        String missing = missingRequired(entity, payload);
        if (missing != null) {
            return new Result(422, error(missing));
        }
        Result invalid = validate(entity, payload);
        if (invalid != null) {
            return invalid;
        }
        Store.Record record = Store.update(entity.table, id, entity.fields, payload);
        return record == null
                ? new Result(404, error(entity.missing))
                : new Result(200, record.toJson());
    }

    private static String listBody(Models.Entity entity) {
        List<Object> items = new ArrayList<>();
        for (Store.Record record : Store.list(entity.table)) {
            items.add(record.toMap());
        }
        return Json.render(items);
    }

    private static Map<String, Object> payloadOf(String body) {
        String text = body == null ? "" : body.trim();
        if (text.isEmpty()) {
            return new LinkedHashMap<>();
        }
        Object parsed;
        try {
            parsed = Json.parse(text);
        } catch (Json.ParseError parseError) {
            throw new BadRequest("请求体不是合法 JSON：" + parseError.getMessage());
        }
        if (!(parsed instanceof Map<?, ?> raw)) {
            throw new BadRequest("请求体必须是 JSON 对象");
        }
        Map<String, Object> payload = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : raw.entrySet()) {
            payload.put(String.valueOf(entry.getKey()), entry.getValue());
        }
        return payload;
    }

    /** 必填 = 没有默认值的非 id 字段；缺失或显式 null 都算缺。 */
    private static String missingRequired(Models.Entity entity, Map<String, Object> payload) {
        for (Models.Default candidate : entity.defaults) {
            if (candidate.fallback.length > 0) {
                continue;
            }
            if (payload.get(candidate.field) == null) {
                return "缺少必填字段：" + candidate.field;
            }
        }
        return null;
    }

    /** 规则校验：`规则 字段为空 -> 4xx "消息"`。没带这个字段不算空（PATCH 局部更新语义）。 */
    private static Result validate(Models.Entity entity, Map<String, Object> payload) {
        for (Models.Rule rule : entity.rules) {
            if (isBlank(payload, rule.field)) {
                return new Result(rule.status, error(rule.message));
            }
        }
        return null;
    }

    private static boolean isBlank(Map<String, Object> payload, String field) {
        if (!payload.containsKey(field)) {
            return false;
        }
        Object value = payload.get(field);
        if (value == null) {
            return true;
        }
        return value instanceof String text && text.trim().isEmpty();
    }

    /** 插入时补默认值：说明书没给又声明了 `= 默认值` 的字段。 */
    private static void applyDefaults(Models.Entity entity, Store.Record record) {
        for (Models.Default candidate : entity.defaults) {
            if (candidate.fallback.length == 0) {
                continue;
            }
            if (!record.values.containsKey(candidate.field)) {
                record.values.put(candidate.field, candidate.fallback[0]);
            }
        }
    }

    private static String error(String message) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("detail", message);
        return Json.render(body);
    }
}
