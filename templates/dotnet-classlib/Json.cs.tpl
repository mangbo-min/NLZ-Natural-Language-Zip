// {{包}}：JSON 编解码层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 零 NuGet：System.Text.Json 是 .NET 运行时自带的框架库，类库/宿主都不额外引用包。
// 出参统一不转义中文（UnsafeRelaxedJsonEscaping），宿主拿到 body 后可直接落日志/回包。
// 请求体一律按 JSON 对象处理：坏 JSON -> 400，解析出来不是对象 -> 400。

using System;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Nlz.Plugin;

internal static class Json
{
    public static readonly JsonSerializerOptions Options = new()
    {
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    /// <summary>节点 → JSON 文本；null 节点输出字面量 null。</summary>
    public static string Text(JsonNode? node) => node is null ? "null" : node.ToJsonString(Options);

    /// <summary>JSON 对象文本 → JsonObject；空文本按 {} 处理；坏 JSON / 非对象返回 null 并给出错误。</summary>
    public static JsonObject? ParseObject(string? text, out string error)
    {
        error = "";
        if (string.IsNullOrWhiteSpace(text)) return new JsonObject();
        try
        {
            var node = JsonNode.Parse(text);
            if (node is JsonObject obj) return obj;
            error = "请求体必须是 JSON 对象";
            return null;
        }
        catch (JsonException)
        {
            error = "请求体不是合法 JSON";
            return null;
        }
    }

    /// <summary>错误响应体：{"detail": 消息}。</summary>
    public static string Error(string message) => Text(new JsonObject { ["detail"] = message });

    /// <summary>规则里的「为空」：只把字符串的空白串算空（和 py 栈一致）。</summary>
    public static bool IsBlank(JsonNode? node)
    {
        return node is JsonValue value
            && value.TryGetValue<string>(out var text)
            && text.Trim().Length == 0;
    }

    /// <summary>请求里的值是否符合字段 kind；字段没带（null）由调用方另行判断。</summary>
    public static bool MatchesKind(JsonNode? node, string kind)
    {
        if (node is null) return false;
        switch (kind)
        {
            case "int":
                return node.GetValueKind() == JsonValueKind.Number
                    && node.AsValue().TryGetValue<long>(out _);
            case "float":
                return node.GetValueKind() == JsonValueKind.Number
                    && node.AsValue().TryGetValue<double>(out _);
            case "bool":
                return node.GetValueKind() is JsonValueKind.True or JsonValueKind.False;
            case "str":
                return node.GetValueKind() == JsonValueKind.String;
            default:
                return false;
        }
    }
}
