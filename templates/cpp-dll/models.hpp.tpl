// {{包}}：实体元数据表（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 中文实体名 / 字段名只作为字符串常量存在，C++ 标识符一律用索引与固定英文名，
// 这样说明书里写「任务」「标题」也不要求编译器接受非 ASCII 标识符。
//
// 这张表编进 DLL 的只读数据里，不导出：宿主只通过 nlz_handle 的返回码与 JSON 观察它。
// 每个字段一行，第二列是默认值：
//   {"title", }           ← 没有默认值（尾逗号只产生一个实参），即必填
//   {"done", false}       ← 有默认值
// 必填 = 没有默认值的可写字段（id 是自增主键，不在表里），缺了按 422 处理。
#pragma once

#include <string>
#include <vector>

#include "json.hpp"

namespace nlz {

struct FieldMeta {
  const char* name;
  bool has_default;
  Json default_value;

  FieldMeta(const char* field_name)
      : name(field_name), has_default(false), default_value() {}

  FieldMeta(const char* field_name, bool value)
      : name(field_name), has_default(true), default_value(Json::boolean(value)) {}

  FieldMeta(const char* field_name, int value)
      : name(field_name), has_default(true), default_value(Json::integer(value)) {}

  FieldMeta(const char* field_name, long long value)
      : name(field_name), has_default(true), default_value(Json::integer(value)) {}

  FieldMeta(const char* field_name, double value)
      : name(field_name), has_default(true), default_value(Json::number(value)) {}

  FieldMeta(const char* field_name, const char* value)
      : name(field_name), has_default(true), default_value(Json::string(value)) {}
};

/// 规则只有一种：字段为空 -> 状态码 + 消息。
struct RuleMeta {
  const char* field;
  int status;
  const char* message;
};

/// 一个实体的静态元数据：路由前缀 / 表名 / 404 文案 / 可写字段 / 规则。
struct EntityMeta {
  const char* route;
  const char* table;
  const char* missing_message;
  std::vector<FieldMeta> fields;
  std::vector<RuleMeta> rules;
};

inline const std::vector<EntityMeta> ENTITIES = {
{{#entities}}
    EntityMeta{
        {{route_json}},
        "{{table}}",
        {{missing_message_json}},
        {
{{#fields}}            {"{{name}}", {{default_value_json}}},
{{/fields}}
        },
        {
{{#rules}}            {"{{field}}", {{status}}, "{{message}}"},
{{/rules}}
        },
    },
{{/entities}}
};

}  // namespace nlz
