# 模板作者手册（给子代理 / 新贡献者）

> 目标：给 NLZ 增加一个「栈」= 一套模板，让同一份说明书能编译成另一种技术栈的应用，
> 且**本机真跑门禁**。这份手册写清契约、边界和验收线；照着做，产物必须可构建、可测试、可溯源。

## 0. 什么叫一个「栈」

一个栈 = `templates/<栈目录>/` 下的 1 个 `meta.json` + N 个 `.tpl` 文件。
栈名（`包` 里 `栈` 语句写的字符串）必须先在 `src/nlz/expand.py` 的 `STACKS` 里登记：

```python
STACKS = {
    "py/fastapi/sqlite": "py-fastapi",
    "ts/canvas": "ts-canvas",
    # 新栈：栈名 → 模板目录名
}
```

**模块化要求**：一个产物文件一个 `.tpl`（模型层 / 存储层 / 路由层 / 入口 / 测试 / 配置各一个），
不要在模板里写整应用的单文件大模板；`meta.json` 的 `outputs` 逐项声明映射。

## 1. meta.json 契约

```jsonc
{
  "stack": "py/flask",                          // 仅供人看，真正生效的是 STACKS 映射
  "macro": {"name": "crud-fa", "version": 1},    // 可选：`用 crud-fa@1` 的声明
  "outputs": [                                   // 模板文件 → 产物路径（必须是相对 posix 路径）
    {"from": "models.py.tpl", "to": "app/models.py"},
    {"from": "routes.py.tpl", "to": "app/routes.py"}
  ],
  "gates": [                                     // 门禁命令，按顺序执行，任一非 0 即 E_GATE
    {"name": "compile", "command": ["python", "-m", "compileall", "-q", "app"]},
    {"name": "test", "command": ["python", "-m", "pytest", "-q"]}
  ],
  "slots": { ... },                              // 见第 3 节
  "build_outputs": ["dist/*.js"],                // 可选：门禁生成的编译产物（不参与逐行溯源）
  "ignores": ["实体"]                            // 可选：本栈不消费的语句；说明书写了就 E_SLOT
}
```

硬约束（引擎会校验，违反即 `E_SLOT`）：

- `outputs[].to`：相对路径、无 `..`、无盘符、不能是 `.`；模板不能写到产物目录外。
- 每个 `from` 文件必须存在于模板目录；文件名只允许 `[A-Za-z0-9._-]`（不能带子目录）。
- `gates[].command` 是非空数组：`[程序, 参数...]`。`python` 会被替换成当前解释器，
  `pytest` 会被替换成 `python -m pytest`；Windows 上 `.cmd` 自动解析。
- 门禁**不能联网**（不许 `npm install` / `pip install`），依赖必须本机预装；
  门禁总耗时控制在 5 秒内（大项目可到 10 秒）。
- 同一个模板目录里的文件集合进 `templates.lock`；改模板必须 `python -m nlz lock`。

## 2. 模板语法

| 写法 | 含义 |
| --- | --- |
| `{{包}}` `{{栈}}` `{{模板锁}}` | 标量：包名 / 栈名 / 模板锁指纹（12 位 sha256） |
| `{{#entities}}…{{/entities}}` | 按实体重复；块内可再嵌 `fields` / `rules` / `tests` |
| `{{#fields}}…{{/fields}}` | 字段循环 |
| `{{#rules}}…{{/rules}}` | 规则循环 |
| `{{#tests}}…{{/tests}}` | 测试循环 |
| `{{片段:槽名}}` | 片段槽：**必须单独占一行、前面有缩进**，缩进决定插入位置；槽没给值时用 `fallback` |

块内允许的占位符（写别的直接报错，不会静默留空）：

```text
entities: ident name route route_json table missing_message missing_message_json fields_list
fields:   name type kind default default_json sample sample_json
rules:    field status message message_json expr
tests:    func call method path status body body_json kwargs
```

**语言中立键**（非 Python 栈必须用这些，不要用 Python 字面量键）：

| 键 | 例子 | 用途 |
| --- | --- | --- |
| `{{kind}}` | `int` / `str` / `bool` / `float` | 原始类型名，自己映射到目标语言 |
| `{{default_json}}` | ` = false` / ` = 0` / 空 | 已带 ` = ` 前缀的 JSON 字面量（Python 风格赋值行用） |
| `{{default_value_json}}` | `false` / `0` / 空 | **不带前缀**的 JSON 值（对象字面量 / 运行时默认值表用） |
| `{{sample_json}}` | `"abc"` / `1` / `true` | 字段样例值（JSON） |
| `{{body_json}}` | `{"title":""}` | 测试请求体（JSON） |
| `{{message_json}}` | `"标题不能为空"` | 规则消息（JSON 字符串，带引号） |
| `{{route_json}}` | `"/todos"` | 实体路由（JSON 字符串） |
| `{{missing_message_json}}` | `"任务不存在"` | 404 文案（JSON 字符串） |

Python 栈继续用 `{{type}}` `{{default}}` `{{sample}}` `{{body}}` `{{kwargs}}`（Python 字面量）；
**其它语言栈一律用 `*_json` 键**，否则会生成语法错。

`{{模板锁}}` 必须出现在每个产物的首行注释/头注释里（水印：产物出自哪版模板）。

## 3. 槽位（可选）

