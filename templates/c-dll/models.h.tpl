/* {{包}}：实体元数据声明（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 元数据是纯数据表：路由 / 表名 / 404 文案 / 字段默认值 / 规则，全是字符串与数字，
 * 没有函数指针，因此可以安全地放在 DLL 的只读数据段里，由 nlz_handle 每次调用查表。
 */
#ifndef NLZ_MODELS_H
#define NLZ_MODELS_H

#include <stddef.h>

/*
 * 每个实体带自己的字段表 / 规则表，数组以 name（或 field）为 NULL 的哨兵结尾。
 * 中文实体名、字段名、路由都只作为字符串常量出现，绝不拼进 C 标识符。
 */
typedef struct FieldDef {
    const char *name;
    const char *kind;         /* int / str / bool / float（说明书原样） */
    const char *default_json; /* JSON 字面量文本；没有默认值时是空串 "" */
} FieldDef;

typedef struct RuleDef {
    const char *field;
    int status;
    const char *message;
} RuleDef;

typedef struct EntityDef {
    const char *route;
    const char *table;
    const char *missing_message_json; /* 404 文案的 JSON 文本（带引号），直接拼进 {"detail":…} */
    const FieldDef *fields;
    const RuleDef *rules;
} EntityDef;

extern const EntityDef NLZ_ENTITIES[];
extern const size_t NLZ_ENTITY_COUNT;

#endif
