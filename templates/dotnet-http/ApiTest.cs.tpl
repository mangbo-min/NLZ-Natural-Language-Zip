// {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个用例。
//
// 直接调 Routes.Handle（不 mock），按说明书顺序执行、共享同一份内存存储：
// 前面的 POST 建出 id=1，后面的 GET/PATCH/DELETE 才有对象（和 node 栈的顺序语义一致）。
// 只断言状态码；任何一条不符就打印期望 / 实际，Run() 返回 1，进程退出码 1。

using System;

namespace NlzApp;

public static class ApiTest
{
    public sealed class Case
    {
        public string Method = "";
        public string Path = "";
        public string Body = "{}";
        public int Status;
    }

    // 用例表：每条 NLZ `测试` 一行。方法 / 路径 / 请求体 / 期望状态码都来自说明书。
    public static readonly Case[] Cases =
    {
{{#entities}}{{#tests}}        new Case { Method = "{{method}}", Path = "{{path}}", Body = """{{body_json}}""", Status = {{status}} },
{{/tests}}{{/entities}}    };

    public static int Run()
    {
        Store.Reset();
        var failures = 0;
        for (var index = 0; index < Cases.Length; index++)
        {
            var item = Cases[index];
            var (status, body) = Routes.Handle(item.Method, item.Path, item.Body);
            if (status == item.Status) continue;
            failures++;
            Console.Error.WriteLine(
                $"FAIL 用例 {index + 1} {item.Method} {item.Path}：期望 {item.Status}，实际 {status}，响应 {body}");
        }
        Console.WriteLine($"ok: {Cases.Length - failures}/{Cases.Length} 条接口用例通过");
        return failures == 0 ? 0 : 1;
    }
}
