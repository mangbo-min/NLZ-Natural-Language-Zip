// {{包}}：应用入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 真服务用 System.Net.HttpListener（HTTP.sys，.NET 8 自带，零 NuGet）：
//   dotnet App.dll                  → 起服务，默认 http://127.0.0.1:8080/
//   dotnet App.dll --port 9000      → 换端口
//   dotnet App.dll --test           → 进程内跑 NLZ 的全部接口用例（不占端口、不起 HTTP.sys）
// 路由 / 校验在 Routes.cs，存储层在 Store.cs，JSON 在 Json.cs。

using System;
using System.IO;
using System.Net;
using System.Text;

namespace NlzApp;

public static class Program
{
    public const string Package = "{{包}}";

    public static int Main(string[] args)
    {
        if (Array.IndexOf(args, "--test") >= 0) return ApiTest.Run();
        var port = 8080;
        for (var index = 0; index < args.Length - 1; index++)
            if (args[index] == "--port"
                && int.TryParse(args[index + 1], out var parsed)
                && parsed is > 0 and < 65536)
                port = parsed;
        return Serve(port);
    }

    private static int Serve(int port)
    {
        var listener = new HttpListener();
        listener.Prefixes.Add($"http://127.0.0.1:{port}/");
        try
        {
            listener.Start();
        }
        catch (Exception error) when (error is HttpListenerException or PlatformNotSupportedException)
        {
            Console.Error.WriteLine($"HttpListener 启动失败（HTTP.sys 不可用，端口 {port}）：{error.Message}");
            Console.Error.WriteLine("提示：Windows 上 HttpListener 走 HTTP.sys；受限账户/沙箱可能拒绝（原生错误码 5/6/1114）。");
            return 2;
        }
        Console.WriteLine($"listening on http://127.0.0.1:{port}/ （包 {Package}）");
        while (true)
        {
            HttpListenerContext context;
            try
            {
                context = listener.GetContext();
            }
            catch (HttpListenerException)
            {
                continue;
            }
            Handle(context);
        }
    }

    private static void Handle(HttpListenerContext context)
    {
        var path = context.Request.Url?.AbsolutePath ?? "/";
        var body = ReadBody(context.Request);
        (int Status, string Body) result;
        try
        {
            result = Routes.Handle(context.Request.HttpMethod, path, body);
        }
        catch (Exception error)
        {
            result = (500, Json.Error("服务器内部错误：" + error.Message));
        }
        try
        {
            context.Response.StatusCode = result.Status;
            context.Response.ContentType = "application/json; charset=utf-8";
            if (result.Status == 204)
            {
                context.Response.ContentLength64 = 0;
            }
            else
            {
                var bytes = Encoding.UTF8.GetBytes(result.Body);
                context.Response.ContentLength64 = bytes.Length;
                context.Response.OutputStream.Write(bytes, 0, bytes.Length);
            }
        }
        finally
        {
            context.Response.Close();
        }
    }

    private static string ReadBody(HttpListenerRequest request)
    {
        if (!request.HasEntityBody) return "";
        using var reader = new StreamReader(request.InputStream, request.ContentEncoding ?? Encoding.UTF8);
        return reader.ReadToEnd();
    }
}
