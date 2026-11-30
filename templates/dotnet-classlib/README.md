# dotnet/classlib：C# + .NET 8 **类库 DLL**（classlib，零 NuGet）+ 独立测试宿主

同一份 NLZ 说明书 → 一个可 `dotnet build` 的 **类库**（`OutputType=Library`，产物 `App.dll`），
外加一个**独立 console 测试宿主** `tests/Host.csproj`（`ProjectReference` 指向类库，零 NuGet、零测试框架）。
类库不监听端口、不碰网络：HTTP 语义只保留在 `method / path / 状态码` 上，由宿主自己决定怎么接管道。
**只用 .NET 8 框架自带库**（`System.Text.Json`），没有 PackageReference，`NuGet.config` 把包源清空，
门禁离线可跑。

## 公开 API（DLL 唯一对外面）

```csharp
namespace Nlz.Plugin;

public static class Api
{
    public static (int Status, string Body) Handle(string method, string path, string body);
}
```

调用示例（宿主或任何 .NET 进程）：

```csharp
var (status, body) = Nlz.Plugin.Api.Handle("POST", "/tasks", "{\"title\":\"买菜\"}");
// status = 201，body = {"id":1,"title":"买菜","done":false}
```

其余类型（`Models` / `Json` / `Store` / `Entity` / `Field` / `Rule`）全部 `internal`：
DLL 的公开面只有 `Api.Handle` 一个方法。

## 产物结构（一个 `.tpl` 一个产物文件）

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `Nlz.csproj.tpl` | `Nlz.csproj` | `net8.0` 类库（`OutputType=Library`、`AssemblyName=App`、`RootNamespace=Nlz.Plugin`），零 PackageReference；末尾 `NlzClean` 目标删 `bin/obj/tests/bin/tests/obj` |
| `NuGet.config.tpl` | `NuGet.config` | 清空包源：restore 不可能下载包（`tests/` 项目向上继承） |
| `Models.cs.tpl` | `Models.cs` | 实体/字段元数据字符串表（路由、表名、kind、默认值、规则、404 文案） |
| `Json.cs.tpl` | `Json.cs` | `System.Text.Json` 封装（中文不转义、对象解析、kind 判定） |
| `Store.cs.tpl` | `Store.cs` | 进程内存储（每表自增 id；一把锁） |
| `Routes.cs.tpl` | `Routes.cs` | `public static Api.Handle(method, path, body)`：匹配 / 校验 / CRUD |
| `Host.csproj.tpl` | `tests/Host.csproj` | 测试宿主（`OutputType=Exe`，`ProjectReference Include="../Nlz.csproj"`） |
| `Host.cs.tpl` | `tests/Program.cs` | `CASES[]` 用例表：逐条调 `Api.Handle` 断言状态码，失败 exit 1 |

> **模板文件名是平的**：NLZ 引擎只接受 `[A-Za-z0-9._-]` 的 `from`（不能带子目录），
> 所以宿主模板叫 `Host.csproj.tpl` / `Host.cs.tpl`，靠 `meta.json` 的 `outputs` 映射到
> `tests/Host.csproj` / `tests/Program.cs`。

## 构建 / 运行

```bash
export PATH="/d/tools/dotnet:$PATH"
dotnet build Nlz.csproj --nologo -v q            # 类库 → bin/Debug/net8.0/App.dll
dotnet build tests/Host.csproj --nologo -v q     # 宿主 → tests/bin/Debug/net8.0/Host.dll
dotnet exec tests/bin/Debug/net8.0/Host.dll --test
```

宿主输出形如：

```text
lib: App.dll (.../tests/bin/Debug/net8.0/App.dll)
ok: 8/8 条接口用例通过
```

## 门禁（`python -m nlz build` 会真跑）

1. `dotnet build Nlz.csproj --nologo -v q`（类库）
2. `dotnet build tests/Host.csproj --nologo -v q`（宿主，顺带构建类库）
3. `dotnet exec tests/bin/Debug/net8.0/Host.dll --test`（逐条断言状态码，失败退出码 1）
4. `dotnet msbuild Nlz.csproj -t:NlzClean -v:q -nologo`（删掉 `bin/obj` 与 `tests/bin`、`tests/obj`，
   产物目录只剩模板展开的源文件，`App.dll` 也随之清掉 → audit 与确定性比对成立）

离线：`NuGet.config` 已 `<clear/>` 包源；两个项目都没有 `PackageReference`，restore 只用本机 SDK
自带的 targeting pack，不可能联网下载。

## 语义（与 py / dotnet 栈对齐）

- `POST` 201：先应用字段默认值（`{{default_value_json}}`），再查必填（无默认值、非 `id`）→ 422。
- 规则 `字段为空 -> 4xx "消息"`：请求真的带了该字段且是空白字符串才命中；状态码与消息来自说明书。
- `GET` 列表 200；`GET` 单项 200 / 404（`{{missing_message_json}}`）；
  `PATCH`/`PUT` 200 / 规则 4xx / 404（与 py 栈的 pydantic 语义一致：必填字段仍要带齐，否则 422）；
  `DELETE` 204 / 404。
- 路径解析不到实体 → 404；方法不支持 → 405；请求体不是 JSON 对象 → 400；类型不符 → 422。
- 中文实体名/字段名**只做字符串常量 + 下标**，不拼 C# 标识符。

## 示例

- `examples/dotnetlib.nlz`：单实体 8 条用例（201/200/200/400/422/200/204/404）。
- `examples/dotnetlib-multi.nlz`：两实体（商品 / 订单）12 条用例，共用同一份存储与同一个 `Handle`。

## 已知限制 / 环境注意

- **不启动 HTTP**：`Handle` 只做进程内路由 + 校验 + CRUD；要对外服务需宿主自己接 `HttpListener`/Kestrel。
- 存储是进程内存：宿主进程退出数据即丢；`App.dll` 被同一进程多次加载也不会共享状态。
- 需要 `dotnet` 在 PATH 上（本机是 `D:/tools/dotnet/dotnet.exe`）；系统 PATH 里残缺的
  `C:\Program Files\dotnet` 不可用。
- 只断言状态码（NLZ 测试语言的表达边界）；请求体 / 响应体语义靠模板固定实现。
- 与 `dotnet/http` 的模板查重相似度约 0.36（`nlz templates dups`，阈值 0.3）：同语言、同 JSON/存储语义，
  属于可解释的相似；结构差异是 classlib 没有 `Program.cs`/HTTP 层，多出 `tests/` 宿主。
- `templates.lock` 由主代理统一重锁；本目录文件集合参与锁定。

## 工具链

.NET SDK 8.0.428（`D:/tools/dotnet`），门禁离线、零 NuGet。
