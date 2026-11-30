# c/dll —— C11 动态库（导出 C ABI，由宿主加载）

同一份 NLZ 说明书 → 一个**动态库**（`nlz_crud.dll`），而不是可执行程序：
没有 `main`、不监听端口，只导出一个 C ABI 函数 `nlz_handle`，由宿主动态加载后调用。
零第三方依赖：JSON、元数据表、内存存储、CRUD 路由全部手写，只链 Windows 自带的 CRT 与 `KERNEL32`。

## 工具链

- 编译器：MinGW-w64 GCC 16（`gcc` 在 `D:/tools/mingw64/bin`，先 `export PATH="/d/tools/mingw64/bin:$PATH"`）
- 标准：`-std=c11 -O1 -Wall -Wextra -Werror`；DLL 用 `-shared`
- 平台：Windows（宿主用 `LoadLibraryA` / `GetProcAddress`）。库本体不依赖 Win32，
  `dll.c` 里还有 `__attribute__((visibility("default")))` 分支，换平台可以编 `.so`

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `json.h.tpl` / `json.c.tpl` | `src/json.h` / `src/json.c` | 最小 JSON：对象 / 数组 / 字符串 / 数字 / 布尔 / null；UTF-8 原样拷贝 |
| `models.h.tpl` / `models.c.tpl` | `src/models.h` / `src/models.c` | 实体元数据表：路由 / 表名 / 404 文案 / 字段（含默认值）/ 规则 |
| `store.h.tpl` / `store.c.tpl` | `src/store.h` / `src/store.c` | 按表分桶的进程内存储，每表独立自增 id |
| `routes.h.tpl` / `routes.c.tpl` | `src/routes.h` / `src/routes.c` | `nlz_route(method, path, body, resp, cap)`：CRUD + 规则 + 状态码 |
| `dll.c.tpl` | `src/dll.c` | 唯一的导出符号 `nlz_handle`（`__declspec(dllexport)`），把 C 字符串转给 routes |
| `host.c.tpl` | `tests/host.c` | 验收宿主：`LoadLibraryA` + `GetProcAddress("nlz_handle")` + `CASES[]` 断言 |

`meta.json` 的 `outputs` 逐项对应上表；每个产物首行注释都带 `{{模板锁}}` 水印。

## 导出契约

```c
int nlz_handle(const char *method, const char *path, const char *body, char *resp, int cap);
```

| 项 | 约定 |
| --- | --- |
| 返回 | HTTP 语义状态码：201 / 200 / 204 / 400 / 404 / 422 / 405 / 500 |
| `resp` | 写入 JSON 响应体（UTF-8），**永远以 `'\0'` 结尾**；204 时写空串 |
| `cap` | `resp` 的字节容量（含 `'\0'`）；超长按 `cap` 截断，不会越界 |
| `resp == NULL` 或 `cap <= 0` | 只返回状态码，不写响应体（调用方只关心成败时用） |
| 内存所有权 | 不返回堆指针，调用方不需要释放任何东西；一次调用内的分配返回前释放 |
| 线程 | 无锁。同一进程内多线程调用需调用方自己串行化（见「已知限制」） |
| 符号名 | 导出表里就是 `nlz_handle`（C 无 name mangling），`GetProcAddress` 直接可取 |

## 宿主怎么加载（门禁里真验）

`tests/host.c` 是**独立进程**，里面没有一行路由 / 存储代码，也没有 DLL 的导入库：

1. `LoadLibraryA(path)` —— 默认取 `host.exe` 同目录的 `nlz_crud.dll`，`argv[1]` 可覆盖；
2. `GetProcAddress(module, "nlz_handle")` —— 取不到就 `exit 1`（不会静默跳过）；
3. 按说明书顺序跑 `CASES[]`，逐条比较状态码，任一不符 `exit 1`；
4. `FreeLibrary` 后打印通过条数。

因此门禁通过 = 「DLL 编出来了」+「导出表里真有 `nlz_handle`」+「跨模块调用语义正确」，三者缺一不可。
`objdump -p nlz_crud.dll` 的导出表只有一条 `nlz_handle`；`objdump -p host.exe` 的导入表里
只有 `KERNEL32.dll` 与 UCRT，**没有任何 DLL 导入项**——这就是「动态加载，不是静态链接」的证据。
把 DLL 改名后宿主 `exit 1`，反过来证明它真的在运行时解析符号。

## 语义（与 c/socket、py 栈对齐）

| 场景 | 行为 |
| --- | --- |
| `POST` 成功 | 201 + 落库后的行（含 id）；先补 `{{default_value_json}}` 默认值 |
| `GET` 列表 / 单项 | 200；单项不存在 404 |
| `PATCH` / `PUT` | 200；局部更新（没带的字段保持原值）；不存在 404 |
| `DELETE` | 204；不存在 404 |
| 缺必填字段（无默认值、非 id） | 422 `{"detail":"字段 X 为必填"}`（POST / PATCH / PUT 都校验） |
| 规则 `字段为空 -> 4xx "消息"` | 命中即返回说明书里的状态码 + 消息；字段缺席不算空 |
| 未知路由 | 404 `{"detail":"not found"}` |
| 请求体不是 JSON 对象 | 400 |
| 方法不支持 | 405 |

路由匹配最长前缀优先，`/a` 不会吃掉 `/a/b`；查询串被忽略；末尾 `/` 被归一。
404 文案来自 `{{missing_message_json}}`（默认「<实体>不存在」）。

