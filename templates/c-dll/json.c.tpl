/* {{包}}：最小 JSON 解析 / 序列化（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 零第三方依赖：只实现 CRUD 需要的子集 —— 对象 / 数组 / 字符串 / 数字 / 布尔 / null。
 * UTF-8 原样字节拷贝（不校验、不转码）；数字按 double 存，整数值按整数输出。
 *
 * 这份实现与 c/socket 栈同源（同一子集、同一「空值」口径）：动态库不自己收 HTTP，
 * 只把宿主传来的 body 解析成 Json、把响应渲染成文本写回 char *resp。
 * 因此文件名故意不叫 main.c —— DLL 没有 main，入口是 dll.c 里的 nlz_handle。
 */
#include "json.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* 嵌套深度上限：防止恶意请求把递归解析打爆栈。 */
#define MAX_DEPTH 64

/* ------------------------------------------------------------------ */
/* 动态字符串                                                          */
/* ------------------------------------------------------------------ */

typedef struct {
    char *data;
    size_t length;
    size_t capacity;
} Buffer;

static int buffer_reserve(Buffer *buffer, size_t extra) {
    size_t need = buffer->length + extra + 1;
    if (need <= buffer->capacity) {
        return 0;
    }
    size_t capacity = buffer->capacity ? buffer->capacity : 64;
    while (capacity < need) {
        capacity *= 2;
    }
    char *data = realloc(buffer->data, capacity);
    if (data == NULL) {
        return -1;
    }
    buffer->data = data;
    buffer->capacity = capacity;
    return 0;
}

static int buffer_putc(Buffer *buffer, char byte) {
    if (buffer_reserve(buffer, 1) != 0) {
        return -1;
    }
    buffer->data[buffer->length++] = byte;
    buffer->data[buffer->length] = '\0';
    return 0;
}

static int buffer_put(Buffer *buffer, const char *text, size_t length) {
    if (buffer_reserve(buffer, length) != 0) {
        return -1;
    }
    memcpy(buffer->data + buffer->length, text, length);
    buffer->length += length;
    buffer->data[buffer->length] = '\0';
    return 0;
}

static int buffer_puts(Buffer *buffer, const char *text) {
    return buffer_put(buffer, text, strlen(text));
}

static char *copy_string(const char *text) {
    size_t length = strlen(text) + 1;
    char *copy = malloc(length);
    if (copy != NULL) {
        memcpy(copy, text, length);
    }
    return copy;
}

/* ------------------------------------------------------------------ */
/* 构造 / 释放                                                         */
/* ------------------------------------------------------------------ */

static Json *json_new(JsonType type) {
    Json *value = calloc(1, sizeof(Json));
    if (value != NULL) {
        value->type = type;
    }
    return value;
}

Json *json_number(double number) {
    Json *value = json_new(JSON_NUMBER);
    if (value != NULL) {
        value->as.number = number;
    }
    return value;
}

static Json *json_string_take(char *text) {
    Json *value = json_new(JSON_STRING);
    if (value == NULL) {
        free(text);
        return NULL;
    }
    value->as.string = text;
    return value;
}

Json *json_string(const char *text) {
    char *copy = copy_string(text != NULL ? text : "");
    if (copy == NULL) {
        return NULL;
    }
    return json_string_take(copy);
}

static Json *json_null_value(void) {
    return json_new(JSON_NULL);
}

static Json *json_bool_value(int boolean) {
    Json *value = json_new(JSON_BOOL);
    if (value != NULL) {
        value->as.boolean = boolean ? 1 : 0;
    }
    return value;
}

Json *json_object(void) {
    return json_new(JSON_OBJECT);
}

Json *json_array(void) {
    return json_new(JSON_ARRAY);
}

void json_free(Json *value) {
    if (value == NULL) {
        return;
    }
    switch (value->type) {
        case JSON_STRING:
            free(value->as.string);
            break;
        case JSON_ARRAY:
            for (size_t index = 0; index < value->as.array.count; index++) {
                json_free(value->as.array.items[index]);
            }
            free(value->as.array.items);
            break;
        case JSON_OBJECT:
            for (size_t index = 0; index < value->as.object.count; index++) {
                free(value->as.object.keys[index]);
                json_free(value->as.object.values[index]);
            }
            free(value->as.object.keys);
            free(value->as.object.values);
            break;
        default:
            break;
    }
    free(value);
}

