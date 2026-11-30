/* {{包}}：路由层（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 每个实体一组 CRUD：POST 201 / GET 列表 200 / GET 单项 200|404 /
 * PATCH（及 PUT）200|4xx|404 / DELETE 204|404。规则校验在 validate 里。
 * 语义与其它栈对齐：缺必填字段 → 422，规则命中的状态码与消息原样返回，404 用实体的缺失文案。
 *
 * 入口是 nlz_route：DLL 不解析 HTTP，方法 / 路径 / body 由宿主直接给，返回码 + JSON 文本由
 * nlz_handle（dll.c）转发出去。所有响应都写进调用方的缓冲，本层不把堆指针交出去。
 */
#include "routes.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "json.h"
#include "models.h"
#include "store.h"

#define PATH_LIMIT 1024
#define METHOD_LIMIT 16
#define MESSAGE_LIMIT 256

static const char *const NOT_FOUND_MESSAGE = "not found";
static const char *const METHOD_NOT_ALLOWED = "method not allowed";
static const char *const INTERNAL_ERROR = "internal error";

/* ------------------------------------------------------------------ */
/* 小工具                                                              */
/* ------------------------------------------------------------------ */

static int is_digits(const char *text) {
    if (*text == '\0') {
        return 0;
    }
    for (const char *cursor = text; *cursor != '\0'; cursor++) {
        if (*cursor < '0' || *cursor > '9') {
            return 0;
        }
    }
    return 1;
}

static int parse_id(const char *text, unsigned long long *out) {
    if (!is_digits(text)) {
        return 0;
    }
    unsigned long long value = 0;
    for (const char *cursor = text; *cursor != '\0'; cursor++) {
        unsigned digit = (unsigned)(*cursor - '0');
        if (value > (18446744073709551615ULL - digit) / 10ULL) {
            return 0; /* 溢出：当成不存在的 id */
        }
        value = value * 10ULL + digit;
    }
    *out = value;
    return 1;
}

static void normalize_path(const char *path, char *out, size_t cap) {
    if (cap == 0) {
        return;
    }
    if (path == NULL) {
        out[0] = '\0';
        return;
    }
    const char *query = strchr(path, '?');
    size_t length = query != NULL ? (size_t)(query - path) : strlen(path);
    if (length >= cap) {
        length = cap - 1;
    }
    memcpy(out, path, length);
    out[length] = '\0';
    while (length > 1 && out[length - 1] == '/') {
        out[--length] = '\0';
    }
}

static void upper_method(const char *method, char *out, size_t cap) {
    if (cap == 0) {
        return;
    }
    if (method == NULL) {
        out[0] = '\0';
        return;
    }
    size_t index = 0;
    for (; method[index] != '\0' && index + 1 < cap; index++) {
        char byte = method[index];
        out[index] = (byte >= 'a' && byte <= 'z') ? (char)(byte - 'a' + 'A') : byte;
    }
    out[index] = '\0';
}

static int emit_status(int status, Json *body, char *resp, size_t cap) {
    if (body != NULL) {
        char *text = json_render(body);
        json_free(body);
        if (text != NULL) {
            if (cap > 0) {
                snprintf(resp, cap, "%s", text);
            }
            free(text);
            return status;
        }
        if (cap > 0) {
            resp[0] = '\0';
        }
        return status;
    }
    if (cap > 0) {
        resp[0] = '\0';
    }
    return status;
}

static int emit_borrowed(int status, const Json *body, char *resp, size_t cap) {
    char *text = json_render(body);
    if (text == NULL) {
        if (cap > 0) {
            snprintf(resp, cap, "{\"detail\":\"internal error\"}");
        }
        return status;
    }
    if (cap > 0) {
        snprintf(resp, cap, "%s", text);
    }
    free(text);
    return status;
}

static int emit_detail(int status, const char *message, char *resp, size_t cap) {
    Json *body = json_object();
    if (body == NULL) {
        if (cap > 0) {
            snprintf(resp, cap, "{\"detail\":\"internal error\"}");
        }
        return status;
    }
    if (json_object_set(body, "detail", json_string(message != NULL ? message : "")) != 0) {
        json_free(body);
        if (cap > 0) {
            snprintf(resp, cap, "{\"detail\":\"internal error\"}");
        }
        return status;
    }
    return emit_status(status, body, resp, cap);
}

/* 实体的 404 文案来自 missing_message_json 键：模型里已保留 JSON 引号，直接拼进响应体。 */
static int emit_raw_detail(int status, const char *json_text, char *resp, size_t cap) {
    if (cap > 0) {
        snprintf(resp, cap, "{\"detail\":%s}", json_text);
    }
    return status;
}

