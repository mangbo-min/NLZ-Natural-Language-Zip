# cpp/socket — C++17 + WinSock2（零第三方依赖）

同一份 NLZ 说明书编译成一个 Windows 上的 CRUD HTTP 服务：只用 C++17 标准库 +
WinSock2，不引入任何第三方库，JSON / 路由 / 内存存储全部手写。

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `json.hpp.tpl` | `src/json.hpp` | header-only 最小 JSON（对象 / 数组 / 字符串 / 数字 / 布尔 / null） |
| `models.hpp.tpl` | `src/models.hpp` | 实体元数据表：路由 / 表名 / 字段 / 默认值 / 规则（中文名只作字符串常量） |
| `store.hpp.tpl` | `src/store.hpp` | 进程内存储：每个实体一张表、自增 id |
| `routes.hpp.tpl` | `src/routes.hpp` | `handle(方法, 路径, 请求体, 响应体) -> 状态码` 的声明 |
| `routes.cpp.tpl` | `src/routes.cpp` | 5 条 CRUD 路由 + 必填 / 规则校验 |
| `main.cpp.tpl` | `src/main.cpp` | WinSock2 TCP 服务：解析请求、调 `handle`、写回响应 |
| `tests.cpp.tpl` | `tests/tests.cpp` | 逐条「测试」语句生成的状态码断言，失败 return 1 |

## 门禁（离线）

```text
g++ -std=c++17 -O1 -Wall -Wextra -Werror -o app src/*.cpp -lws2_32
g++ -std=c++17 -O1 -Wall -Wextra -Werror -Isrc -o tests.exe tests/tests.cpp src/routes.cpp -lws2_32
cmd /c tests.exe
cmd /c del /q app.exe tests.exe
```

`g++` 默认在 PATH 上（本机在 `D:/tools/mingw64/bin`）；门禁不联网。
最后一步清掉两个可执行文件：产物目录只留模板展开的文件，两遍构建才能逐字节一致。

## 语义

- POST 成功 `201`，GET 列表 `200`，GET 单项 `200`，PATCH/PUT `200`，DELETE `204`；
- 必填 = 没有默认值的可写字段（id 是自增主键，不算）。POST / PATCH 缺必填 → `422`；
- 规则只有一种：「字段为空 -> 4xx + 消息」，空 = null 或去空白后为空的字符串；
  规则校验只在请求真的带了该字段时触发；
- POST 会用说明书里的默认值补齐没带的字段；PATCH 不补，保持局部更新；
- 找不到实体路由或记录 → `404`，文案取自模板生成的「实体名不存在」；
- 请求体不是合法 JSON 对象 → `400`；方法不匹配 → `405`。

## 中文实体 / 字段名

C++ 标识符一律用固定的英文名（`handle`、`ENTITIES`、`FieldMeta` 等），
说明书里的中文实体名、字段名只以字符串常量形式进产物：
实体按数组索引区分，字段名按键查表。因此不依赖编译器对非 ASCII 标识符的支持。

字段默认值用 C++ 构造函数重载区分：`{"title", }` 只有一个实参（必填），
`{"done", false}` 有两个实参（有默认值）—— 与 node 栈用尾逗号区分
`arguments.length` 是同一个技巧。

## 已知限制

- 只在 Windows 上构建（WinSock2、`-lws2_32`），不支持 Linux/macOS；
- 只做必填与「字段为空」规则校验，不做 pydantic 式的字段类型强校验
  （说明书本身也只声明了规则这一种校验）；
- 服务是单连接串行模型（accept 后同步处理、`Connection: close`），不做 keep-alive 与并发；
- 测试用例生成的请求体放在 C++ 原始字符串 `R"nlzjson(...)nlzjson"` 里，
  若测试请求体的字符串值本身包含 `)nlzjson"` 这串字符，产物会编译失败；
- 存储只在进程内存里，重启即清空。
