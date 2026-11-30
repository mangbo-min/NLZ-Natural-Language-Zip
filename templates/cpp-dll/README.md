# cpp/dll —— C++17 动态库（导出 C ABI，由宿主加载）

同一份 NLZ 说明书 → 一个 **C++ 写的动态库**（`nlz_cppcrud.dll`）：内部用 `std::string` / `std::map`，
对外只导出一个 C ABI 函数 `nlz_handle`（`extern "C" __declspec(dllexport)`），由宿主加载后调用。
没有 `main`、不监听端口；零第三方依赖，DLL 静态链好 libstdc++ / libgcc / winpthread，
运行时只依赖 `KERNEL32` 与系统 UCRT。

## 工具链

- 编译器：MinGW-w64 GCC 16（`g++` / `gcc` 在 `D:/tools/mingw64/bin`，先 `export PATH="/d/tools/mingw64/bin:$PATH"`）
- 标准：`-std=c++17 -O1 -Wall -Wextra -Werror`；DLL 用 `g++ -shared -static`
- 平台：Windows（宿主用 `LoadLibraryA` / `GetProcAddress`）。库本体只用标准库 + `cstring`，
  `dll.cpp` 里另留了 GCC `visibility("default")` 分支，换平台可以编 `.so`

## 产物映射

| 模板 | 产物 | 职责 |
| --- | --- | --- |
| `json.hpp.tpl` | `src/json.hpp` | header-only JSON（`nlz::Json`）：解析 / 渲染 / `find` / 默认值 |
| `models.hpp.tpl` | `src/models.hpp` | 实体元数据表：路由 / 表名 / 404 文案 / 字段（含默认值）/ 规则 |
| `store.hpp.tpl` | `src/store.hpp` | `std::map` 分表 + 每表自增 id 的进程内存储 |
| `routes.hpp.tpl` / `routes.cpp.tpl` | `src/routes.hpp` / `src/routes.cpp` | `nlz::handle(method, path, body, response)`：CRUD + 规则 + 状态码 |
| `dll.cpp.tpl` | `src/dll.cpp` | 唯一的导出符号 `nlz_handle`：C 字符串 ↔ `std::string`、截断进定长缓冲 |
| `host.c.tpl` | `tests/host.c` | 验收宿主：**用 gcc 按 C 编译**，`LoadLibraryA` + `GetProcAddress` + `CASES[]` 断言 |

`meta.json` 的 `outputs` 逐项对应上表；每个产物首行注释都带 `{{模板锁}}` 水印。

## 导出契约

```cpp
extern "C" __declspec(dllexport)
int nlz_handle(const char *method, const char *path, const char *body, char *resp, int cap);
```

| 项 | 约定 |
| --- | --- |
| 返回 | HTTP 语义状态码：201 / 200 / 204 / 400 / 404 / 422 / 405 / 500 |
| `resp` | 写入 JSON 响应体（UTF-8），**永远以 `'\0'` 结尾**；204 时写空串 |
| `cap` | `resp` 的字节容量（含 `'\0'`）；超长按 `cap` 截断，不会越界 |
| `resp == NULL` 或 `cap <= 0` | 只返回状态码，不写响应体 |
| 内存所有权 | 不返回堆指针：`std::string` 在函数返回前析构，调用方不需要释放 |
| 异常 | 库内异常不穿过 C ABI：`catch (...)` 折成 500（宿主拿到状态码，不是崩溃） |
| 符号名 | `extern "C"` 关掉 name mangling，导出表里就是 `nlz_handle`；没有 `_Z...` 装饰 |

## 宿主怎么加载（门禁里真验）

`tests/host.c` 是**C 源文件，用 gcc 编译**——这一点本身就是契约的一部分：
它加载 C++ 写的 DLL 并调用成功，说明跨边界只有 `const char *` / `char *` / `int`，
没有 STL 布局、没有 C++ 运行时 ABI 依赖。宿主做的事情：

1. `LoadLibraryA(path)` —— 默认取 `host.exe` 同目录的 `nlz_cppcrud.dll`，`argv[1]` 可覆盖；
2. `GetProcAddress(module, "nlz_handle")` —— 取不到就 `exit 1`；
3. 按说明书顺序跑 `CASES[]`，逐条比较状态码，任一不符 `exit 1`；
4. `FreeLibrary` 后打印通过条数。

证据（门禁 + `scripts/accept_cppdll.sh` 都会查）：

- `objdump -p nlz_cppcrud.dll` 的导出表只有一条 `nlz_handle`；
- `objdump -p host.exe` 的导入表里只有 `KERNEL32.dll` 与 UCRT，**没有 DLL 导入项**（不是静态链接）；
- DLL 的依赖只有 `KERNEL32` 与系统 UCRT——没有 `libstdc++-6.dll` / `libgcc_s_seh-1.dll` / `libwinpthread-1.dll`；
- 把 DLL 改名后宿主 `exit 1`，证明符号是运行时解析的。

## 语义（与 cpp/socket、py 栈对齐）

| 场景 | 行为 |
| --- | --- |
| `POST` 成功 | 201 + 落库后的行（含 id）；先补 `{{default_value_json}}` 默认值 |
| `GET` 列表 / 单项 | 200；单项不存在 404 |
| `PATCH` / `PUT` | 200；局部更新（没带的字段保持原值）；不存在 404 |
| `DELETE` | 204 + 空响应体；不存在 404 |
| 缺必填字段（无默认值、非 id） | 422 `{"detail":"字段 X 为必填"}`（POST / PATCH / PUT 都校验） |
| 规则 `字段为空 -> 4xx "消息"` | 命中即返回说明书里的状态码 + 消息；字段缺席不算空 |
| 未知路由 | 404 `{"detail":"not found"}` |
| 请求体不是 JSON 对象 | 400 |
| 方法不支持 | 405 |

