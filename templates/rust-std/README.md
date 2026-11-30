# rust/std 模板（Rust 1.100 + 标准库，零第三方 crate）

同一份 NLZ 说明书 → 一个可编译、可跑、可测试的 Rust HTTP 服务。HTTP、JSON、内存存储
全部用 `std` 手写，`Cargo.toml` 里没有任何 `dependencies`，门禁不需要网络。

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `Cargo.toml.tpl` | `Cargo.toml` | `[package]` + `[lib]` + `[[bin]]`，无依赖 |
| `lib.rs.tpl` | `src/lib.rs` | 库入口，装配下列模块，导出 `handle` |
| `json.rs.tpl` | `src/json.rs` | 手写 JSON 解析/序列化（对象/数组/字符串/数字/布尔/null） |
| `store.rs.tpl` | `src/store.rs` | `Mutex + BTreeMap` 进程内存储，实现 insert/list/get/update/delete |
| `routes.rs.tpl` | `src/routes.rs` | `Entity` 表、`handle` 分发、规则校验、默认值 |
| `main.rs.tpl` | `src/main.rs` | `TcpListener` 起真实 HTTP 服务，解析请求行/头/body |
| `tests.api.rs.tpl` | `tests/api.rs` | 每条 `测试` 语句一个 `#[test]`，断言 `handle(...).0 == {{status}}` |

## 语义（与 py-fastapi 模板对齐）

- `POST {route}` → 201；`GET {route}` → 200；`GET {route}/{id}` → 200 / 404；
  `PATCH`（及 `PUT`）`{route}/{id}` → 200 / 400 / 404；`DELETE {route}/{id}` → 204 / 404。
- 规则 `字段为空 -> 4xx "消息"`：`str` 字段缺失、`null` 或 trim 后为空触发；PATCH 不带该字段不触发
  （局部更新语义）。响应体 `{"detail": "消息"}`，文案来自 `{{message_json}}`。
- 404 文案来自 `{{missing_message_json}}`（多实体各实体一份；`错误语言=en` 时为 `not found`）。

## 标识符与中文名

模板不生成任何「按实体/字段拼出来的 Rust 标识符」：实体元数据是一张
`&[Entity]` 静态表（路由/表名都是字符串字面量），字段以 JSON 键名（可中文）存进
`BTreeMap<String, Json>`。因此：

- 中文实体名、中文字段名只出现在字符串字面量里，不参与 Rust 标识符；
- 唯一的例外是测试函数名：多实体时引擎给 `{{func}}` 生成 `test_<实体名>_<序号>`
  （如 `test_商品_1`），Rust 的 Unicode 标识符合法，已实测可编译可跑；
- `Cargo.toml` 的包名固定为 `nlz-app`（Cargo 包名必须是 ASCII），说明书里的
  `包` 会出现在 `description` 和 `src/lib.rs` 的 `PACKAGE` 常量里。

## 门禁

```jsonc
"gates": [
  {"name": "test",  "command": ["cargo", "test", "--quiet", "--offline", "--", "--test-threads=1"]},
  {"name": "clean", "command": ["cargo", "clean", "--quiet"]}
]
"build_outputs": ["Cargo.lock"]
```

`test` 真跑产物自带用例（单线程、每条用例先 `store::reset()`）；`clean` 是收尾：
把 `target/` 从产物里去掉，避免交付几十 MB 构建缓存，也让「两次构建逐字节一致」
可以按整棵树比对。`Cargo.lock` 无依赖、内容确定，声明为编译器产物。

## 已知限制

- 包名必须是合法 Rust crate 名：模板固定 `nlz-app`，所以中文 `包` 也能构建，但产物
  里不会出现同名 crate。
- 字段默认值在插入时补上；PATCH 不会回填默认值。
- id 用全局自增（各实体共享计数器），不是每张表独立自增；NLZ 测试只断言状态码，
  对 id 数值没有假设。
- 规则消息是自由文本，经 JSON 转义进 Rust 字符串字面量；含 U+0000–U+001F 控制字符的
  消息会生成非法 Rust 转义（`\u0001`），本栈不支持这类消息。
- `错误语言=en` 只影响 404 文案（`not found`），不影响说明书里自己写的规则消息。
