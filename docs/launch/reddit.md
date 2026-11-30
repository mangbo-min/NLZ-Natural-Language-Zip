# Reddit 发布文案 — NLZ

> 目标：r/programming、r/Python、r/golang、r/rust、r/dotnet、r/cpp、r/java（英文）
> 数据快照：2026-11-30，仓库 HEAD `5cceeb0`
> 仓库：https://github.com/mangbo-min/NLZ-Natural-Language-Zip （MIT）

各版块单独成段，开场、例子和问题都不一样；不要同一天全部发出去，按下面的清单排期。

---

## r/programming

**Title:** I built a deterministic code generator for CRUD services that refuses to write output when tests fail

**Body:**

Every team I have worked on has a pile of internal CRUD services that are 90% the same:
one table, five routes, one "this field can't be empty" check, and a handful of tests.
Generating that shape is not hard. Making the generated result reviewable is.

So I built NLZ around three constraints:

1. The input is a short controlled spec, not free-form prose. Eight statement types,
   one per line, parsed with hard errors and line numbers.
2. Expansion is pure template substitution. No timestamps, no randomness, no model
   sampling. Same spec + same templates = byte-identical output (7/7 spec sets, checked
   with sha256).
3. The generated app's own gates run before anything is written: compile, pytest, ruff
   (or tsc/node for the TS stack). If a gate fails, the staging directory is deleted and
   the output path never appears.

The part I care about most is `map.json`: every generated line records the template
line and the spec line that produced it, and `nlz audit` re-checks the mapping against
the real bytes. On the todo example that is 264/264 lines, 100%.

What it is not: a general code generator. The rule language has exactly one rule type
(a `str` field must not be empty -> 4xx). No auth, pagination, or relations. Tests
assert status codes only. If your service doesn't fit that shape, this will waste your
time.

There is an optional tiny-model path for filling slots (a choice letter, or at most
four lines of a validation body), but execution is the judge; the model cannot declare
success.

I would genuinely like to know: has anyone here needed a line-level provenance map for
generated code during review, or is a clean diff enough in practice? That answer decides
whether I keep building on this or stop at "a nicer scaffolding tool".

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/Python

**Title:** A 12-line spec that compiles to FastAPI + SQLite + pytest, with compile/pytest/ruff as a hard gate

**Body:**

I kept writing the same FastAPI service: one model, one router, sqlite, a 400 when a
string field is empty, and pytest cases for the status codes. The boilerplate is fine;
what kept biting me was the drift between "what the ticket asked" and "what the code
does three edits later".

This is my attempt to make that drift checkable. The input is a small spec (abridged
here; the full todo example is 12 lines):

```text
包 todo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
槽 路由 = ?
规则 title为空 -> 400 "标题不能为空"
测试 POST /tasks 带 title="" 期望 400
测试 GET /tasks/999 期望 404
```

`nlz build` renders it into `src/{main,models,routes,db}.py` + tests, then runs
`compileall`, `pytest -q`, and `ruff --isolated --select E4,E7,E9,F` in a staging dir.
Only if all three pass does it rename into place. The todo example is 12 spec lines ->
240 product lines (20.0x), and `nlz audit` verifies every line against `map.json`
(264/264 including the manifest).

Two things worth flagging for Python people:

- The generated code is plain, boring FastAPI. No runtime library, no decorator magic.
  You can take the output and delete NLZ.
- I also wired a 0.8B local model (ollama) for slots. It only picks options or writes a
  <=4-line `_check` body; the fragment goes through AST checks and then compile/pytest/
  ruff. Held-out pass@1 went 2/12 -> 9/12 after Modelfile tuning (no LoRA, weights
  untouched). Small sample; read it as a signal, not a benchmark.

Limits: one rule shape only, no auth/pagination/relations, status-code assertions only,
and the gates are local (tested on Windows 10 + Python 3.13, not in CI yet).

If you build services like this: would a spec layer actually survive contact with your
team's review process, or would everyone just edit the generated Python? I'm curious
where it breaks first.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/golang

**Title:** Same spec, generated as Go stdlib: net/http + in-memory store, gated by go test and go vet

**Body:**

The Go stack was the one I expected to be easiest and it mostly was: `net/http` with a
single handler and a small method switch, an in-memory `map[string][]Record` store with
auto-increment ids, and `encoding/json` only where ordering doesn't matter. No
third-party modules, so the gate is just `go test` and `go vet`.

The project (NLZ) takes a short controlled spec and expands it deterministically into a
Go service. The point isn't generation speed; it's that the build refuses to emit
anything unless the generated module actually compiles and passes its tests:

```text
包 ledger
栈 go/net-http
实体 账目: id:int, 摘要:str, 金额:float, 已结清:bool=false
路由 账目 = /items
规则 摘要为空 -> 400 "摘要不能为空"
测试 POST /items 带 摘要="" 期望 400
```

