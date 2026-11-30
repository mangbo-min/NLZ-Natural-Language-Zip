// {{包}}：测试宿主（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个用例。
//
// 独立 console 项目（tests/Host.csproj），用 ProjectReference 引用类库（../Nlz.csproj，产物 App.dll），
// 零 NuGet、零测试框架：逐条调用 Nlz.Plugin.Api.Handle 断言状态码。
//   dotnet exec tests/bin/Debug/net8.0/Host.dll --test
// 任何一条不符就打印期望 / 实际，Main 返回 1，进程退出码 1。

using System;
using Nlz.Plugin;

namespace NlzHost;

public static class Program
{
    /// <summary>一条 NLZ `测试`：方法 / 路径 / 请求体 / 期望状态码。</summary>
    public sealed class Case
    {
        public string Method = "";
        public string Path = "";
        public string Body = "{}";
        public int Status;
    }

    // 用例表：每条 NLZ `测试` 一行，顺序与说明书一致（共享同一个进程内存储，
    // 前面的 POST 建出 id=1，后面的 GET/PATCH/DELETE 才有对象）。
    public static readonly Case[] Cases =
    {
{{#entities}}{{#tests}}        new Case { Method = "{{method}}", Path = "{{path}}", Body = """{{body_json}}""", Status = {{status}} },
{{/tests}}{{/entities}}    };

    public static int Main(string[] args)
    {
        if (Array.IndexOf(args, "--test") < 0)
        {
            Console.Error.WriteLine("用法：dotnet exec tests/bin/Debug/net8.0/Host.dll --test");
            return 2;
        }

        var lib = typeof(Api).Assembly;
        Console.WriteLine($"lib: {lib.GetName().Name}.dll ({lib.Location})");
        var failures = 0;
        for (var index = 0; index < Cases.Length; index++)
        {
            var item = Cases[index];
            var (status, body) = Api.Handle(item.Method, item.Path, item.Body);
            if (status == item.Status) continue;
            failures++;
            Console.Error.WriteLine(
                $"FAIL 用例 {index + 1} {item.Method} {item.Path}：期望 {item.Status}，实际 {status}，响应 {body}");
        }
        Console.WriteLine($"ok: {Cases.Length - failures}/{Cases.Length} 条接口用例通过");
        return failures == 0 ? 0 : 1;
    }
}