## 中文实体名 / 字段名方案

**不生成任何中文 C 标识符。** 实体名、字段名、规则消息、路由全部是字符串常量：

- `NLZ_ENTITIES[]` 一个元素一个实体：`route` / `table` / `missing_message_json` / 字段表 / 规则表；
- 字段表、规则表用 `name == NULL`（规则用 `field == NULL`）的哨兵结尾，代码按指针遍历；
- 测试用例是 `CASES[]` 静态表，`main` 里循环断言，所以 `{{func}}` 的中文测试名不会进 C 标识符；
- 中文只出现在字符串字面量与注释里；文件里所有 C 符号都是 ASCII。

两个编译期技巧（模板注释里也写了）：

1. **默认值 / 404 文案**：`NLZ_DEFAULT_TEXT(...)` 用 `#__VA_ARGS__` 把字面量字符串化。
   `NLZ_DEFAULT_TEXT("abc")` → 运行时文本 `"abc"`（正好是 JSON），`NLZ_DEFAULT_TEXT(false)` → `false`，
   `NLZ_DEFAULT_TEXT()` → 空串表示没有默认值。运行时 `json_parse` 一次拿到带类型的值，不必按类型写分支。
2. **测试请求体**：C 没有 raw string，`NLZ_TEXT({"title": ""})` 字符串化出 JSON 原文，
   模板不用手工加反斜杠（JSON 的 `\"` `\\` `\n` 转义与 C 一致）。

## 门禁（meta.json，离线，实测单次 build 2–3 秒）

1. `compile-dll`：`gcc -std=c11 -O1 -Wall -Wextra -Werror -Isrc -shared -o nlz_crud.dll src/{json,models,store,routes,dll}.c`
2. `compile-host`：`gcc ... -o host.exe tests/host.c`（宿主只链 CRT，不链 DLL 导入库）
3. `test`：`cmd /c host.exe` —— 真加载、真调用、逐条断言状态码
4. `clean`：删掉 `nlz_crud.dll` / `host.exe`，产物目录只留源码（确定性比对与 audit 才成立）

## 已验证

- `examples/cdll.nlz`（1 实体 / 1 规则 / 9 用例，覆盖 201/200/400/404/422/204）：
  build 通过（门禁真跑宿主）、audit 100%、宿主 9/9 通过；
- `examples/cdll-multi.nlz`（2 实体 / 2 规则 / 12 用例）：build + audit 100% + 宿主全过；
- 两遍构建逐字节一致（clean 后整棵树只比源码）；
- `scripts/accept_cdll.sh` 覆盖 lock → 两份 build → 产物检查 → audit → sha256 → 真跑宿主 →
  缺 DLL 负例 → 导出表检查 → **响应体断言**（`POST /tasks` 的 JSON 里必须有默认值 `"done":false`，
  状态码断言看不见这一点）；实测全流程约 11 秒。

## 已知限制

- **Windows 专用宿主**：`tests/host.c` 依赖 `windows.h` / `LoadLibraryA`。库本体与平台无关，
  但「动态库 + 宿主」这套验收目前只对 PE DLL 成立；`.so` 需要另写 `dlopen` 宿主。
- **进程级内存存储**：宿主进程内共享，DLL 卸载或进程退出即清空；不加锁，
  多线程宿主必须自己串行化调用（或每个线程各 LoadLibrary 一份副本，Windows 不会给你独立副本）。
- **没有 `nlz_reset` 导出**：只导出 `nlz_handle` 一个符号。验收用例按说明书顺序共享同一份存储
  （`DELETE 204` 依赖前面 `POST` 建出来的行）；要在宿主里反复重置，得重载 DLL。
- **32/64 位必须与宿主一致**：本机工具链是 x86_64；用 32 位宿主加载会 `LoadLibrary` 失败（错误码 193）。
- 字段类型只做元数据记录，不强制类型校验（说明书测试不允许错类型；与 `rust/std`、`c/socket` 一致）。
- JSON 解析器是宽松版：允许数字前导零，不接受 NaN/Infinity；`\uXXXX` 支持基础多字节与代理对。
- 规则消息 / 缺失文案里的**控制字符**（如 `\u0001`）会因 JSON→C 转义不兼容而编译失败；
  普通中文、引号、反斜杠、换行都支持。
- 产物没有版本资源、`.def` 文件、数字签名；发布前自行补。

## 与 c/socket 的关系（有意复用，不是复制粘贴）

`json.h` / `json.c` 与 `c/socket` 栈是**同一份 JSON 子集**（同语义、同「空值」口径），
只改了头注释说明动态库场景；`models.*` / `store.*` / `routes.*` 也是同语义实现，
但去掉了 socket 监听那一层，把入口改成 `nlz_route` + `dll.c` 的 C ABI 导出。
`nlz templates dups` 实测 `c/dll <-> c/socket = 0.716`（阈值 0.3）：这是同一语言共用
JSON 编解码 + 存储 + 校验核心的必然结果，差异集中在传输层（WinSock2 服务器 vs 导出函数）。
在引擎还没有 `include`/公共片段机制之前，两套 C 栈的底裤只能是同一份；要压下去就得先加
模板 include（见 `docs/TEMPLATE-SPEC.md` §8 路线图第 2 条），不是为了指标去改写语义。

## 许可证

模板与本栈生成的代码均为本项目原创，未引入第三方源码；仅链接操作系统提供的 CRT 与 `KERNEL32`。
