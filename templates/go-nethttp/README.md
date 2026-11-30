# go/net-http 模板

Go 1.27 + 标准库 `net/http`，**零第三方依赖**（`encoding/json` / `sync` / `strconv` 也都是标准库）。
一份 NLZ 说明书 → 一个可 `go run .` 的真实 HTTP 服务 + `go test` 验收用例。

## 产物（`meta.json` 的 `outputs`）

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `go.mod.tpl` | `go.mod` | 模块声明；无依赖，所以门禁不需要 `go mod tidy`、不需要联网 |
| `models.go.tpl` | `models.go` | 实体元数据：路由 / 表名 / 字段（含 `Kind`、`DefaultJSON`）/ 规则 / 404 文案 |
| `store.go.tpl` | `store.go` | 进程内存储：`map[string][]Record` + 自增 id，一把锁管全部读写 |
| `routes.go.tpl` | `routes.go` | `Handle(method, path, body string) (int, string)`：路由匹配 + 校验 + CRUD |
| `main.go.tpl` | `main.go` | `net/http` 真实服务，请求体交给 `Handle`；`go run . 127.0.0.1:8080` |
| `api_test.go.tpl` | `api_test.go` | 每条 NLZ `测试` 语句一个 `func Test_xxx`，直接调 `Handle` 断言状态码 |

全部产物是**同一个 `package main` 目录**，所以没有任何模块内 import 路径，
中文 `包` 名不会把 import path 搞坏（`go.mod` 的 `module` 行仍要求 ASCII）。

## 状态码（对齐 py/fastapi + pydantic）

| 情况 | 状态码 |
| --- | --- |
| `POST` 成功 | 201（返回记录，含自增 id） |
| `GET` 列表 / 单项 | 200 |
| `PATCH` / `PUT` 成功 | 200 |
| `DELETE` 成功 | 204（无 body） |
| 行不存在 / 路由不存在 / id 不是正整数 | 404（`{{missing_message_json}}`） |
| 规则违反（`字段为空 -> 4xx`） | 说明书里写的 4xx + `{{message_json}}` |
| POST/PATCH/PUT 缺必填字段 | 422（必填 = 无默认值且非 id） |
| 请求体不是 JSON 对象 | 400 |
| 方法不支持 | 405 |

创建顺序和 pydantic 一致：**解析 → 补默认值（仅 POST）→ 必填 422 → 规则 4xx → 201**。
PATCH/PUT 不补默认值（保持「只改传进来的字段」），但必填字段照样要齐。

## 中文实体名 / 字段名怎么处理

不生成 Go 标识符。实体元数据是**字符串表 + 下标命名**：

```go
var Entities = []Entity{{
    Ident: "商品", Route: "/products", Table: "products", Missing: "商品不存在",
    Fields: []Field{{Name: "名称", Kind: "str", DefaultJSON: ``}},
}}
```

- 中文只出现在字符串字面量与 JSON 键里，路由/校验全部按名字查表；
- 测试函数名是 `Test_` + `{{func}}`（单实体 `test_case_N`，多实体 `test_实体_N`）；
  Go 的标识符允许 Unicode 字母，所以 `func Test_test_商品_1` 合法且会被 `go test` 收走。

## 默认值怎么做到「模板无条件分支」

`{{default_value_json}}` 是裸 JSON 值；没有默认值时它是空串。模板把它塞进**原始字符串**：

```go
{Name: "title", Kind: "str", DefaultJSON: ``},     // 必填
{Name: "done",  Kind: "bool", DefaultJSON: `false`},
```

运行期 `ApplyDefaults` 读 `DefaultJSON`：空串 = 没有默认值，跳过；非空就 `json.Unmarshal` 一次。
于是「有没有默认值」不产生两个代码分支，也不需要 Go 没有的宏。

## 门禁

```json
"gates": [
  {"name": "test", "command": ["go", "test", "-count=1", "./..."]},
  {"name": "vet",  "command": ["go", "vet", "./..."]}
]
```

离线可跑；热缓存下两条合计约 1.5 秒（首次跑要建 Go 标准库构建缓存，会明显更慢）。

## 已知限制

- **测试请求体不能含反引号**：`{{body_json}}` 以 Go 原始字符串嵌入；NLZ 说明书本身不提供转义，
  但 `带 title="a`b"` 这种值会让产物编译失败（`build` 报 E_GATE，不会静默通过）。
- **`包` 名须 ASCII**：`go.mod` 的 `module {{包}}` 走 Go 模块路径规则。
- **不做运行时类型校验**：说明书只能表达 `int/str/bool/float`，这里不额外返回 422 类型错误
  （类型不符的请求体按 `any` 存进去；py 栈由 pydantic 兜住，Go 栈没有等价物）。
- **数字精度**：请求体数字用 `json.Number` 保留原文；默认值经 `encoding/json` 解码成 float64，
  超过 2^53 的默认整数会丢精度（说明书里写不出来这种默认值，仅作说明）。
- **用例共享进程内存储**：`api_test.go` 的用例按说明书顺序串行执行、不 `Reset()`，
  这样「先 201 建出来、再 DELETE 它 204」能过；用例之间因此不能假设空库。
