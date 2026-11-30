# Show HN 发布文案 — NLZ

> 目标平台：Hacker News（Show HN，英文）
> 数据快照：2026-11-30，仓库 HEAD `5cceeb0`
> 仓库：https://github.com/mangbo-min/NLZ-Natural-Language-Zip （MIT）

## 标题候选（均 ≤80 字符）

| # | 标题 | 字符数 |
| --- | --- | ---: |
| 1 | Show HN: NLZ - a tiny spec language that compiles to auditable CRUD apps | 72 |
| 2 | Show HN: 12 lines of controlled NL in, auditable CRUD app out, 11 stacks | 72 |
| 3 | Show HN: A deterministic CRUD codegen that refuses to write when tests fail | 75 |

推荐 1：说明了「是什么」和「凭什么」（auditable），不承诺能力范围之外的东西。
2 更抓数字，3 更抓「失败不落盘」这个行为，按当天想强调的点选。

---

## 正文（English）

I built NLZ: you write a short controlled spec, it expands it through templates into a
complete CRUD app, runs the app's own build/test/lint gates, and writes the output only
if every gate passes. Every generated line maps back to the spec line that produced it.

It is not a general AI programmer. The scope is deliberately narrow: one entity (or
several independent ones), four field types, five CRUD routes per entity, one kind of
rule (`a str field must not be empty` -> 4xx), and status-code tests.

```text
# examples/todo.nlz (the spec, 12 lines of statements)
包 todo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
槽 路由 = ?
槽 错误语言 = zh
规则 title为空 -> 400 "标题不能为空"
测试 POST /tasks 带 title="买菜" 期望 201
测试 POST /tasks 带 title="" 期望 400
测试 GET /tasks 期望 200
测试 GET /tasks/999 期望 404
测试 PATCH /tasks/1 带 title="" 期望 400
测试 DELETE /tasks/999 期望 404
```

`nlz build` turns that into a 240-line FastAPI + SQLite + pytest project, then runs
compile + pytest + ruff in a staging directory. If anything fails, the staging directory
is deleted and the output path never appears. `nlz audit` re-reads the emitted
`map.json` and checks every line against the real files, byte for byte: 264/264 lines
traceable on the todo example (240 product lines + the 24-line `manifest.json`; both are
recorded in `map.json`).

### Why not just let an LLM write the app?

For a throwaway script or a one-off internal tool, an LLM in an editor is the better
tool. I use it. The problem starts when the same kind of service is generated for the
20th time and somebody has to review it. Two properties are missing by default:
reproducibility (the same prompt gives different code on Tuesday) and provenance (which
requirement produced this line, and did anyone test it?).

NLZ trades expressiveness for those two properties. The spec language is tiny on
purpose. If your service does not fit the shape, NLZ is the wrong tool, and I would
rather say that up front.

There is a small model in the loop, but it only fills slots: it picks a choice letter
(one token), or writes at most four lines of a validation function body. Execution
decides whether it was right; the model never gets to declare success. The 0.8B model
goes from 2/12 to 9/12 on a 12-question held-out fragment set after Modelfile tuning.
That is prompt/contract tuning, not LoRA - the weights are untouched (same GGUF sha256
before and after).

### Numbers (all reproducible from the repo)

- 11 stacks: FastAPI, Flask, Node http, TS node, Rust std, Go net/http, Java HttpServer,
  .NET 8 HttpListener, C11 WinSock2, C++17 WinSock2, and a TS canvas app.
- Determinism: 7/7 spec sets build twice to byte-identical output.
- Traceability: 7/7 spec sets audit at 100% (todo: 264/264 lines).
- Rejection: 16/16 bad inputs fail in the right place - 11 syntax errors point at the
  exact line, 5 semantic errors return a machine-readable code.
- Compression: 12 spec lines -> 240 product lines (20.0x) on the todo example. CRUD
  stacks land at 17-23x; the number drops as the app grows because fixed files get
  amortized.
- Cost: 8,349 lines of templates (measured with `cat templates/*/*.tpl | wc -l`) and
  258 tests passing (`python -m pytest -q`; 104s on this machine). That template cost is
  real and it is the part that needs maintenance.

### Limits

- One rule type only: `str` field empty -> 4xx. No ranges, no cross-field checks.
- No auth, pagination, or relations. It is CRUD over independent tables.
- Tests assert status codes only; they do not check response bodies.
- Templates must be maintained per stack, and adding a stack means writing and gating a
  real app in that language.
- Gates are local (no containers), and you need the toolchain for whichever stack you
  pick installed on the machine. Everything was tested on Windows 10; the C/C++
  templates use WinSock2 and are Windows-only today. Linux/macOS gates are untested.
- The fragment evaluation is 12 questions. That is enough to see a signal, not enough
  for a confidence interval.