static int object_reserve(Json *object, size_t extra) {
    size_t need = object->as.object.count + extra;
    if (need <= object->as.object.capacity) {
        return 0;
    }
    size_t capacity = object->as.object.capacity ? object->as.object.capacity : 8;
    while (capacity < need) {
        capacity *= 2;
    }
    char **keys = malloc(capacity * sizeof(char *));
    Json **values = malloc(capacity * sizeof(Json *));
    if (keys == NULL || values == NULL) {
        free(keys);
        free(values);
        return -1;
    }
    memcpy(keys, object->as.object.keys, object->as.object.count * sizeof(char *));
    memcpy(values, object->as.object.values, object->as.object.count * sizeof(Json *));
    free(object->as.object.keys);
    free(object->as.object.values);
    object->as.object.keys = keys;
    object->as.object.values = values;
    object->as.object.capacity = capacity;
    return 0;
}

int json_object_set(Json *object, const char *key, Json *value) {
    if (object == NULL || object->type != JSON_OBJECT || key == NULL || value == NULL) {
        return -1;
    }
    for (size_t index = 0; index < object->as.object.count; index++) {
        if (strcmp(object->as.object.keys[index], key) == 0) {
            json_free(object->as.object.values[index]);
            object->as.object.values[index] = value;
            return 0;
        }
    }
    if (object_reserve(object, 1) != 0) {
        return -1;
    }
    char *copy = copy_string(key);
    if (copy == NULL) {
        return -1;
    }
    object->as.object.keys[object->as.object.count] = copy;
    object->as.object.values[object->as.object.count] = value;
    object->as.object.count++;
    return 0;
}

int json_array_push(Json *array, Json *value) {
    if (array == NULL || array->type != JSON_ARRAY || value == NULL) {
        return -1;
    }
    if (array->as.array.count == array->as.array.capacity) {
        size_t capacity = array->as.array.capacity ? array->as.array.capacity * 2 : 8;
        Json **items = realloc(array->as.array.items, capacity * sizeof(Json *));
        if (items == NULL) {
            return -1;
        }
        array->as.array.items = items;
        array->as.array.capacity = capacity;
    }
    array->as.array.items[array->as.array.count++] = value;
    return 0;
}

const Json *json_object_get(const Json *object, const char *key) {
    if (object == NULL || object->type != JSON_OBJECT || key == NULL) {
        return NULL;
    }
    for (size_t index = 0; index < object->as.object.count; index++) {
        if (strcmp(object->as.object.keys[index], key) == 0) {
            return object->as.object.values[index];
        }
    }
    return NULL;
}

int json_is_blank(const Json *value) {
    if (value == NULL) {
        return 0;
    }
    if (value->type == JSON_NULL) {
        return 1;
    }
    if (value->type == JSON_STRING) {
        const char *text = value->as.string;
        while (*text != '\0' && isspace((unsigned char)*text)) {
            text++;
        }
        return *text == '\0';
    }
    return 0;
}

Json *json_clone(const Json *value) {
    if (value == NULL) {
        return NULL;
    }
    switch (value->type) {
        case JSON_NULL:
            return json_null_value();
        case JSON_BOOL:
            return json_bool_value(value->as.boolean);
        case JSON_NUMBER:
            return json_number(value->as.number);
        case JSON_STRING:
            return json_string(value->as.string);
        case JSON_ARRAY: {
            Json *array = json_array();
            if (array == NULL) {
                return NULL;
            }
            for (size_t index = 0; index < value->as.array.count; index++) {
                Json *item = json_clone(value->as.array.items[index]);
                if (item == NULL || json_array_push(array, item) != 0) {
                    json_free(item);
                    json_free(array);
                    return NULL;
                }
            }
            return array;
        }
        case JSON_OBJECT: {
            Json *object = json_object();
            if (object == NULL) {
                return NULL;
            }
            for (size_t index = 0; index < value->as.object.count; index++) {
                Json *item = json_clone(value->as.object.values[index]);
                if (item == NULL
                    || json_object_set(object, value->as.object.keys[index], item) != 0) {
                    json_free(item);
                    json_free(object);
                    return NULL;
                }
            }
            return object;
        }
    }
    return NULL;
}

/* ------------------------------------------------------------------ */
/* 解析                                                                */
/* ------------------------------------------------------------------ */

typedef struct {
    const char *text;
    size_t length;
    size_t pos;
} Parser;

