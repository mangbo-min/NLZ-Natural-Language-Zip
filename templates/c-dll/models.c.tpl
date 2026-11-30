/* {{包}}：实体元数据字符串表（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 路由 / 字段 / 默认值 / 规则都在这张表里；中文名只做字符串常量，
 * C 侧用 NLZ_ENTITY_COUNT 与「name 为 NULL 的哨兵」遍历，不生成中文标识符。
 * 这张表是 DLL 的私有数据：宿主看不到它，只能通过 nlz_handle 的返回码与 JSON 响应观察。
 */
#include "models.h"

#include <stddef.h>

/*
 * 默认值在编译期变成 JSON 文本：
 *   NLZ_DEFAULT_TEXT()        → ""（没有默认值）
 *   NLZ_DEFAULT_TEXT(false)   → "false"
 *   NLZ_DEFAULT_TEXT(0)       → "0"
 *   NLZ_DEFAULT_TEXT("abc")   → "\"abc\""（正好是 JSON 字符串文本）
 * 运行时 json_parse 一次就能拿到带类型的值，不必为每种字段类型写一段代码。
 */
#define NLZ_DEFAULT_TEXT(...) #__VA_ARGS__

const EntityDef NLZ_ENTITIES[] = {
{{#entities}}
    {
        {{route_json}},
        "{{table}}",
        NLZ_DEFAULT_TEXT({{missing_message_json}}),
        (const FieldDef[]){
{{#fields}}
            { "{{name}}", "{{kind}}", NLZ_DEFAULT_TEXT({{default_value_json}}) },
{{/fields}}
            { NULL, NULL, NULL },
        },
        (const RuleDef[]){
{{#rules}}
            { "{{field}}", {{status}}, "{{message}}" },
{{/rules}}
            { NULL, 0, NULL },
        },
    },
{{/entities}}
    { NULL, NULL, NULL, NULL, NULL },
};

const size_t NLZ_ENTITY_COUNT = sizeof(NLZ_ENTITIES) / sizeof(NLZ_ENTITIES[0]) - 1;