### What to try

```bash
pipx install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip
mkdir demo && cd demo
printf '包 t\n栈 py/fastapi/sqlite\n实体 任务: id:int, title:str\n路由 任务 = /tasks\n测试 POST /tasks 带 title="a" 期望 201\n' > spec.nlz
nlz lock
nlz build spec.nlz -o out
nlz audit --out out
nlz explain src/main.py:1 --out out
```

The thing I would most like feedback on: is the "small spec + real gates + per-line
provenance" tradeoff useful to anyone outside my own workflow, and which stack would you
add first. I am also curious whether the audit format is readable enough for a code
review, or whether it needs a diff view.

---

## 发布前检查清单

### 发到哪

- 主帖：`https://news.ycombinator.com/submit`，类型选 **Show HN**，URL 填仓库地址，
  标题从上面三个候选里选一个（不要加 emoji、不要改写成「Ask HN」）。
- 不另开评论区自顶；发布后 24 小时内逐条回复，尤其是质疑。
- 可同步发一条到个人博客 / Bluesky / Mastodon 作为入口，但 HN 只发一帖。

### 何时发

- 周二到周四，美东时间 08:00–10:00 发帖（按当天时差换算成北京时间：冬令时约
  21:00–23:00），给欧洲下午和美东早晨各留一个高峰。
- 避开周一（积压帖多）和周五（周末流量下滑）；避开美国节假日。
- 发布后前 2 小时守在评论区，Show HN 的排序很吃早期互动。

### 需要附什么

- **GIF（必备，10–20 秒）**：`nlz build` 成功落盘 → `nlz audit` 全绿 → 故意改坏
  一行再 `audit` 报 FAIL。一个动图同时讲清「真门禁」和「可追溯」。
- 仓库链接（正文一次即可，不要在标题里塞 URL）。
- 一段可复制的 spec（正文已给），方便读者先看懂再点进去。
- 可选：`docs/ACCURACY.md` 和 `docs/COMPRESSION.md` 的链接，给想核对数字的人。
- 不要放 star 数、下载量、性能承诺；仓库是新的，没有这些。

### 如何回复常见质疑（3 条 Q&A）

**Q1：「这不就是模板代码生成吗？套了个 AI 的壳。」**
A：对，引擎就是确定性模板展开，我没有把它包装成通用 AI。区别在说明书这一层：
模板生成器只认模板参数，NLZ 认一份能被人读、被 `check` 校验、还能逐行追回的说明书；
再加真门禁（真跑编译/测试/lint）和失败不落盘。如果你只需要模板参数，OpenAPI
Generator 之类更成熟，我不会说 NLZ 更强，只是输入形态和溯源方式不同。

**Q2：「11 个栈？模板维护得过来吗？迟早烂掉。」**
A：会，如果没人维护。每套栈都有一个 `scripts/accept_<栈>.sh` 验收脚本（构建 +
audit + 确定性比对），模板一改就要重锁；8349 行模板是这套东西的真实成本，我在文里
直接写了。目前 C/C++ 栈是 Windows-only（WinSock2），这是债，不是特性。

**Q3：「为什么非要塞一个 0.8B 的小模型？直接让大模型写不就行了？」**
A：模型只做两件小事：选槽位字母（1 个 token）和写 ≤4 行的校验片段。它的输出必须
过编译 + pytest + ruff 才算数，所以它没有「宣布成功」的权力。实测模型只影响 2–3%
的产物行；想要大模型直接写整个应用，那是另一个产品，不是这个。

**补充（同一问题的追问）**：确定性和可追溯的实际好处有两个场景：同一份说明书在
任何时候重建都得到同一份代码，适合审计和回归；review 时能回答「这行 404 是谁要求的」，
`nlz explain` 直接指回说明书行号和模板行号。代价是说明书表达力很窄，复杂业务写不了。

---

## 自检

- 标题字符数：72 / 72 / 75（脚本实测）。
- 正文数字来源：`docs/ACCURACY.md`（7/7、100%、16/16、2/12→9/12、264/264）、
  `docs/COMPRESSION.md`（12 行、240 行、20.0×、17–23×）、`docs/GRAMMAR.md`（11 栈）、
  `README.md`（264 行、安装命令）；`258 tests` 与 `8349` 为 2026-11-30 本机实测
  （`python -m pytest -q`；`cat templates/*/*.tpl | wc -l`）。
- 未使用 star 数、用户数、性能承诺；未使用「revolutionary / fastest / best」类词。
- 数字口径：模板 **8349** 行、测试 **258**、todo 产物 **264** 行、压缩比 **20.0×**，
  均已与 `docs/COMPRESSION.md` / `docs/ACCURACY.md` 同步（2026-11-30 本机实测）。
