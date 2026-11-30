# java/httpserver 模板（JDK 21 内置 `com.sun.net.httpserver`，零第三方依赖）

同一份 NLZ 说明书 → 一个可编译、可跑、可测试的 Java HTTP 服务。HTTP 用 JDK 自带的
`com.sun.net.httpserver`，JSON 与内存存储全部手写，**没有 Maven/Gradle、没有 JUnit、
没有任何第三方 jar**：门禁只需要 `javac` + `java` 两个命令，离线可跑。

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `Json.java.tpl` | `src/nlz/Json.java` | 手写 JSON 解析/序列化（对象/数组/字符串/数字/布尔/null） |
| `Models.java.tpl` | `src/nlz/Models.java` | 实体元数据：路由 / 表名 / 字段 / 默认值 / 规则 / 404 文案 |
| `Store.java.tpl` | `src/nlz/Store.java` | `static synchronized` 内存存储：insert/list/get/update/delete/reset |
| `Routes.java.tpl` | `src/nlz/Routes.java` | `static Result handle(String method, String path, String body)`，CRUD 分发 + 校验 |
| `Main.java.tpl` | `src/nlz/Main.java` | `HttpServer` 真实服务，请求交给 `Routes.handle` 再写回 |
| `ApiTest.java.tpl` | `src/nlz/ApiTest.java` | 每条 `测试` 语句一个断言，失败 exit 1（不用 JUnit） |

产物包名固定为 `nlz`（门禁固定 `java -cp out nlz.ApiTest`），说明书里的 `包`
只出现在头注释和 `manifest.json` 里。

## 语义（与 py-fastapi 模板对齐）

- `POST {route}` → 201，响应体是创建后的记录（含默认值）；坏 JSON 400；
  **缺必填字段（无默认值的非 id 字段，含显式 null）→ 422**。
- `GET {route}` → 200（JSON 数组）；`GET {route}/{id}` → 200 / 404。
- `PATCH`（及 `PUT`）`{route}/{id}` → 200 / 400 / 404 / 422（只覆盖请求体里出现的字段）。
- `DELETE {route}/{id}` → 204 / 404（204 无响应体）。
- 规则 `字段为空 -> 4xx "消息"`：字段缺失不算空（PATCH 局部更新语义），`null` 或
  trim 后为空触发；响应体 `{"detail": "消息"}`，文案来自 `{{message_json}}`。
- 404 文案来自 `{{missing_message_json}}`（多实体各实体一份；`错误语言=en` 时为 `not found`）。
- 未知方法 405，未知路径 404；查询串（`?x=1`）被忽略。

## 中文实体名 / 字段名

模板**不生成任何用实体名或字段名拼出来的 Java 标识符**：

- 实体元数据是一张 `Models.Entity[]` 静态表，路由、表名、字段名、规则消息、404 文案
  全是字符串常量（`new Entity("任务", "/tasks", "tasks", "任务不存在", ...)`）；
- 字段以 Java 字符串为键存进 `LinkedHashMap<String, Object>`，中文键名原样使用；
- 测试用例没有「一个用例一个方法」：`ApiTest.main` 里按说明书顺序逐条
  `check(期望状态, 方法, 路径, body)`，用例标签是运行时自增的 `case N` 与中文注释。
  这样多实体时也不会出现 `test_商品_1` 这类中文 Java 标识符（对比 rust/std：Rust 的
  Unicode 标识符合法，这里刻意不用）。

## 默认值

`实体 任务: id:int, title:str, done:bool=false` 的默认值生成成：

```java
new Default("title", new Object[] {}),
new Default("done", new Object[] {false}),
```

**空数组 = 没有默认值**，运行时跳过——这就是 rust/std 里「宏两分支」在 Java 里的等价物：
`new Object[] {false}` / `new Object[] {}` 两种情况都是合法 Java，不需要模板条件分支。
默认值只在 POST 插入时补，PATCH 不回填。

## 门禁（离线，实测约 1.2 秒）

```jsonc
"gates": [
  {"name": "compile", "command": ["javac", "-encoding", "UTF-8", "-d", "out", "src/nlz/Json.java", "..."]},
  {"name": "test",    "command": ["java", "-Dstdout.encoding=UTF-8", "-cp", "out", "nlz.ApiTest"]},
  {"name": "clean",   "command": ["python", "-c", "import shutil;shutil.rmtree('out',ignore_errors=True)"]}
]
```

- `javac` / `java` 必须能被 `shutil.which` 找到：构建前 `export PATH="/d/tools/jdk-21.0.13.1+2/bin:$PATH"`
  （`scripts/accept_java.sh` 会自己补 PATH，也认 `JDK_BIN`）。
- `test` 真跑产物自带用例，退出码非 0 即失败；
- `clean` 把 `out/` 从产物里删掉，交付物只有 6 个 `.java` + `map.json` / `manifest.json`，
  「两次构建逐字节一致」按整棵树比对即可（无需 `build_outputs`）。

## 已知限制

- 用例共享同一份进程内存储（NLZ 没有 setup 语法），所以 `DELETE /tasks/1 期望 204`
  依赖说明书里先出现的 `POST /tasks` 创建了 id=1；顺序敏感，别把 204 用例挪到最前面。
- id 是全局自增（各实体共享计数器），不是每表独立；测试只断言状态码，对 id 数值没有假设。
- `int` 默认值要落在 32 位有符号范围内（生成成 Java `int` 字面量）；更大的数会编译失败。
- `float` 默认值按 Java `double` 字面量生成；`1.0e400` 这类会变成 Infinity。
- 测试 body 用 Java 文本块（`"""`）内联生成：body 里带换行/`"""` 的极端取值会破坏文本块
  （规则消息、字段默认值走 JSON 字符串字面量，不受影响）。
- 字段默认值是自由文本，直接以 JSON 字符串字面量形式进 Java（JSON 转义与 Java 转义兼容）；
  含 U+0000–U+001F 控制字符的默认值会在源码里变成原始控制字符，本栈不支持。
- `错误语言=en` 只影响 404 文案，不影响说明书里自己写的规则消息。
- 没有第三方代码，故无 `NOTICE.md`。
