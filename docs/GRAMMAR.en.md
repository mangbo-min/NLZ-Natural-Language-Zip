# NLZ Language Reference (English)
> For first-time spec authors. Source of truth: `src/nlz/parse.py` (statements, parse
> errors), `src/nlz/expand.py` / `src/nlz/slots.py` (slots, templates), `src/nlz/write.py`
> (build). Verified against `nlz 0.3.0`; every command and error was re-run from the
> repository root with `python -m nlz ...`. The CLI prints Chinese in v0.3.0: parse
> failures look like `<file>:<line>: <message>` (no code), build failures start with a
> stable `E_*` code. Paths are shortened to `<file>` / `<cwd>` / `<out>`; text is
> otherwise verbatim.

An NLZ spec is UTF-8 text made of eight statement kinds. Chinese keywords are part of
the language and stay Chinese in the file.

## 0. Two phases: `check`, then `build`
`check` (`python -m nlz check spec.nlz`) validates the lexer, all statements, field
references, routes, and the rule↔test ledger, writes nothing, and exits `1` at the first
error. `build` (`python -m nlz build spec.nlz -o out --decisions d.json`) validates
templates, slots, and placeholders, then runs the target stack's real gates and writes
only if every gate passes.

```text
$ python -m nlz check examples/todo.nlz
ok: examples/todo.nlz  包=todo  栈=py/fastapi/sqlite  实体=1  规则=1  测试=6  槽=2（委托 1）
  槽 路由 = ? 待 filler（第 5 行）
  槽 错误语言 = zh（第 6 行）
```

## 1. The eight statements
| Keyword | English | Role | Example |
| --- | --- | --- | --- |
| `包` | package | project/package name, exactly once | `包 todo` |
| `栈` | stack | target language/framework/db, exactly once | `栈 py/fastapi/sqlite` |
| `用` | macro | explicit macro name and version | `用 crud-fa@1` |
| `实体` | entity | one resource and its fields | `实体 任务: id:int, title:str, done:bool=false` |
| `路由` | route | URL prefix per entity | `路由 商品 = /products` |
| `槽` | slot | template question, answered or delegated | `槽 路由 = ?` |
| `规则` | rule | `str`-empty validation | `规则 title为空 -> 400 "标题不能为空"` |
| `测试` | test | acceptance case asserting a status code | `测试 POST /tasks 带 title="买菜" 期望 201` |

## 2. Lexical rules
- **One statement per line** (`splitlines`); no continuations. A second statement on the
  same line becomes an argument: `<file>:1: 包 后面只能跟一个名字`.
- **Blank and comment-only lines are skipped** but still count for line numbers.
  Comments start at `#` outside quotes; `#` inside quotes is data:
  `规则 title为空 -> 400 "缺 # 号"` passes `check`.
- **Quotes are ASCII `"` only.** There is no escape syntax for embedding a `"` inside
  a value; avoid quotes inside values and keep them paired. An unmatched quote is not
  diagnosed.
- **Indentation is irrelevant.** Leading/trailing whitespace is stripped.
- **UTF-8 required; a leading BOM is ignored** (`utf-8-sig`), without shifting lines.
- **Separator must be an ASCII space.** The head is everything before the first space;
  a tab inside the head is not a separator:
  `<file>:1: 未知语句 '包\tledger'（只认 包/栈/实体/路由/槽/规则/测试/用）`
- **Punctuation must be half-width.** A full-width colon becomes part of a name:
  `<file>:3: 实体名不合法：'账目： id'（只用字母/数字/下划线或中文，且不以数字开头）`
- **Unknown head** fails on its line, e.g. `密码 abc`:
  `<file>:3: 未知语句 '密码'（只认 包/栈/实体/路由/槽/规则/测试/用）`

## 3. `包` — package
```text
包 <name>
```
- Name is a Python identifier (Chinese allowed, e.g. `记账本`), not a keyword, no spaces.
- Exactly one `包`; it names the generated project: `包 ledger`.

