/* {{包}}：最小 JSON 声明（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 和 c/socket 栈共用同一份 JSON 子集：动态库同样只需要对象 / 数组 / 标量与渲染，
 * 区别是不自己监听端口——宿主进程调用 nlz_handle 时，响应体就在这条链上生成、
 * 由调用方给的 char *resp 收走，所以这里不引入任何 IO / 网络头。
 */
#ifndef NLZ_JSON_H
#define NLZ_JSON_H

#include <stddef.h>

typedef enum JsonType {
    JSON_NULL = 0,
    JSON_BOOL,
    JSON_NUMBER,
    JSON_STRING,
    JSON_ARRAY,
    JSON_OBJECT
} JsonType;

typedef struct Json Json;

struct Json {
    JsonType type;
    union {
        int boolean;
        double number;
        char *string;
        struct {
            Json **items;
            size_t count;
            size_t capacity;
        } array;
        struct {
            char **keys;
            Json **values;
            size_t count;
            size_t capacity;
        } object;
    } as;
};

/* 解析一段 JSON 文本；失败返回 NULL，error 里留一句原因（可为 NULL）。 */
Json *json_parse(const char *text, char *error, size_t error_cap);

/* 释放整棵树（NULL 安全）。 */
void json_free(Json *value);

/* 深拷贝（NULL 返回 NULL）。 */
Json *json_clone(const Json *value);

Json *json_number(double value);
Json *json_string(const char *text);
Json *json_object(void);
Json *json_array(void);

/* 增量写入：成功返回 0。json_object_set 接管 value 的所有权。 */
int json_object_set(Json *object, const char *key, Json *value);
int json_array_push(Json *array, Json *value);

/* 取对象字段：不是对象或没有这个键时返回 NULL。 */
const Json *json_object_get(const Json *object, const char *key);

/* 规则里的「为空」：null 或去掉两端空白后为空串才算空；字段缺席（NULL）不算空。 */
int json_is_blank(const Json *value);

/* 序列化成一行 JSON 文本；调用方负责 free。失败返回 NULL。 */
char *json_render(const Json *value);

#endif