路由匹配最长前缀优先，`/a` 不会吃掉 `/a/b`；查询串被忽略；末尾 `/` 被归一。
404 文案来自 `{{missing_message_json}}`（默认「<实体>不存在」）。

## 中文实体名 / 字段名方案

**不生成任何中文 C++ 标识符。** 实体名、字段名、规则消息、路由全部是 `const char*` / `std::string` 常量：

- `nlz::ENTITIES` 是 `std::vector<EntityMeta>`，一个元素一个实体；字段与规则各是 `std::vector`；
- 字段默认值用 `FieldMeta` 的构造函数重载表达：`{"title", }`（尾逗号只传一个实参）= 必填，
  `{"done", false}` = 有默认值；
- 测试用例是 `CASES[]` 静态表（宿主里循环断言），`{{func}}` 的中文测试名只当标签字符串；
- 中文只出现在字符串字面量与注释里；文件里所有 C++ 符号都是 ASCII。

## 门禁（meta.json，离线，实测单次 build 约 3 秒）

1. `compile-dll`：`g++ -std=c++17 -O1 -Wall -Wextra -Werror -Isrc -shared -static -o nlz_cppcrud.dll src/routes.cpp src/dll.cpp`
2. `compile-host`：`gcc -std=c11 ... -o host.exe tests/host.c`（C 编译宿主，不链 C++ 运行时）
3. `test`：`cmd /c host.exe` —— 真加载、真调用、逐条断言状态码
4. `clean`：删掉 `nlz_cppcrud.dll` / `host.exe`，产物目录只留源码

`-static` 是刻意的：不静态链就会依赖 `libstdc++-6.dll` / `libgcc_s_seh-1.dll` / `libwinpthread-1.dll`，
宿主换台机器就跑不起来；静态链之后 DLL 只依赖系统 UCRT（代价是 DLL 约 700 KB）。

## 已验证

- `examples/cppdll.nlz`（1 实体 / 1 规则 / 9 用例，覆盖 201/200/400/404/422/204）：
  build 通过（门禁真跑宿主）、audit 100%、宿主 9/9 通过；
- `examples/cppdll-multi.nlz`（2 实体 / 2 规则 / 12 用例）：build + audit 100% + 宿主全过；
- 两遍构建逐字节一致（clean 后整棵树只比源码）；
- `scripts/accept_cppdll.sh` 覆盖 lock → 两份 build → 产物检查 → audit → sha256 → 真跑宿主（C 宿主加载 C++ DLL）→
  缺 DLL 负例 → 导出表 / 依赖链检查 → **响应体断言**（`POST /tasks` 的 JSON 里必须有默认值 `"done":false`）；
  实测全流程约 21 秒。

## 已知限制

- **Windows 专用宿主**：`tests/host.c` 用 `windows.h` / `LoadLibraryA`；C++ DLL 本身可移植，
  `.so` 需要另写 `dlopen` 宿主。
- **编译器版本**：`models.hpp` 用 `std::variant`、`Json` 用 `std::map`，需要 C++17；
  GCC 16 实测通过，MSVC 未验证（导出宏已按 `__declspec` 写，理论上可用）。
- **进程级内存存储**：`store()` 是函数内静态单例，宿主进程内共享；不加锁，多线程宿主需自己串行化。
- **没有 `nlz_reset` 导出**：只导出 `nlz_handle`。用例共享同一份存储；
  要重置得重载 DLL（`FreeLibrary` + `LoadLibrary` 不一定让静态析构立即跑，别依赖它）。
- `-static` 会放大 DLL（约 700 KB），换来零额外 DLL 依赖；不想要体积可以换回 `-static-libgcc -static-libstdc++`，
  代价是宿主环境必须有那三个 MinGW 运行库。
- 字段类型只做元数据记录，不强制类型校验（说明书测试不允许错类型；与其它栈一致）。
- JSON 解析器是宽松版：允许数字前导零，不接受 NaN/Infinity；`\uXXXX` 支持基础多字节与代理对。
- 规则消息 / 缺失文案里的**控制字符**（如 `\u0001`）会因 JSON→C 转义不兼容而编译失败。

## 与 cpp/socket 的关系（有意复用，不是复制粘贴）

`json.hpp` / `models.hpp` / `store.hpp` / `routes.*` 与 `cpp/socket` 栈同源：同一份元数据形状、
同一套校验顺序、同一份 JSON 子集。区别是**传输层**：socket 栈有 `main.cpp` 的 WinSock2 服务器，
动态库栈没有服务器，只有 `dll.cpp` 的 C ABI 导出 + `tests/host.c` 的加载宿主。
`nlz templates dups` 实测 `cpp/dll <-> cpp/socket = 0.638`（阈值 0.3）：共用 JSON + 存储 + 校验
核心的必然结果，差异集中在入口与 ABI 边界。要压低得先给引擎加模板 `include`/公共片段
（`docs/TEMPLATE-SPEC.md` §8 路线图第 2 条），不靠改写语义凑指标。

## 许可证

模板与本栈生成的代码均为本项目原创，未引入第三方源码；仅链接操作系统提供的 CRT 与 `KERNEL32`
（`libstdc++` / `libgcc` / `libwinpthread` 以静态方式链入，来自 MinGW-w64 的 GPL-with-runtime-exception 运行时，
不修改、不重新分发其源码）。
