// {{包}}：内存存储层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 多实体共用这一层：表名与字段表由调用方传进来，这里不写死任何实体名。
// 进程内 Dictionary + List（零依赖、不落盘，DLL 卸载/进程退出即清空）；
// 一把锁保证宿主多线程调用 Handle 时也是安全的。id 每张表各自自增（和 py / node 栈一致）。

using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;

namespace Nlz.Plugin;

internal sealed class Record
{
    public long Id;
    public JsonObject Values = new();
}

internal static class Store
{
    private static readonly object Gate = new();
    private static readonly Dictionary<string, List<Record>> Tables = new(StringComparer.Ordinal);
    private static readonly Dictionary<string, long> NextIds = new(StringComparer.Ordinal);

    /// <summary>清空全部表：同一个宿主进程里想从干净状态重跑用例时调用（宿主测试入口用不到，进程本来就新）。</summary>
    public static void Reset()
    {
        lock (Gate)
        {
            Tables.Clear();
            NextIds.Clear();
        }
    }

    public static JsonObject Insert(string table, Entity entity, JsonObject payload)
    {
        lock (Gate)
        {
            if (!NextIds.TryGetValue(table, out var next)) next = 1;
            NextIds[table] = next + 1;
            var record = new Record { Id = next };
            foreach (var field in entity.FieldSpecs)
            {
                if (payload.TryGetPropertyValue(field.Name, out var value))
                    record.Values[field.Name] = value?.DeepClone();
                else if (field.HasDefault)
                    record.Values[field.Name] = field.Default?.DeepClone();
            }
            if (!Tables.TryGetValue(table, out var rows))
            {
                rows = new List<Record>();
                Tables[table] = rows;
            }
            rows.Add(record);
            return ToJson(entity, record);
        }
    }

    public static JsonArray ListAll(string table, Entity entity)
    {
        lock (Gate)
        {
            var items = new JsonArray();
            if (Tables.TryGetValue(table, out var rows))
                foreach (var record in rows)
                    items.Add(ToJson(entity, record));
            return items;
        }
    }

    public static JsonObject? Get(string table, Entity entity, long id)
    {
        lock (Gate)
        {
            if (!Tables.TryGetValue(table, out var rows)) return null;
            foreach (var record in rows)
                if (record.Id == id) return ToJson(entity, record);
            return null;
        }
    }

    /// <summary>局部更新：只覆盖 payload 里真的出现的字段。</summary>
    public static JsonObject? Update(string table, Entity entity, long id, JsonObject payload)
    {
        lock (Gate)
        {
            if (!Tables.TryGetValue(table, out var rows)) return null;
            foreach (var record in rows)
            {
                if (record.Id != id) continue;
                foreach (var field in entity.FieldSpecs)
                    if (payload.TryGetPropertyValue(field.Name, out var value))
                        record.Values[field.Name] = value?.DeepClone();
                return ToJson(entity, record);
            }
            return null;
        }
    }

    public static bool Delete(string table, long id)
    {
        lock (Gate)
        {
            if (!Tables.TryGetValue(table, out var rows)) return false;
            var before = rows.Count;
            rows.RemoveAll(record => record.Id == id);
            return rows.Count < before;
        }
    }

    /// <summary>出参：id 在前，其余字段按实体字段顺序（JsonObject 保序）。</summary>
    private static JsonObject ToJson(Entity entity, Record record)
    {
        var result = new JsonObject { ["id"] = record.Id };
        foreach (var field in entity.FieldSpecs)
            if (record.Values.TryGetPropertyValue(field.Name, out var value))
                result[field.Name] = value?.DeepClone();
        return result;
    }
}
