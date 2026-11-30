# dotnet/http：C# + .NET 8 `System.Net.HttpListener`（零 NuGet）

同一份 NLZ 说明书 → 一个可 `dotnet build` 的 C# 服务：真 HTTP 服务、内存存储、CRUD、规则校验、
逐条接口自测。**只用 .NET 8 框架自带库**（`System.Net.HttpListener` / `System.Text.Json`），
没有 PackageReference，`NuGet.config` 还把包源清空，门禁离线可跑。

## 产物结构（一个 `.tpl` 一个产物文件）

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `App.csproj.tpl` | `App.csproj` | `net8.0` + `<Nullable>enable</Nullable>`，零 PackageReference |
| `NuGet.config.tpl` | `NuGet.config` | 清空包源：restore 不可能下载包 |
| `Models.cs.tpl` | `Models.cs` | 实体/字段元数据字符串表（路由、表名、kind、默认值、规则、404 文案） |
| `Json.cs.tpl` | `Json.cs` | `System.Text.Json` 封装（中文不转义、对象解析、kind 判定） |
| `Store.cs.tpl` | `Store.cs` | 内存存储（每表自增 id；一把锁；`Reset()` 给测试用） |
| `Routes.cs.tpl` | `Routes.cs` | `static (int, string) Handle(method, path, body)`：匹配 / 校验 / CRUD |
| `ApiTest.cs.tpl` | `ApiTest.cs` | 逐条 NLZ `测试` 断言状态码，失败 exit 1 |
| `Program.cs.tpl` | `Program.cs` | `HttpListener` 真服务 + `--test` 模式 |

## 语义（与 py/node 栈对齐）

- `POST` 201：先应用字段默认值，再查必填（无默认值、非 `id`）→ 422。
- 规则 `字段为空 -> 4xx "消息"`：请求真的带了该字段且是空白字符串才命中；
  状态码与消息都来自说明书（`{{status}}` / `{{message_json}}`）。
- `GET` 列表 200；`GET` 单项 200 / 404（`{{missing_message_json}}`）；
  `PATCH`/`PUT` 200 / 规则 4xx / 404；`DELETE` 204 / 404。
- 路径解析不到实体 → 404；方法不支持 → 405；请求体不是 JSON 对象 → 400；类型不符 → 422。
- 中文实体名/字段名**只做字符串常量 + 下标**，不拼 C# 标识符（模板里没有 `{{ident}}` 生成的符号）。

## 运行

```bash
export PATH="/d/tools/dotnet:$PATH"
dotnet build --nologo -v q
dotnet exec bin/Debug/net8.0/App.dll            # http://127.0.0.1:8080/
dotnet exec bin/Debug/net8.0/App.dll --port 9000
dotnet exec bin/Debug/net8.0/App.dll --test     # 进程内跑全部验收用例
```

## 门禁（`python -m nlz build` 会真跑）

1. `dotnet build --nologo -v q`
2. `dotnet exec bin/Debug/net8.0/App.dll --test`（逐条断言状态码）
3. `dotnet msbuild App.csproj -t:NlzClean -v:q -nologo`（删掉 `bin`/`obj`，产物目录只剩模板展开的文件）

`templates.lock` 由主代理统一重锁；本目录文件集合参与锁定。

## 已知限制 / 环境注意

- **必须用 `dotnet` 宿主启动**（`dotnet App.dll`），不要用 apphost：`<UseAppHost>false</UseAppHost>`。
  原因：本机 DSH 沙箱对「工作区目录里的 exe」禁用 HTTP.sys（`HttpListener.Start()` 抛
  `HttpListenerException: 句柄无效 / native=6`），而从 `D:/tools/dotnet/dotnet.exe`（工作区外）
  启动的进程可以正常用 `HttpListener`。真 HTTP 冒烟测试因此统一走 `dotnet exec ...App.dll`。
- HTTP.sys 的 URL 前缀固定为 `http://127.0.0.1:<port>/`；Windows 上非管理员一般可直接监听本机回环，
  若被 URL ACL 拦掉，需要管理员执行 `netsh http add urlacl`。
- 存储是进程内存：进程退出数据即丢；`--test` 与真服务不共享数据（各自一个进程）。
- 说明书语言不表达的东西（鉴权、分页、持久化）这套模板不实现。