/* ------------------------------------------------------------------ */
/* 请求体 / 校验                                                       */
/* ------------------------------------------------------------------ */

static Json *parse_payload(const char *body, char *error, size_t error_cap) {
    const char *text = body != NULL ? body : "";
    while (*text == ' ' || *text == '\t' || *text == '\n' || *text == '\r') {
        text++;
    }
    if (*text == '\0') {
        return json_object();
    }
    Json *value = json_parse(text, error, error_cap);
    if (value == NULL) {
        return NULL;
    }
    if (value->type != JSON_OBJECT) {
        json_free(value);
        if (error != NULL && error_cap > 0) {
            snprintf(error, error_cap, "请求体必须是 JSON 对象");
        }
        return NULL;
    }
    return value;
}

/* 缺必填字段 → 422。必填 = 没有默认值的字段（id 由模板固定）。 */
static const char *find_missing_required(const EntityDef *entity, const Json *payload) {
    for (const FieldDef *field = entity->fields; field->name != NULL; field++) {
        if (field->default_json[0] != '\0') {
            continue;
        }
        if (json_object_get(payload, field->name) == NULL) {
            return field->name;
        }
    }
    return NULL;
}

/* 规则：`字段为空 -> 4xx "消息"`。请求没带这个字段不算空（PATCH 局部更新语义）。 */
static const char *find_rule_violation(const EntityDef *entity, const Json *payload, int *status) {
    for (const RuleDef *rule = entity->rules; rule->field != NULL; rule++) {
        const Json *value = json_object_get(payload, rule->field);
        if (value != NULL && json_is_blank(value)) {
            *status = rule->status;
            return rule->message;
        }
    }
    return NULL;
}

/* POST 才补默认值：PATCH 是局部更新，没带的字段保持原值。 */
static void apply_defaults(const EntityDef *entity, Json *payload) {
    for (const FieldDef *field = entity->fields; field->name != NULL; field++) {
        if (field->default_json[0] == '\0') {
            continue;
        }
        if (json_object_get(payload, field->name) != NULL) {
            continue;
        }
        Json *value = json_parse(field->default_json, NULL, 0);
        if (value != NULL) {
            json_object_set(payload, field->name, value);
        }
    }
}

/* ------------------------------------------------------------------ */
/* CRUD                                                                */
/* ------------------------------------------------------------------ */

static int list_entity(const EntityDef *entity, char *resp, size_t cap) {
    Json *array = json_array();
    if (array == NULL) {
        return emit_detail(500, INTERNAL_ERROR, resp, cap);
    }
    size_t count = store_count(entity->table);
    for (size_t index = 0; index < count; index++) {
        Json *row = store_at(entity->table, index);
        Json *copy = json_clone(row);
        if (copy == NULL || json_array_push(array, copy) != 0) {
            json_free(copy);
            json_free(array);
            return emit_detail(500, INTERNAL_ERROR, resp, cap);
        }
    }
    return emit_status(200, array, resp, cap);
}

static int create_entity(const EntityDef *entity, const char *body, char *resp, size_t cap) {
    char error[MESSAGE_LIMIT];
    Json *payload = parse_payload(body, error, sizeof error);
    if (payload == NULL) {
        return emit_detail(400, error, resp, cap);
    }
    apply_defaults(entity, payload);
    const char *missing = find_missing_required(entity, payload);
    if (missing != NULL) {
        char message[MESSAGE_LIMIT];
        snprintf(message, sizeof message, "字段 %s 为必填", missing);
        json_free(payload);
        return emit_detail(422, message, resp, cap);
    }
    int status = 0;
    const char *violation = find_rule_violation(entity, payload, &status);
    if (violation != NULL) {
        json_free(payload);
        return emit_detail(status, violation, resp, cap);
    }
    Json *row = json_object();
    if (row == NULL) {
        json_free(payload);
        return emit_detail(500, INTERNAL_ERROR, resp, cap);
    }
    json_object_set(row, "id", json_number(0));
    for (const FieldDef *field = entity->fields; field->name != NULL; field++) {
        const Json *value = json_object_get(payload, field->name);
        if (value != NULL) {
            json_object_set(row, field->name, json_clone(value));
        }
    }
    json_free(payload);
    Json *stored = store_insert(entity->table, row);
    if (stored == NULL) {
        json_free(row);
        return emit_detail(500, INTERNAL_ERROR, resp, cap);
    }
    return emit_borrowed(201, stored, resp, cap);
}

