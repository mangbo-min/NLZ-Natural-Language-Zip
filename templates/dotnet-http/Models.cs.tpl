// {{包}}：数据模型层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 中文实体名 / 字段名只作为字符串常量存在，绝不拼成 C# 标识符：
// 运行期按 Models.Entities 的下标找实体、按 FieldSpecs 的下标找字段。
// 每个字段带 kind（int/str/bool/float）与默认值；没有默认值的字段就是必填。
// 默认值用 JSON 字面量塞进 object[]，空 object[] 表示「没有默认值」——
// C# 没有 JS 那种 arguments.length 技巧，用数组长度做哨兵最稳。

using System;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace NlzApp;

/// <summary>一个可写字段的元数据（id 是自增主键，不在 FieldSpecs 里）。</summary>
public sealed class Field
{
    public string Name = "";
    public string Kind = "";
    public bool HasDefault;
    public JsonNode? Default;
}

/// <summary>一条「字段为空 -> 4xx + 消息」规则。</summary>
public sealed class Rule
{
    public string Field = "";
    public int Status;
    public string Message = "";
}

/// <summary>一个实体的元数据：路由 / 存储表名 / 字段表 / 规则 / 404 文案。</summary>
public sealed class Entity
{
    public string Name = "";
    public string Route = "";
    public string Table = "";
    public string MissingMessage = "";
    public Field[] FieldSpecs = Array.Empty<Field>();
    public Rule[] Rules = Array.Empty<Rule>();
}

/// <summary>元数据构造助手：把 JSON 字面量（object[]）翻译成 JsonNode 默认值。</summary>
public static class Spec
{
    public static Field Field(string name, string kind, object[] defaults)
    {
        var field = new Field { Name = name, Kind = kind };
        if (defaults.Length > 0)
        {
            field.HasDefault = true;
            field.Default = defaults[0] is null ? null : JsonSerializer.SerializeToNode(defaults[0]);
        }
        return field;
    }
}

public static class Models
{
    public static readonly Entity[] Entities =
    {
{{#entities}}
        new Entity
        {
            Name = "{{name}}",
            Route = {{route_json}},
            Table = "{{table}}",
            MissingMessage = {{missing_message_json}},
            FieldSpecs = new Field[]
            {
{{#fields}}                Spec.Field("{{name}}", "{{kind}}", new object[] { {{default_value_json}} }),
{{/fields}}            },
            Rules = new Rule[]
            {
{{#rules}}                new Rule { Field = "{{field}}", Status = {{status}}, Message = {{message_json}} },
{{/rules}}            },
        },
{{/entities}}
    };
}