- `包` / `包 ledger 栈 py/fastapi/sqlite` → `<file>:1: 包 后面只能跟一个名字`
- `包 1todo` → `<file>:1: 包名不合法：'1todo'`; a second `包` → `<file>:3: 包 只能写一次`
- missing `包` → `<file>:1: 缺少 包 语句`

## 4. `栈` — stack
```text
栈 <lang>/<framework>[/<db>]
```
- First segment `[A-Za-z0-9_-]+`, then one or more `/segment` (`[A-Za-z0-9_.-]+`).
- Exactly one `栈`. `check` validates shape only; `build` resolves it through `STACKS`
  in `src/nlz/expand.py`. Known stacks: `py/fastapi/sqlite`, `py/flask/sqlite`,
  `node/http/sqlite`, `ts/node`, `rust/std`, `go/net-http`, `java/httpserver`,
  `dotnet/http`, `c/socket`, `cpp/socket`, `ts/canvas`.

`栈 py/fastapi` passes `check` but has no template:

```text
E_SLOT: 不认识的栈 'py/fastapi'（已知：py/fastapi/sqlite, ts/canvas, py/flask/sqlite, node/http/sqlite, ts/node, rust/std, go/net-http, java/httpserver, dotnet/http, c/socket, cpp/socket）
```

- `栈 python` → `<file>:2: 栈 要写成 lang/framework[/db]，拿到 'python'`
- missing `栈` → `<file>:1: 缺少 栈 语句`

## 5. `用` — macro
```text
用 <name>@<version>
```
- Optional, at most once. The template declares its macro in `meta.json`
  (`"macro": {"name": "crud-fa", "version": 1}`); a name or version mismatch refuses
  expansion. Without `用`, the implicit template choice is used.
- Today: declaration + version check + manifest recording; no loadable macro library.
- Valid: `用 crud-fa@1`. Mismatch:
  `E_MACRO: 宏不匹配：说明书写 nope@9，模板声明 crud-fa@1（模板改了？重锁或改说明书）`

## 6. `实体` — entity
```text
实体 <name>: <field>:<type>[=<default>], <field>:<type>[=<default>], ...
```
- Types: `int`, `str`, `bool`, `float`. Fields are comma-separated; commas inside
  quotes do not split.
- Defaults are parsed **and type-checked** at parse time: `str` may be bare or quoted;
  `int`/`float` must be unquoted numbers (`float` finite); `bool` accepts
  `true`/`false` in any case.
- At least one field, and at least one field other than `id`. `id` is not required by
  the grammar, but `py-fastapi` fixes it as the auto-increment key and excludes it from
  the input model, so an `id`-only entity would generate an empty model.
- Valid: `实体 账目: id:int, 摘要:str, 金额:float, 已结清:bool=false`

| Input | Output |
| --- | --- |
| `实体 任务 id` (no colon) | `<file>:3: 实体 缺少冒号，应写成 实体 名字: 字段:类型[, ...]` |
| `实体 1账目: id:int` | `<file>:3: 实体名不合法：'1账目'（只用字母/数字/下划线或中文，且不以数字开头）` |
| `实体 任务: id, title:str` | `<file>:3: 字段 'id' 缺少类型，应写成 名字:类型` |
| `实体 任务: id:integer` | `<file>:3: 字段 'id' 的类型只认 int/str/bool/float，拿到 'integer'` |
| duplicate field `id` | `<file>:3: 字段 'id' 重复` |
| only `id` | `<file>:3: 实体至少要有一个 id 以外的字段（id 由模板自动补成自增主键，不算业务字段）` |
| `数量:int=abc` | `<file>:3: int 字段的默认值必须是整数，拿到 'abc'` |
| `金额:float="1.5"` | `<file>:3: float 字段的默认值不要加引号：'"1.5"'` |
| two entities named `任务` | `<file>:4: 实体 '任务' 重复` |

### Multiple entities
Several `实体` statements mean one application with several resources. Each entity
needs an explicit route, and rules/tests must name their entity:

```text
包 shop
栈 py/fastapi/sqlite
用 crud-fa@1
实体 商品: id:int, name:str, price:int=0
实体 订单: id:int, note:str
路由 商品 = /products
路由 订单 = /orders
规则 商品.name为空 -> 400 "商品名不能为空"
测试 商品 POST /products 带 name="" 期望 400
测试 订单 GET /orders 期望 200
```

- Routes are global and unique; the ledger is per entity, so a `商品` rule cannot be
  covered by an `订单` test. Multi-entity specs cannot use `槽 路由` or fragment slots.
- Missing route: `<file>:3: 多实体必须给每个实体写路由：路由 <实体> = /路径`

## 7. `路由` — route
```text
路由 <entity> = /path
```
- Starts with `/`, must not end with `/`, cannot be `/` alone.
- Single-entity specs may omit it; then `槽 路由` or the template default applies.
- `expand` rewrites test paths starting with the template's default prefix to the
  entity route (tests written `/tasks` follow a decision of `/todos`).
- `路由 商品 /products` → `<file>:5: 路由 写法：路由 <实体> = /路径`
- unknown entity `幽灵` → `<file>:7: 路由 指向的实体 '幽灵' 不存在（实体有：订单, 商品）`
- shared `/x` → `<file>:6: 路由路径 '/x' 被 '商品' 和 '订单' 同时使用`
- `路由 商品 = /products/` → `<file>:5: 路由 '商品' 的路径不合法：'/products/'（要以 / 开头、且不以 / 结尾）`

## 8. `槽` — slot
```text
槽 <name> = <value>
槽 <name> = ?
```
- Names cannot contain whitespace, `=`, or quotes. Matching outer double quotes are
  stripped from values. Bare `?` delegates; a quoted `"?"` is the literal value `?`.
- `check` does not validate slot names or values; `build` checks them against the
  template's `meta.json`. Omitting a slot uses the template default.
- Valid: `槽 路由 = ?`, `槽 错误语言 = zh`, `槽 路由 = "/items"`.

| Input | Output |
| --- | --- |
| `槽 路由` (no `=`) | `<file>:4: 槽 写法：槽 名字 = 值，或 槽 名字 = ?` |
| `槽 路由 =` | `<file>:4: 槽 的值不能为空（要交给 filler 就写 ?）` |
| `槽 路 由 = x` | `<file>:4: 槽位名不合法：'路 由'（不能含空格、=、引号）` |
| same slot twice | `<file>:5: 槽位 '路由' 重复` |

### Choice slots and the decision file
A choice slot has options with letters (`A`, `B`, `C`, …). A hardwired value must be an
option; a decision value may be the letter or the option value (case-sensitive).
`--decisions` is a JSON object of string→string, e.g. `{"路由": "C"}`.

```text
E_SLOT: 槽位 '路由' 的值 '/books' 不在选项里（可选：/tasks, /todos, /items）
E_SLOT: 槽位 '路由' 在说明书里写成 ?，需要 filler 给出决策（配置文件 / 人或模型；CLI 用 --decisions）
E_SLOT: 槽位 '路由' 冲突：说明书写的 '/tasks'，决策给的是 '/items'
E_SLOT: 说明书里的槽位 '颜色' 模板不认识（模板有：路由, 错误语言, 校验片段）
E_SLOT: 决策里的槽位 '颜色' 模板不认识（模板有：路由, 错误语言, 校验片段）
```

### Fragment slots
`py-fastapi` declares `校验片段` with `max_lines: 4`,
`allowed: ["payload", "str", "len", "HTTPException"]`, `fallback: "return None"`.
The answer is a Python function-body string in the decision file (JSON `\n` for
newlines), and the spec must delegate it:

```text
E_SLOT: 片段槽 '校验片段' 只能在说明书里写成 ?（片段内容由决策文件提供，不能钉死）
E_SLOT: 片段 5 行，超过上限 4 行（第 7 行）
```