static void parser_fail(Parser *parser, char *error, size_t error_cap, const char *message) {
    if (error != NULL && error_cap > 0) {
        snprintf(error, error_cap, "%s（第 %zu 字节）", message, parser->pos);
    }
}

static void parser_skip_ws(Parser *parser) {
    while (parser->pos < parser->length) {
        char byte = parser->text[parser->pos];
        if (byte == ' ' || byte == '\t' || byte == '\n' || byte == '\r') {
            parser->pos++;
        } else {
            break;
        }
    }
}

static int parser_match(Parser *parser, const char *literal) {
    size_t length = strlen(literal);
    if (parser->pos + length > parser->length) {
        return 0;
    }
    if (memcmp(parser->text + parser->pos, literal, length) != 0) {
        return 0;
    }
    parser->pos += length;
    return 1;
}

static int hex_value(char byte) {
    if (byte >= '0' && byte <= '9') {
        return byte - '0';
    }
    if (byte >= 'a' && byte <= 'f') {
        return byte - 'a' + 10;
    }
    if (byte >= 'A' && byte <= 'F') {
        return byte - 'A' + 10;
    }
    return -1;
}

static int parse_hex4(Parser *parser, unsigned *out, char *error, size_t error_cap) {
    if (parser->pos + 4 > parser->length) {
        parser_fail(parser, error, error_cap, "\\u 转义不完整");
        return 0;
    }
    unsigned value = 0;
    for (int index = 0; index < 4; index++) {
        int digit = hex_value(parser->text[parser->pos++]);
        if (digit < 0) {
            parser_fail(parser, error, error_cap, "\\u 转义里有非十六进制字符");
            return 0;
        }
        value = value * 16 + (unsigned)digit;
    }
    *out = value;
    return 1;
}

static int buffer_put_utf8(Buffer *buffer, unsigned code) {
    if (code < 0x80) {
        return buffer_putc(buffer, (char)code);
    }
    if (code < 0x800) {
        if (buffer_putc(buffer, (char)(0xC0 | (code >> 6))) != 0) {
            return -1;
        }
        return buffer_putc(buffer, (char)(0x80 | (code & 0x3F)));
    }
    if (code < 0x10000) {
        if (buffer_putc(buffer, (char)(0xE0 | (code >> 12))) != 0) {
            return -1;
        }
        if (buffer_putc(buffer, (char)(0x80 | ((code >> 6) & 0x3F))) != 0) {
            return -1;
        }
        return buffer_putc(buffer, (char)(0x80 | (code & 0x3F)));
    }
    if (buffer_putc(buffer, (char)(0xF0 | (code >> 18))) != 0) {
        return -1;
    }
    if (buffer_putc(buffer, (char)(0x80 | ((code >> 12) & 0x3F))) != 0) {
        return -1;
    }
    if (buffer_putc(buffer, (char)(0x80 | ((code >> 6) & 0x3F))) != 0) {
        return -1;
    }
    return buffer_putc(buffer, (char)(0x80 | (code & 0x3F)));
}

static Json *parse_value(Parser *parser, int depth, char *error, size_t error_cap);