One entity = 527 lines of template, 607 product lines, ~1.5s including the gate (first
run with an empty build cache was 19.7s - that's Go's cache, not the generator). Temp
build directories are removed on failure.

Things I'd call out honestly:

- The Go template is Windows-tested like the rest of the repo. Nothing Windows-specific
  in the Go output, but I haven't run the gate on Linux/macOS, so "cross-platform" is
  unverified.
- It generates standard HTTP handlers, no framework, no ORM. If you want chi/echo/gorm,
  this is not that.
- The spec language is tiny: one validation rule type, status-code tests only, no auth
  or pagination.

Question for Go folks: for generated server code, would you rather see a `go.mod` with
zero dependencies (what it does now) or idiomatic `net/http` + a router you already use?
I picked zero deps so the gate can run offline, but I'm not sure that's what a team
would actually ship.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/rust

**Title:** A spec-to-Rust codegen with zero crates: std TCP + JSON, and `cargo test --offline` as the gate

**Body:**

I wanted to know how small a Rust CRUD service can be if you refuse dependencies, and
whether "generated but gated" feels different from "generated and hoped for". The
template turned out to be one of the larger ones: 852 lines of `.tpl`, producing 919
lines of Rust, with only `std` - a tiny TCP/HTTP parser, `serde`-free JSON, and a
`BTreeMap` store behind a `Mutex`.

The generator (NLZ) takes a controlled spec and expands it deterministically. Expansion
is pure substitution and `templates.lock` pins the templates by sha256, so two builds of
the same spec are byte-identical. Before the output path exists, the gate runs:

```text
cargo test --offline
cargo clean
```

`--offline` is deliberate: the gate must not need the network, so a fresh checkout can
verify a build. If the test fails, the staging dir is deleted; no half-written `src/`.

Honest limits, because Rust people will ask:

- No async, no tokio, no axum. It's a blocking `TcpListener` with a hand-rolled parser.
  Fine for "show the generated service compiles and behaves"; not what I'd run in prod.
- JSON is hand-rolled (no serde), so the string escaping is the template's job. That is
  exactly the kind of code I would not want to review by hand - which is the point of
  having a gate, but it is still code you would need to trust.
- Windows-tested; `cargo test --offline` was run on the local toolchain only.

I'd like feedback on the tradeoff: is a zero-dependency generated service useful to
you (auditable, no supply chain), or is "just use axum + serde" the only defensible
answer? I can take the second answer.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/dotnet

**Title:** C# + .NET 8 HttpListener, zero NuGet: a codegen whose gate is `dotnet build` plus a real test exe

**Body:**

Some of the stacks use a framework; the .NET one doesn't. It targets .NET 8 with
`System.Net.HttpListener` and `System.Text.Json`, so the generated project has no NuGet
packages and the gate can run offline: `dotnet build`, run the generated test
executable, clean.