```jsonc
"slots": {
  "路由": {                                  // choice：模型回一个字母
    "question": "接口路由前缀用哪个？",
    "default": "/tasks",
    "options": [
      {"letter": "A", "value": "/tasks", "label": "任务（/tasks）", "when": "实体是任务/待办"},
      {"letter": "B", "value": "/todos", "label": "待办（/todos）", "when": "偏口语的待办清单"}
    ]
  },
  "校验片段": {                              // fragment：模型写函数体
    "type": "fragment",
    "question": "要额外校验吗？（最多 4 行）",
    "max_lines": 4,
    "allowed": ["payload", "str", "len", "HTTPException"],
    "fallback": "return None"
  }
}
```

- 槽名不能含空格、`=`、引号；多实体时**不能**用片段槽（引擎会拒）。
- `fallback` 也会过 `validate_fragment`（限行/禁结构/白名单），别写违规代码。

## 4. 说明书边界（模板必须接受的输入）

模板不能假设说明书能表达更多东西。当前语言只有：

- 字段类型：`int` / `str` / `bool` / `float`（`id:int` 由模板固定成自增主键，不进可写字段）；
- 规则只有一种：`[实体.]字段为空 -> 4xx "消息"`（只对 `str` 字段）；
- 测试只断言状态码：`测试 [实体] METHOD /路径 带 k=v 期望 200/201/400/404/...`；
- 每条规则必须有一条同状态码、带该字段的测试（引擎对账）；
- 多实体：每个实体必须有 `路由 实体 = /路径`，路由全局唯一、不能以 `/` 结尾；
- 路由和测试路径里不能有引号/反斜杠/控制字符；
- 期望 2xx 的 POST/PATCH/PUT 必须带齐必填字段。

所以模板要实现的就是：**实体 → 表 + 入参模型 + 5 条 CRUD 路由 + 规则校验 + 测试通过**。
不要试图支持说明书里没有的概念。

## 5. 验收线（必须全绿才算完成）

> 规范细节（meta.json 契约、生成机制、版本/锁/分发、查重）见 [TEMPLATE-SPEC.md](TEMPLATE-SPEC.md)。
> 可用 `nlz templates new` 生成空骨架，`nlz templates verify/dups` 自检。

```bash
# 1) 新栈登记后重锁（模板变了就要锁）
python -m nlz lock

# 2) 示例说明书必须构建成功（含门禁）
python -m nlz build examples/<栈名>.nlz -o .tmp/build-<栈名>

# 3) 逐行溯源 100%
python -m nlz audit --out .tmp/build-<栈名> --sample 8

# 4) 确定性：同说明书构建两遍逐字节一致
python -m nlz build examples/<栈名>.nlz -o .tmp/<栈名>-a
python -m nlz build examples/<栈名>.nlz -o .tmp/<栈名>-b
# 用 python 比对文件 sha256（Windows 的 diff.exe 不可靠）

# 5) 真跑产物自带测试（不是只看门禁返回 0）
```

`scripts/accept_<栈名>.sh` 要把上面串起来，任何一步失败打印 FAIL 并退出 1。

**额外要求（多实体）**：示例里至少一份两实体的说明书能构建通过（同栈复用，不用另写模板）。

## 6. 允许用 MIT 代码做参考/底稿

- 只允许 MIT / BSD / Apache-2.0（记录来源与许可证）。
- 不允许 GPL / AGPL / SSPL / 未声明许可证的代码。
- 用了第三方代码：在 `templates/<栈目录>/NOTICE.md` 写清 项目名、源码 URL、许可证、改了哪些部分。
- 不要求引入第三方依赖；**优先零依赖**（标准库实现 HTTP + 存储），这样门禁离线可跑。

## 7. 本机工具链（新栈门禁必须能在这里真跑）

工具链装在 `D:/tools`（不污染仓库）；写模板/跑门禁前先 export：

```bash
export PATH="/d/tools/go1.27.4/bin:/d/tools/jdk-21.0.13.1+2/bin:/d/tools/mingw64/bin:/d/tools/dotnet:$PATH"
```

| 工具 | 版本 | 路径 |
| --- | --- | --- |
| Go | 1.27.4 | `D:/tools/go1.27.4/bin/go` |
| JDK | 21.0.13.1（Temurin） | `D:/tools/jdk-21.0.13.1+2/bin/{javac,java}` |
| MinGW-w64 | gcc/g++ 16.2.0 + make 4.4.1 | `D:/tools/mingw64/bin` |
| .NET SDK | 8.0.428 | `D:/tools/dotnet/dotnet.exe` |
| Node / tsc / Rust / Python | 已装 | 系统 PATH |

门禁**离线**：不得 `go get` / `cargo add` / `npm install` / `dotnet add package`；
框架自带的库（如 .NET 的 `System.Text.Json`、JDK 的 `com.sun.net.httpserver`）可以用。

## 8. 文件归属（并行开发不许越界）

- 你的写入范围：`templates/<你的栈目录>/`、`examples/<你的样例>.nlz`、`scripts/accept_<你的栈>.sh`。
- **不要**改 `src/`、`tests/`、`docs/`、其它 `templates/`、`README.md`、`templates.lock`（由主代理统一重锁与合入）。
- 需要引擎新占位符：先找主代理（不要自己改 `expand.py`）。