static Json *parse_string(Parser *parser, char *error, size_t error_cap) {
    Buffer buffer = {NULL, 0, 0};
    parser->pos++; /* 跳过开头的引号 */
    while (parser->pos < parser->length) {
        unsigned char byte = (unsigned char)parser->text[parser->pos++];
        if (byte == '"') {
            if (buffer_reserve(&buffer, 0) != 0) {
                parser_fail(parser, error, error_cap, "内存不足");
                free(buffer.data);
                return NULL;
            }
            buffer.data[buffer.length] = '\0';
            return json_string_take(buffer.data);
        }
        if (byte == '\\') {
            if (parser->pos >= parser->length) {
                parser_fail(parser, error, error_cap, "字符串以未完成的转义结尾");
                free(buffer.data);
                return NULL;
            }
            char escape = parser->text[parser->pos++];
            switch (escape) {
                case '"':
                case '\\':
                case '/':
                    if (buffer_putc(&buffer, escape) != 0) {
                        break;
                    }
                    continue;
                case 'b':
                    if (buffer_putc(&buffer, '\b') != 0) {
                        break;
                    }
                    continue;
                case 'f':
                    if (buffer_putc(&buffer, '\f') != 0) {
                        break;
                    }
                    continue;
                case 'n':
                    if (buffer_putc(&buffer, '\n') != 0) {
                        break;
                    }
                    continue;
                case 'r':
                    if (buffer_putc(&buffer, '\r') != 0) {
                        break;
                    }
                    continue;
                case 't':
                    if (buffer_putc(&buffer, '\t') != 0) {
                        break;
                    }
                    continue;
                case 'u': {
                    unsigned code = 0;
                    if (!parse_hex4(parser, &code, error, error_cap)) {
                        free(buffer.data);
                        return NULL;
                    }
                    if (code >= 0xD800 && code <= 0xDBFF) {
                        if (parser->pos + 1 < parser->length
                            && parser->text[parser->pos] == '\\'
                            && parser->text[parser->pos + 1] == 'u') {
                            parser->pos += 2;
                            unsigned low = 0;
                            if (!parse_hex4(parser, &low, error, error_cap)) {
                                free(buffer.data);
                                return NULL;
                            }
                            if (low < 0xDC00 || low > 0xDFFF) {
                                parser_fail(parser, error, error_cap, "UTF-16 代理对不完整");
                                free(buffer.data);
                                return NULL;
                            }
                            code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
                        } else {
                            parser_fail(parser, error, error_cap, "UTF-16 代理对不完整");
                            free(buffer.data);
                            return NULL;
                        }
                    } else if (code >= 0xDC00 && code <= 0xDFFF) {
                        parser_fail(parser, error, error_cap, "孤立的 UTF-16 低代理");
                        free(buffer.data);
                        return NULL;
                    }
                    if (buffer_put_utf8(&buffer, code) != 0) {
                        break;
                    }
                    continue;
                }
                default:
                    parser_fail(parser, error, error_cap, "未知的字符串转义");
                    free(buffer.data);
                    return NULL;
            }
            parser_fail(parser, error, error_cap, "内存不足");
            free(buffer.data);
            return NULL;
        }
        if (byte < 0x20) {
            parser_fail(parser, error, error_cap, "字符串里有未转义的控制字符");
            free(buffer.data);
            return NULL;
        }
        if (buffer_putc(&buffer, (char)byte) != 0) {
            parser_fail(parser, error, error_cap, "内存不足");
            free(buffer.data);
            return NULL;
        }
    }
    parser_fail(parser, error, error_cap, "字符串没有闭合");
    free(buffer.data);
    return NULL;
}

static Json *parse_number(Parser *parser, char *error, size_t error_cap) {
    int negative = 0;
    if (parser->text[parser->pos] == '-') {
        negative = 1;
        parser->pos++;
    }
    size_t integer_start = parser->pos;
    while (parser->pos < parser->length
           && parser->text[parser->pos] >= '0'
           && parser->text[parser->pos] <= '9') {
        parser->pos++;
    }
    if (parser->pos == integer_start) {
        parser_fail(parser, error, error_cap, "数字缺少整数部分");
        return NULL;
    }
    double value = 0.0;
    for (size_t index = integer_start; index < parser->pos; index++) {
        value = value * 10.0 + (double)(parser->text[index] - '0');
    }
    if (parser->pos < parser->length && parser->text[parser->pos] == '.') {
        parser->pos++;
        size_t fraction_start = parser->pos;
        while (parser->pos < parser->length
               && parser->text[parser->pos] >= '0'
               && parser->text[parser->pos] <= '9') {
            parser->pos++;
        }
        if (parser->pos == fraction_start) {
            parser_fail(parser, error, error_cap, "小数点后没有数字");
            return NULL;
        }
        double scale = 0.1;
        for (size_t index = fraction_start; index < parser->pos; index++) {
            value += (double)(parser->text[index] - '0') * scale;
            scale *= 0.1;
        }
    }
    if (parser->pos < parser->length
        && (parser->text[parser->pos] == 'e' || parser->text[parser->pos] == 'E')) {
        parser->pos++;
        int exponent_negative = 0;
        if (parser->pos < parser->length
            && (parser->text[parser->pos] == '+' || parser->text[parser->pos] == '-')) {
            exponent_negative = parser->text[parser->pos] == '-';
            parser->pos++;
        }
        size_t exponent_start = parser->pos;
        int exponent = 0;
        while (parser->pos < parser->length
               && parser->text[parser->pos] >= '0'
               && parser->text[parser->pos] <= '9') {
            if (exponent < 400) {
                exponent = exponent * 10 + (parser->text[parser->pos] - '0');
            }
            parser->pos++;
        }
        if (parser->pos == exponent_start) {
            parser_fail(parser, error, error_cap, "指数部分没有数字");
            return NULL;
        }
        while (exponent > 0) {
            value = exponent_negative ? value / 10.0 : value * 10.0;
            exponent--;
        }
    }
    if (!isfinite(value)) {
        parser_fail(parser, error, error_cap, "数字超出可表示范围");
        return NULL;
    }
    if (negative) {
        value = -value;
    }
    return json_number(value);
}

