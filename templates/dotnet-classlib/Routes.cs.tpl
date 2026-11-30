// {{包}}：路由层 + DLL 唯一公开 API（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 类库不监听端口、不碰网络：HTTP 语义只保留在方法 / 路径 / 状态码上，
// 由宿主自己决定怎么把请求喂进来。公开面只有一个方法：
//
//     var (status, body) = Nlz.Plugin.Api.Handle("POST", "/tasks", "{\"title\":\"x\"}");
//
// 状态码语义对齐 py / dotnet 栈：POST 201 / GET 200 / PATCH(PUT) 200 / DELETE 204 /
// 单项缺失 404；必填字段（没有默认值、非 id）缺失 -> 422（pydantic 语义）；
// 规则命中用规则自带状态码；请求里带了但类型不符 -> 422；
// 路径匹配不到实体 -> 404；方法不支持 -> 405；请求体不是 JSON 对象 -> 400。

using System;
using System.Text.Json.Nodes;

namespace Nlz.Plugin;

/// <summary>DLL 的唯一公开入口：进程内路由 + 校验 + CRUD，全部同步、无 I/O。</summary>
public static class Api
{
    /// <summary>处理一次调用：method / path / body → (状态码, 响应体)。</summary>
    public static (int Status, string Body) Handle(string method, string path, string body)
    {
        var target = (path ?? "/").Split('?')[0].TrimEnd('/');
        if (target.Length == 0) target = "/";

        Entity? entity = null;
        string? rawId = null;
        var best = -1;
        foreach (var candidate in Models.Entities)
        {
            // 最长路由前缀优先，避免 /a 把 /a/b 吃掉。
            if (target == candidate.Route)
            {
                if (candidate.Route.Length > best)
                {
                    best = candidate.Route.Length;
                    entity = candidate;
                    rawId = null;
                }
                continue;
            }
            var prefix = candidate.Route + "/";
            if (!target.StartsWith(prefix, StringComparison.Ordinal)) continue;
            var rest = target.Substring(prefix.Length);
            if (rest.Length == 0 || rest.Contains('/')) continue;
            if (candidate.Route.Length > best)
            {
                best = candidate.Route.Length;
                entity = candidate;
                rawId = rest;
            }
        }

        if (entity is null) return (404, Json.Error("路由不存在"));
        if (rawId is null) return Collection(entity, method, body);
        if (!long.TryParse(rawId, out var id) || id <= 0) return (404, Json.Error(entity.MissingMessage));
        return Item(entity, method, id, body);
    }

    private static (int Status, string Body) Collection(Entity entity, string? method, string? body)
    {
        switch ((method ?? "").ToUpperInvariant())
        {
            case "GET":
                return (200, Json.Text(Store.ListAll(entity.Table, entity)));
            case "POST":
                return Create(entity, body);
            default:
                return (405, Json.Error("方法不支持"));
        }
    }

    private static (int Status, string Body) Create(Entity entity, string? body)
    {
        var payload = Json.ParseObject(body, out var error);
        if (payload is null) return (400, Json.Error(error));
        ApplyDefaults(entity, payload);
        if (FindMissing(entity, payload) is { } missing)
            return (422, Json.Error($"字段 {missing} 为必填"));
        if (Validate(entity, payload) is { } rule)
            return (rule.Status, Json.Error(rule.Message));
        if (FindTypeError(entity, payload) is { } typeError)
            return (422, Json.Error(typeError));
        return (201, Json.Text(Store.Insert(entity.Table, entity, payload)));
    }

    private static (int Status, string Body) Item(Entity entity, string? method, long id, string? body)
    {
        switch ((method ?? "").ToUpperInvariant())
        {
            case "GET":
            {
                var row = Store.Get(entity.Table, entity, id);
                return row is null ? (404, Json.Error(entity.MissingMessage)) : (200, Json.Text(row));
            }
            case "PATCH":
            case "PUT":
                return Update(entity, id, body);
            case "DELETE":
                return Store.Delete(entity.Table, id)
                    ? (204, "")
                    : (404, Json.Error(entity.MissingMessage));
            default:
                return (405, Json.Error("方法不支持"));
        }
    }

    private static (int Status, string Body) Update(Entity entity, long id, string? body)
    {
        var payload = Json.ParseObject(body, out var error);
        if (payload is null) return (400, Json.Error(error));
        if (FindMissing(entity, payload) is { } missing)
            return (422, Json.Error($"字段 {missing} 为必填"));
        if (Validate(entity, payload) is { } rule)
            return (rule.Status, Json.Error(rule.Message));
        if (FindTypeError(entity, payload) is { } typeError)
            return (422, Json.Error(typeError));
        var row = Store.Update(entity.Table, entity, id, payload);
        return row is null ? (404, Json.Error(entity.MissingMessage)) : (200, Json.Text(row));
    }

    /// <summary>POST 时补齐缺省字段；PATCH 不补，保持「只改传进来的字段」。</summary>
    private static void ApplyDefaults(Entity entity, JsonObject payload)
    {
        foreach (var field in entity.FieldSpecs)
            if (field.HasDefault && !payload.ContainsKey(field.Name))
                payload[field.Name] = field.Default?.DeepClone();
    }

    /// <summary>必填 = 没有默认值的可写字段（id 不在 FieldSpecs 里）。</summary>
    private static string? FindMissing(Entity entity, JsonObject payload)
    {
        foreach (var field in entity.FieldSpecs)
            if (!field.HasDefault && !payload.ContainsKey(field.Name))
                return field.Name;
        return null;
    }

    /// <summary>规则只有一种：字段为空 -> 4xx + 消息；只在请求真的带上该字段时校验。</summary>
    private static Rule? Validate(Entity entity, JsonObject payload)
    {
        foreach (var rule in entity.Rules)
            if (payload.TryGetPropertyValue(rule.Field, out var value) && Json.IsBlank(value))
                return rule;
        return null;
    }

    /// <summary>只校验请求里真的带了的字段的类型。</summary>
    private static string? FindTypeError(Entity entity, JsonObject payload)
    {
        foreach (var field in entity.FieldSpecs)
            if (payload.TryGetPropertyValue(field.Name, out var value) && !Json.MatchesKind(value, field.Kind))
                return $"字段 {field.Name} 的类型应为 {field.Kind}";
        return null;
    }
}
