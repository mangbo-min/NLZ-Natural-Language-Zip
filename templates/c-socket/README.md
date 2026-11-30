# c/socket —— C11 + WinSock2 模板

同一份 NLZ 说明书 → 一个可编译、可测试、可真跑的 C11 CRUD 服务。
零第三方依赖：JSON、内存存储、HTTP 服务器全部手写；只链 Windows 自带的 `ws2_32`。

## 工具链

- 编译器：MinGW-w64 GCC 16（`gcc` 在 `D:/tools/mingw64/bin`）
- 标准：`-std=c11 -O1 -Wall -Wextra -Werror`
- 平台：Windows（WinSock2 `winsock2.h` / `ws2tcpip.h`；测试目标不碰 socket，可在别的平台编译）

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `json.h.tpl` / `json.c.tpl` | `src/json.h` / `src/json.c` | 最小 JSON：对象 / 数组 / 字符串 / 数字 / 布尔 / null；UTF-8 原样拷贝 |
| `models.h.tpl` / `models.c.tpl` | `src/models.h` / `src/models.c` | 实体元数据表：路由 / 表名 / 404 文案 / 字段（含默认值）/ 规则 |
| `store.h.tpl` / `store.c.tpl` | `src/store.h` / `src/store.c` | 按表分桶的内存存储，每表独立自增 id |
| `routes.h.tpl` / `routes.c.tpl` | `src/routes.h` / `src/routes.c` | `handle(method, path, body, resp, cap)`：CRUD + 规则 + 状态码 |
| `main.c.tpl` | `src/main.c` | WinSock2 TCP 服务：请求行 / 头 / Content-Length body → handle → 响应 |
| `test.c.tpl` | `tests/test.c` | 每条 NLZ 测试一条断言，任一不符 exit 1 |

## 语义（与其它栈对齐）

| 场景 | 行为 |
| --- | --- |
| `POST` 成功 | 201 + 落库后的行（含 id）；先补默认值 |
| `GET` 列表 / 单项 | 200；单项不存在 404 |
| `PATCH` / `PUT` | 200；局部更新（没带的字段保持原值）；不存在 404 |
| `DELETE` | 204；不存在 404 |
| 缺必填字段（无默认值、非 id） | 422 `{"detail":"字段 X 为必填"}`（POST / PATCH / PUT 都校验） |
| 规则 `字段为空 -> 4xx "消息"` | 命中即返回说明书里的状态码 + 消息；字段缺席不算空 |
| 未知路由 | 404 `{"detail":"not found"}` |
| 请求体不是 JSON 对象 | 400 |
| 方法不支持 | 405 |

路由匹配最长前缀优先，`/a` 不会吃掉 `/a/b`；查询串被忽略；末尾 `/` 被归一。

## 中文实体名 / 字段名方案

**不生成任何中文 C 标识符。** 实体名、字段名、规则消息、路由全部是字符串常量：

- `NLZ_ENTITIES[]` 一个元素一个实体：`route` / `table` / `missing_message` / 字段表 / 规则表；
- 字段表、规则表用 `name == NULL`（规则用 `field == NULL`）的哨兵结尾，代码按下标或指针遍历；
- 测试用例是 `CASES[]` 静态表，`main` 里循环断言，所以 `{{func}}` 的中文测试名不会进 C 标识符；
- 中文只出现在字符串字面量与注释里；文件里所有 C 符号都是 ASCII。

两个编译期技巧（都在模板注释里写明）：

1. **默认值 / 404 文案**：`NLZ_DEFAULT_TEXT(...)` 用 `#__VA_ARGS__` 把字面量字符串化。
   `NLZ_DEFAULT_TEXT("abc")` → 运行时文本 `"abc"`（正好是 JSON），`NLZ_DEFAULT_TEXT(false)` → `false`，
   `NLZ_DEFAULT_TEXT()` → 空串表示没有默认值；`{{missing_message_json}}` 经同一宏保留 JSON 引号，
   404 时直接拼进 `{"detail":…}`。运行时 `json_parse` 一次得到带类型的值，不必按类型写分支。
   规则消息用 `{{message}}`（模板层已按 C 字符串转义）+ 运行时 `json_string` 生成响应体，避免二次转义。
2. **测试请求体**：C 没有 raw string，同样用 `NLZ_TEXT({"title": ""})` 字符串化出 JSON 原文，
   模板不用手工为请求体加反斜杠（JSON 的 `\"` `\\` `\n` 转义与 C 一致）。

## 门禁（meta.json）

1. `compile`：`gcc ... -Isrc -o app.exe src/json.c src/models.c src/store.c src/routes.c src/main.c -lws2_32`
2. `compile-test`：`gcc ... -Isrc -o nlz_test.exe src/{json,models,store,routes}.c tests/test.c`
3. `test`：`cmd /c nlz_test.exe`（Windows 下 gate 用 CreateProcess，相对路径要经 cmd 解析）
4. `clean`：删掉 `app.exe` / `nlz_test.exe`，否则 audit 会把它们当「来源不明」文件

在 Git Bash 里跑门禁前先 `export PATH="/d/tools/mingw64/bin:$PATH"`。
整份 `examples/c.nlz` 构建（含两次 gcc + 跑用例）约 3 秒。

## 已验证

- `examples/c.nlz`（1 实体 / 1 规则 / 8 用例，覆盖 201/200/400/404/422/204）：build + audit 100% + 用例全过；
- `examples/c-multi.nlz`（2 实体 / 2 规则 / 10 用例）：build + audit 100% + 用例全过；
- 两遍构建逐字节一致；`scripts/accept_c.sh` 含真 HTTP 冒烟（curl 打 `./app.exe`）。

## 已知限制

- **Windows 专用**：`main.c` 依赖 WinSock2；`json.c` / `store.c` / `routes.c` / 测试与平台无关。
- 测试用例按说明书顺序共享同一份内存存储（`DELETE 204` 依赖前面 `POST` 建出来的行）；
  不提供每条用例自动 reset —— 这是纯状态码断言的说明书语言下拿到 204 的唯一办法。
- 字段类型只做元数据记录，不强制类型校验（说明书测试不允许错类型；与 `rust/std` 一致）。
- JSON 解析器是宽松版：允许数字前导零，不接受 NaN/Infinity；字符串里的 `\uXXXX` 支持基础多字节与代理对。
- 规则消息 / 缺失文案里的**控制字符**（如 `\u0001`）会因 JSON→C 转义不兼容而编译失败；
  普通中文、引号、反斜杠、换行都支持。
- 单进程、连接串行处理（一次一个请求），足够验收与演示，不做并发 / keep-alive。

## 许可证

模板与本栈生成的代码均为本项目原创，未引入第三方源码。
仅链接操作系统提供的 `ws2_32`（Windows SDK 组件）。