static Json *parse_array(Parser *parser, int depth, char *error, size_t error_cap) {
    Json *array = json_array();
    if (array == NULL) {
        return NULL;
    }
    parser->pos++; /* 跳过 '[' */
    parser_skip_ws(parser);
    if (parser->pos < parser->length && parser->text[parser->pos] == ']') {
        parser->pos++;
        return array;
    }
    for (;;) {
        Json *item = parse_value(parser, depth + 1, error, error_cap);
        if (item == NULL || json_array_push(array, item) != 0) {
            json_free(item);
            json_free(array);
            return NULL;
        }
        parser_skip_ws(parser);
        if (parser->pos >= parser->length) {
            parser_fail(parser, error, error_cap, "数组没有闭合");
            json_free(array);
            return NULL;
        }
        char byte = parser->text[parser->pos++];
        if (byte == ',') {
            parser_skip_ws(parser);
            continue;
        }
        if (byte == ']') {
            return array;
        }
        parser_fail(parser, error, error_cap, "数组元素之间缺少逗号");
        json_free(array);
        return NULL;
    }
}

static Json *parse_object(Parser *parser, int depth, char *error, size_t error_cap) {
    Json *object = json_object();
    if (object == NULL) {
        return NULL;
    }
    parser->pos++; /* 跳过 '{' */
    parser_skip_ws(parser);
    if (parser->pos < parser->length && parser->text[parser->pos] == '}') {
        parser->pos++;
        return object;
    }
    for (;;) {
        parser_skip_ws(parser);
        if (parser->pos >= parser->length || parser->text[parser->pos] != '"') {
            parser_fail(parser, error, error_cap, "对象的键必须是字符串");
            json_free(object);
            return NULL;
        }
        Json *key = parse_string(parser, error, error_cap);
        if (key == NULL) {
            json_free(object);
            return NULL;
        }
        parser_skip_ws(parser);
        if (parser->pos >= parser->length || parser->text[parser->pos] != ':') {
            parser_fail(parser, error, error_cap, "对象的键后面缺少冒号");
            json_free(key);
            json_free(object);
            return NULL;
        }
        parser->pos++;
        Json *value = parse_value(parser, depth + 1, error, error_cap);
        if (value == NULL || json_object_set(object, key->as.string, value) != 0) {
            json_free(value);
            json_free(key);
            json_free(object);
            return NULL;
        }
        json_free(key);
        parser_skip_ws(parser);
        if (parser->pos >= parser->length) {
            parser_fail(parser, error, error_cap, "对象没有闭合");
            json_free(object);
            return NULL;
        }
        char byte = parser->text[parser->pos++];
        if (byte == ',') {
            continue;
        }
        if (byte == '}') {
            return object;
        }
        parser_fail(parser, error, error_cap, "对象成员之间缺少逗号");
        json_free(object);
        return NULL;
    }
}

static Json *parse_value(Parser *parser, int depth, char *error, size_t error_cap) {
    if (depth > MAX_DEPTH) {
        parser_fail(parser, error, error_cap, "JSON 嵌套太深");
        return NULL;
    }
    parser_skip_ws(parser);
    if (parser->pos >= parser->length) {
        parser_fail(parser, error, error_cap, "JSON 提前结束");
        return NULL;
    }
    char byte = parser->text[parser->pos];
    switch (byte) {
        case '{':
            return parse_object(parser, depth, error, error_cap);
        case '[':
            return parse_array(parser, depth, error, error_cap);
        case '"':
            return parse_string(parser, error, error_cap);
        case 't':
            if (parser_match(parser, "true")) {
                return json_bool_value(1);
            }
            break;
        case 'f':
            if (parser_match(parser, "false")) {
                return json_bool_value(0);
            }
            break;
        case 'n':
            if (parser_match(parser, "null")) {
                return json_null_value();
            }
            break;
        default:
            if (byte == '-' || (byte >= '0' && byte <= '9')) {
                return parse_number(parser, error, error_cap);
            }
            break;
    }
    parser_fail(parser, error, error_cap, "不认识的 JSON 记号");
    return NULL;
}