static int get_entity(const EntityDef *entity, unsigned long long id, char *resp, size_t cap) {
    Json *row = store_get(entity->table, id);
    if (row == NULL) {
        return emit_raw_detail(404, entity->missing_message_json, resp, cap);
    }
    return emit_borrowed(200, row, resp, cap);
}

static int update_entity(const EntityDef *entity, unsigned long long id, const char *body,
                         char *resp, size_t cap) {
    char error[MESSAGE_LIMIT];
    Json *payload = parse_payload(body, error, sizeof error);
    if (payload == NULL) {
        return emit_detail(400, error, resp, cap);
    }
    const char *missing = find_missing_required(entity, payload);
    if (missing != NULL) {
        char message[MESSAGE_LIMIT];
        snprintf(message, sizeof message, "字段 %s 为必填", missing);
        json_free(payload);
        return emit_detail(422, message, resp, cap);
    }
    int status = 0;
    const char *violation = find_rule_violation(entity, payload, &status);
    if (violation != NULL) {
        json_free(payload);
        return emit_detail(status, violation, resp, cap);
    }
    Json *row = store_get(entity->table, id);
    if (row == NULL) {
        json_free(payload);
        return emit_raw_detail(404, entity->missing_message_json, resp, cap);
    }
    for (const FieldDef *field = entity->fields; field->name != NULL; field++) {
        const Json *value = json_object_get(payload, field->name);
        if (value != NULL) {
            json_object_set(row, field->name, json_clone(value));
        }
    }
    json_free(payload);
    return emit_borrowed(200, row, resp, cap);
}

static int delete_entity(const EntityDef *entity, unsigned long long id, char *resp, size_t cap) {
    if (!store_remove(entity->table, id)) {
        return emit_raw_detail(404, entity->missing_message_json, resp, cap);
    }
    return emit_status(204, NULL, resp, cap);
}

/* ------------------------------------------------------------------ */
/* 路由匹配 / 入口                                                     */
/* ------------------------------------------------------------------ */

typedef struct {
    const EntityDef *entity;
    unsigned long long id;
    int has_id;
} Match;

/* 最长路由前缀优先；/a 不会吃掉 /a/b。返回 0 表示没有实体匹配。 */
static int match_path(const char *path, Match *match) {
    const EntityDef *best_entity = NULL;
    unsigned long long best_id = 0;
    int best_has_id = 0;
    size_t best_length = 0;
    for (size_t index = 0; index < NLZ_ENTITY_COUNT; index++) {
        const EntityDef *entity = &NLZ_ENTITIES[index];
        size_t length = strlen(entity->route);
        if (strncmp(path, entity->route, length) != 0) {
            continue;
        }
        const char *rest = path + length;
        if (*rest == '\0') {
            if (length >= best_length) {
                best_entity = entity;
                best_has_id = 0;
                best_id = 0;
                best_length = length;
            }
            continue;
        }
        if (rest[0] != '/' || rest[1] == '\0') {
            continue;
        }
        unsigned long long id = 0;
        if (!parse_id(rest + 1, &id)) {
            continue;
        }
        if (length >= best_length) {
            best_entity = entity;
            best_has_id = 1;
            best_id = id;
            best_length = length;
        }
    }
    if (best_entity == NULL) {
        return 0;
    }
    match->entity = best_entity;
    match->id = best_id;
    match->has_id = best_has_id;
    return 1;
}

int nlz_route(const char *method, const char *path, const char *body, char *resp, size_t cap) {
    char clean[PATH_LIMIT];
    char verb[METHOD_LIMIT];
    normalize_path(path, clean, sizeof clean);
    upper_method(method, verb, sizeof verb);

    Match match;
    if (!match_path(clean, &match)) {
        return emit_detail(404, NOT_FOUND_MESSAGE, resp, cap);
    }
    if (match.has_id) {
        if (strcmp(verb, "GET") == 0) {
            return get_entity(match.entity, match.id, resp, cap);
        }
        if (strcmp(verb, "PATCH") == 0 || strcmp(verb, "PUT") == 0) {
            return update_entity(match.entity, match.id, body, resp, cap);
        }
        if (strcmp(verb, "DELETE") == 0) {
            return delete_entity(match.entity, match.id, resp, cap);
        }
        return emit_detail(405, METHOD_NOT_ALLOWED, resp, cap);
    }
    if (strcmp(verb, "GET") == 0) {
        return list_entity(match.entity, resp, cap);
    }
    if (strcmp(verb, "POST") == 0) {
        return create_entity(match.entity, body, resp, cap);
    }
    return emit_detail(405, METHOD_NOT_ALLOWED, resp, cap);
}