Before gates, the engine enforces the line limit, bans
`import`/`def`/`class`/`lambda`/`global`/`nonlocal`/`with`/`await`/`yield` and dunder
names, and allows only declared names. Correct behavior is decided by the gates. Each
fragment line maps back to the spec `槽` line in `map.json`.

### Slots with multiple entities
``E_SLOT: 多实体用 `路由 <实体> = /路径` 指定前缀，不要用 槽 路由``
`E_SLOT: 多实体暂不支持片段槽：说明书/决策里不要给 校验片段（片段槽目前只服务单实体模板）`

## 9. `规则` — rule
```text
规则 [<entity>.]<str field>为空 -> <4xx status> "<message>"
```
- Only one condition exists: a `str` field is empty. The field must exist and be `str`.
- Status must be `4xx`; `500` is rejected. Spacing around `->` and before the message
  is optional (`规则 摘要为空->400"消息"` is valid). The message cannot contain `"`,
  but may contain `#`.
- Multi-entity specs qualify the field (`商品.name为空`); single-entity specs may omit
  the qualifier. Every rule must be covered by a test (§11).
- Valid: `规则 title为空 -> 400 "标题不能为空"`, `规则 备注为空 -> 422 "备注不能为空"`.

- status `500` → `<file>:4: 规则 只支持：规则 [实体.]<字段>为空 -> 4xx "消息"（别的条件形式未实现）`
- non-`str` field `金额` → `<file>:4: 规则只支持 str 字段的「为空」判断，'金额' 是 float`
- unknown field `编号` → `<file>:4: 规则引用了实体 '任务' 里不存在的字段 '编号'（该实体有：id, title）`
- no entity in file → `<file>:3: 没有 实体 就不能写 规则/测试`
- multi, no qualifier → `<file>:7: 多实体时 规则 必须带实体名，例如 规则 商品.字段 …`

## 10. `测试` — test
```text
测试 [<entity>] <METHOD> <path> [带 <field>=<value>[, ...]] 期望 <status>
```
- Methods: `GET`, `POST`, `PATCH`, `PUT`, `DELETE`; uppercase only.
- Path starts with `/`, ends at whitespace. `带` is optional; if present it needs at
  least one pair. Status starts with `2`, `4`, or `5`.
- Each test becomes one pytest case asserting the status only.
- For `POST`/`PATCH`/`PUT` expecting `2xx`, the body must include every required field
  (not `id`, no default); otherwise pydantic answers 422 first and the case can never
  pass. `4xx`/`5xx` cases are exempt.
- Multi-entity specs prefix the method with the entity name.

Values in the body: `"text"` → `str` (outer quotes removed); `true`/`false` →
`bool`, case-insensitive (`True` works); `12` → `int`; `12.5` → `float`; a bare word
such as `买菜` → `str` (same as quoting it).

Valid: `测试 POST /tasks 带 title="买菜", price=12.5, done=true 期望 201`,
`测试 POST /tasks 带 title=买菜 期望 201`, `测试 PUT /tasks/1 带 title="x" 期望 200`.

- `测试 FETCH /tasks 期望 200` → `<file>:4: 测试 写法：[实体] POST /路径 带 字段=值 期望 201（"带" 可省；多实体时必须带实体名）`
- `带 摘要 期望 201` → `<file>:4: 请求体要写成 字段=值，拿到 '摘要'`; body field `1x` → `<file>:4: 请求体字段名不合法：'1x'`
- duplicate body field → `<file>:4: 请求体字段 'title' 重复`
- unknown body field → `<file>:4: 测试引用了实体 '任务' 里不存在的字段 '编号'（该实体有：id, title, done）`
- bool field with `"yes"` → `<file>:4: 测试里 done='yes' 与字段类型 bool 不符`
- `2xx` missing `email` → `<file>:4: 测试期望 201，但请求体缺必填字段 email（这些字段没有默认值，不写会被 pydantic 拒成 422，用例不可能过）`