Json *json_parse(const char *text, char *error, size_t error_cap) {
    if (error != NULL && error_cap > 0) {
        error[0] = '\0';
    }
    if (text == NULL) {
        if (error != NULL && error_cap > 0) {
            snprintf(error, error_cap, "JSON 文本为空");
        }
        return NULL;
    }
    Parser parser = {text, strlen(text), 0};
    Json *value = parse_value(&parser, 0, error, error_cap);
    if (value == NULL) {
        return NULL;
    }
    parser_skip_ws(&parser);
    if (parser.pos != parser.length) {
        parser_fail(&parser, error, error_cap, "JSON 末尾有多余内容");
        json_free(value);
        return NULL;
    }
    return value;
}

/* ------------------------------------------------------------------ */
/* 序列化                                                              */
/* ------------------------------------------------------------------ */

static int render_string(Buffer *out, const char *text) {
    if (buffer_putc(out, '"') != 0) {
        return -1;
    }
    for (const unsigned char *cursor = (const unsigned char *)text; *cursor != 0; cursor++) {
        switch (*cursor) {
            case '"':
                if (buffer_puts(out, "\\\"") != 0) {
                    return -1;
                }
                break;
            case '\\':
                if (buffer_puts(out, "\\\\") != 0) {
                    return -1;
                }
                break;
            case '\b':
                if (buffer_puts(out, "\\b") != 0) {
                    return -1;
                }
                break;
            case '\f':
                if (buffer_puts(out, "\\f") != 0) {
                    return -1;
                }
                break;
            case '\n':
                if (buffer_puts(out, "\\n") != 0) {
                    return -1;
                }
                break;
            case '\r':
                if (buffer_puts(out, "\\r") != 0) {
                    return -1;
                }
                break;
            case '\t':
                if (buffer_puts(out, "\\t") != 0) {
                    return -1;
                }
                break;
            default:
                if (*cursor < 0x20) {
                    char escape[8];
                    snprintf(escape, sizeof escape, "\\u%04x", (unsigned)*cursor);
                    if (buffer_puts(out, escape) != 0) {
                        return -1;
                    }
                } else if (buffer_putc(out, (char)*cursor) != 0) {
                    return -1;
                }
                break;
        }
    }
    return buffer_putc(out, '"');
}

static int render_value(Buffer *out, const Json *value) {
    if (value == NULL) {
        return buffer_puts(out, "null");
    }
    switch (value->type) {
        case JSON_NULL:
            return buffer_puts(out, "null");
        case JSON_BOOL:
            return buffer_puts(out, value->as.boolean ? "true" : "false");
        case JSON_NUMBER: {
            char text[64];
            double number = value->as.number;
            if (!isfinite(number)) {
                snprintf(text, sizeof text, "null");
            } else if (fabs(number) < 9.0e15 && number == (double)(long long)number) {
                snprintf(text, sizeof text, "%lld", (long long)number);
            } else {
                snprintf(text, sizeof text, "%.17g", number);
            }
            return buffer_puts(out, text);
        }
        case JSON_STRING:
            return render_string(out, value->as.string);
        case JSON_ARRAY: {
            if (buffer_putc(out, '[') != 0) {
                return -1;
            }
            for (size_t index = 0; index < value->as.array.count; index++) {
                if (index > 0 && buffer_putc(out, ',') != 0) {
                    return -1;
                }
                if (render_value(out, value->as.array.items[index]) != 0) {
                    return -1;
                }
            }
            return buffer_putc(out, ']');
        }
        case JSON_OBJECT: {
            if (buffer_putc(out, '{') != 0) {
                return -1;
            }
            for (size_t index = 0; index < value->as.object.count; index++) {
                if (index > 0 && buffer_putc(out, ',') != 0) {
                    return -1;
                }
                if (render_string(out, value->as.object.keys[index]) != 0) {
                    return -1;
                }
                if (buffer_putc(out, ':') != 0) {
                    return -1;
                }
                if (render_value(out, value->as.object.values[index]) != 0) {
                    return -1;
                }
            }
            return buffer_putc(out, '}');
        }
    }
    return -1;
}

char *json_render(const Json *value) {
    Buffer out = {NULL, 0, 0};
    if (buffer_reserve(&out, 0) != 0) {
        return NULL;
    }
    out.data[0] = '\0';
    if (render_value(&out, value) != 0) {
        free(out.data);
        return NULL;
    }
    return out.data;
}