The spec language is small on purpose (one entity, five routes, one "string field must
not be empty" rule, status-code tests). NLZ expands it with templates and only writes
the output if the gate passes; a failed build leaves no target directory behind. The
.NET template is 598 lines and produces ~635 lines of C# in ~1.9s including the gate.

Why HttpListener instead of minimal APIs? Because I wanted the gate to be `dotnet
build` + a test binary with zero package restore - the same reason the Rust stack is
`std`-only and the C stack talks WinSock2 directly. It keeps verification hermetic,
which is the property I care about here.

Caveats:

- `HttpListener` is Windows-oriented in practice. The whole repo is tested on Windows
  10; I have not verified this stack on Linux, and I'm not claiming it is portable.
- No EF Core, no DI container, no auth. It is a teaching-sized CRUD service, not an
  architecture recommendation.
- Tests are a console runner asserting status codes, not xUnit - again, zero restore.

If you maintain .NET services: does a "no NuGet, offline gate" constraint buy you
anything real (CI in restricted networks, SBOM simplicity), or is it solving a problem
nobody has? I'd rather hear that now than after building more stacks.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/cpp

**Title:** C++17 + WinSock2 CRUD codegen, with g++ and a self-test as the hard gate (Windows-only, for now)

**Body:**

This started as a sanity check: how much C++ does a CRUD service need if you only use
C++17 and WinSock2? Answer: about 1,364 generated lines from a 1,332-line template,
including a hand-written HTTP parser, a JSON writer, and a self-test `main`.

NLZ takes a small controlled spec (`包`, `栈`, entity with four field types, routes,
one empty-string rule, status-code tests) and expands it with templates. The gate is
`g++` compile + run the self-test + clean. If the test binary fails, nothing is written
to the output path. Build time is ~5.8s on this machine, mostly compiler.

I am not going to pretend this is production C++. There is no TLS, no thread pool, the
JSON parser assumes well-formed input, and the winsock code is Windows-only. What it
does show is that the same spec that produces a FastAPI service can also produce a
compiling, self-testing C++ service - which is the part I found interesting.

If you write C++ servers: what would you want a generated skeleton to get right first -
error handling, buffer management, or build configuration? I know where I'd start, but
I suspect the answers differ by domain.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## r/java

**Title:** JDK HttpServer, no Maven/JUnit: deterministic CRUD codegen gated by javac and a self-test main

**Body:**

A Java CRUD service with zero build-system assumptions: `com.sun.net.httpserver.
HttpServer` from the JDK, `javac` to compile, and a generated `ApiTest` main that runs
the status-code checks. No Maven, no Gradle, no JUnit, no external jars - so the gate
is just `javac` + `java`.

The generator (NLZ) expands a controlled spec into that project deterministically, and
the gate decides whether anything is written. The Java template is 993 lines and emits
~1,054 lines in ~1.1s, in the same range as the other compiled stacks (Go ~1.5s,
Rust ~1.9s, .NET ~1.9s).

Honest notes:

- JDK 21 on the test machine; `HttpServer` is `com.sun.net.httpserver`, which is
  supported but not exactly the API people reach for in production. A Spring Boot
  template would be more realistic and much heavier to gate - I chose hermetic
  verification first.
- The self-test calls the route handler directly and asserts status codes; it does not
  spin up a socket or validate response bodies.
- No auth, no pagination, one rule type. Same narrow scope as the other stacks.

For Java people: is "javac + a main that asserts" a useful gate for generated code, or
would you only trust a real test framework? I'm biased toward hermetic gates but I
would like to know if that reads as a toy.

Repo (MIT): https://github.com/mangbo-min/NLZ-Natural-Language-Zip

---

## 发布前检查清单

### 发到哪

- 七个版块按顺序发，**不要同一天**：先 r/programming（最宽），隔 1–2 天再发对应语言版。
  同一账号短时间内多处同链接会被当成 spam。
- 每个版块发 **text post**（不是 link post）：正文里放 1 次仓库链接，标题不要带 URL。
- 先读当前版规再发：
  - r/programming：对 "I made this" 类帖子限制较严，先看 sidebar/置顶；必要时发到
    允许的分享日或改成讨论帖（"does generated code need a provenance map?"）。
  - r/Python：带上正确 flair（如 `Showcase` / `Discussion`，以版规为准），标题和正文
    都要说明作者身份。
  - r/golang、r/rust、r/dotnet、r/cpp、r/java：各自对自我推广、flair、标题格式有要求，
    发前逐条确认；有的版要求先参与社区再发项目。
- 正文第一段就写 "I'm the author"，不要伪装成用户推荐。

### 何时发

- 美东时间工作日 09:00–11:00 流量最好（按当天时差换算成北京时间，通常在晚上）；
  周末整体偏低。
- 不同版块错开发：r/programming 与 r/Python 至少间隔一天；语言版可以在后续 2–3 周内
  逐个发，每次根据上一条的评论修改措辞。
- 发完 24 小时内回评论；语言版尤其会被问「为什么不用框架/库」，提前准备好答案。

### 需要附什么

- 每个帖子正文至少给一段 spec 代码块（用户不点链接也能看懂）。
- 一个 ≤20 秒 GIF 或 asciinema：`build` 成功 → `audit` 100% → 手改一行 → `audit` FAIL。
- 对应栈的 `scripts/accept_<栈>.sh` 输出截图（可选，证明门禁真跑）。
- 不要放 star 数、下载量、性能承诺；不要在正文里堆多个链接。
- 语言版附一句「测试环境：Windows 10 + 对应工具链」，避免被当成跨平台承诺。

### 如何回复常见质疑（3 条 Q&A）

**Q1：「这不就是 Copilot/Cursor 能做的事吗？」**
A：Copilot/Cursor 在编辑器里补全代码，适合探索和一次性改动；NLZ 的输入是一份可
校验的说明书，输出确定、可溯源、且必须过门禁。两者解决的问题不同：一个帮你写得快，
一个保证「同一份需求重建出同一份代码，而且每行都能追回需求」。我没有说 NLZ 更好，
复杂业务它直接写不了。

**Q2：「为什么只有一种规则？真实业务根本不够用。」**
A：对，真实业务不够用。当前只支持 `str 字段为空 -> 4xx`，没有范围、组合、跨字段
校验；也没有认证/分页/关联。这是刻意的范围限制：先把「确定性 + 门禁 + 溯源」这条
链路做扎实，再谈表达力。如果你的服务不匹配这个形状，NLZ 不是正确工具。

**Q3：「11 个栈是不是摊大饼？模板维护成本谁出？」**
A：模板合计 8349 行，这是真实的一次性成本，也是长期维护成本。每套栈都有验收脚本
（构建 + audit + 两遍确定性比对），模板改动必须重锁。C/C++ 栈目前 Windows-only，
这是明确的技术债。我公开写这些数字，是因为不想让人以为「支持 11 栈」等于「11 个
生产可用框架」。