## 11. Rule ↔ test ledger
Every rule needs a test that (1) belongs to the same entity, (2) expects the same
status, and (3) carries the rule's field in `带` (any value). Extra tests are fine, and
one test can cover several same-status rules. Only status + field presence is checked,
so `带 摘要="买菜" 期望 400` satisfies the ledger; real behavior is enforced by the
generated pytest suite during `build`.

```text
<file>:4: 规则「title为空 -> 400」在实体 '任务' 上没有对应的测试。补一条：测试 任务 POST <路径> 带 title="" 期望 400
```

## 12. What `build` guarantees
Order: parse → template resolution → lock check → expand → staging → gates → `map.json`
→ rename.

- `-o` must resolve inside the current directory and must not exist:
  `E_WRITE: 输出目录已存在，先删掉或换一个：<out>`
- `templates.lock` must exist and match the selected stack's template files by sha256:
  `E_LOCK: 模板未锁定：<cwd>/templates.lock（先跑 python -m nlz lock，模板一改就要重锁）`.
  `python -m nlz lock` rewrites it deterministically (93 files here; re-running on
  unchanged templates is byte-identical).
- Expansion writes to a `.nlz-*` staging directory. Gates from `meta.json` run in
  order; the first non-zero exit stops. On failure staging is deleted and the target
  never appears:
  `E_GATE: 生成物没通过门禁（未落盘）。` / `[test] test 层没通过（退出码 1）` (truncated)
- `map.json` records per generated line: template line, spec line, and slot decision.
  `manifest.json` lists the same files. `audit` re-hashes bytes, catches tampering even
  when the line count is unchanged (status code, CRLF, BOM), and reports coverage:

  ```text
  ok: 8 个文件 / 264 行，可追溯 264 行（100.0%），模板固定行 0
  FAIL: 8 个文件 / 264 行，可追溯 264 行（100.0%），模板固定行 0
    src/routes.py 内容和 map.json 记的 sha256 不符（被手改过？）
  ```

## 13. Known limitations
1. **Rules have one shape:** `str` field empty → `4xx`. No numeric ranges, combinations,
   regexes, or cross-field validation.
2. **No relations:** no foreign keys, joins, pagination, filtering, or authentication;
   each entity is standalone CRUD.
3. **Tests assert status codes only**, never response bodies or field values.
4. **The lexer is minimal:** one statement per line, ASCII space separators, half-width
   punctuation, no escapes, no continuations.
5. **Slot values come from templates.** Adding `/books` to `py-fastapi` requires editing
   the template and re-running `python -m nlz lock`.
6. **`id` and types are template assumptions.** `py-fastapi` fixes `id`; only
   `int`/`str`/`bool`/`float` exist; defaults are type-checked at parse time.
7. **Stack names are hardcoded** in `src/nlz/expand.py`; unregistered stacks fail with
   `E_SLOT`.
8. **Templates need a local toolchain.** A missing compiler/runtime fails the gate, so
   `build` fails closed even for a valid spec.

## 14. Quick verification
All commands below were run from the repository root in this order; outputs are copied
from that run.

```text
$ python -m nlz check examples/todo.nlz
ok: examples/todo.nlz  包=todo  栈=py/fastapi/sqlite  实体=1  规则=1  测试=6  槽=2（委托 1）
  槽 路由 = ? 待 filler（第 5 行）
  槽 错误语言 = zh（第 6 行）

$ python -m nlz lock
ok: 已写入 <cwd>/templates.lock（93 个模板文件）

$ python -m nlz build examples/todo.nlz -o .tmp/todo --decisions examples/decisions.json
ok: 已生成 <cwd>/.tmp/todo
  栈=py/fastapi/sqlite  实体=1  规则=1  测试=6  map=<cwd>/.tmp/todo/map.json

$ python -m nlz audit --out .tmp/todo
ok: 8 个文件 / 264 行，可追溯 264 行（100.0%），模板固定行 0
```
