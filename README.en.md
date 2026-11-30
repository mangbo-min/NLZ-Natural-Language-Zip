# NLZ — Natural Language Zip

**English** · [中文](README.md)

[![tests](https://github.com/mangbo-min/NLZ-Natural-Language-Zip/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/mangbo-min/NLZ-Natural-Language-Zip/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python ≥ 3.11](https://img.shields.io/badge/python-%E2%89%A53.11-blue.svg)](pyproject.toml)
[![Stacks: 14](https://img.shields.io/badge/stacks-14-informational.svg)](#the-14-stacks)
[![Open in Codespaces](https://img.shields.io/badge/Codespaces-Open-blue?logo=github)](https://codespaces.new/mangbo-min/NLZ-Natural-Language-Zip)

**A ~12-line controlled-NL spec becomes a complete CRUD app — deterministically.**

NLZ parses a tiny spec, expands checked-in templates, runs the target stack's real
toolchain as a gate, and writes the app only if every gate passes. Every generated line
is traceable to the spec line that caused it.

It is not a general-purpose AI code generator. It is a controlled, auditable generator
for CRUD-shaped applications, with 11 backends that really build and test on this machine.

## Why NLZ

- **Deterministic.** Same spec + same decisions + same locked templates, built from the
  same directory → byte-identical output. Two builds of the todo example produced 9/9
  identical files. The expander reads no clock, no randomness, no environment.
- **Auditable.** `map.json` records `generated line ← template file:line ← spec line` for
  every line. `nlz audit` re-hashes each output file and reports 100% coverage.
- **Fail-closed.** Expansion writes to a staging directory. Any failing gate deletes the
  staging tree; the target path never appears.
- **Multi-stack.** The same spec shape compiles to Python/FastAPI, Python/Flask, Node,
  TypeScript, Rust, Go, Java, .NET, C, C++ or a canvas app (`ts/canvas` uses slots, not entities).

## Quickstart

NLZ is not on PyPI yet. Install from git:

```bash
# templates ship inside the wheel
uv tool install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip
# or
pipx install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip
```

Save this as `spec.nlz` (the 12-statement todo example):

```text
# a todo service: one entity, one rule, six acceptance tests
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

and this as `decisions.json`:

```json
{ "路由": "/todos" }
```

Then, in that same empty directory:

No local install? Use the **Codespaces** badge above, then run:
`python -m nlz build examples/todo.nlz -o out --decisions examples/decisions.json`.

```bash
nlz --version
nlz lock
nlz build spec.nlz -o app --decisions decisions.json
nlz audit --out app
```

Expected output (paths shortened to `<abs>`; CLI messages are Chinese in v0.3.0):

```text
$ nlz lock
ok: 已写入 <abs>/templates.lock（93 个模板文件）
$ nlz build spec.nlz -o app --decisions decisions.json
ok: 已生成 <abs>/app
  栈=py/fastapi/sqlite  实体=1  规则=1  测试=6  map=<abs>/app/map.json
$ nlz audit --out app
ok: 8 个文件 / 264 行，可追溯 264 行（100.0%），模板固定行 0
```

Run the generated app's own tests:

```bash
cd app && python -m pytest -q
# 6 passed
```

Run `nlz audit` before the app's tests: pytest caches count as unknown files.

In a checkout, use `python -m nlz ...`; `templates.lock` is committed. Outside a checkout,
run `nlz lock` once; `build` refuses without it (`E_LOCK`), and template edits need a relock.

> Generated apps need their own runtime deps: FastAPI
> `pip install fastapi uvicorn pytest httpx`; Flask `pip install flask pytest`;
> the other stacks need only their compiler/runtime.

## How it works

```text
spec.nlz ──parse──▶ Spec (8 statement kinds, every node keeps its line number)
                       │
  templates/*/meta.json ──slots──▶ questions ──▶ decisions.json
                       │
                       ▼
                    expand   pure substitution: slots, macros, fragments
                       │
                       ▼
                    staging/ ── gates: compile → test → lint (per stack) ──▶ out/ + map.json
                       │
                       └─ any gate fails ──▶ staging deleted; out/ never exists
```

Two properties separate this from "generate and hope":

1. `templates.lock` pins every template file by sha256; `build` verifies it before expanding.
2. `map.json` pins every output line to its origin, and `nlz explain` reads it back.

The spec has eight statement kinds: `包` (package), `栈` (stack), `用` (macro),
`实体` (entity), `路由` (route), `槽` (slot), `规则` (rule), `测试` (test).
Unknown syntax is rejected at the line where it occurs — there is no tolerant parsing.

## The 14 stacks

All rows were built and gated on the reference machine (Windows 10, Python 3.13).
Template counts are `wc -l templates/*/*.tpl`; product lines and times are from
`docs/COMPRESSION.md` §5. Times are machine-dependent.

| Stack | Template lines (`.tpl`) | Product lines | Build + gates |
| --- | ---: | ---: | ---: |
| `py/fastapi/sqlite` | 214 | 240 | 1.4s |
| `py/flask/sqlite` | 254 | 320 | 1.5s |
| `node/http/sqlite` | 420 | 499 | 1.01s |
| `ts/node` | 436 | 502 | 0.75s |
| `rust/std` | 852 | 919 | 1.91s |
| `go/net-http` | 527 | 607 | 1.47s (19.7s cold cache) |
| `java/httpserver` | 993 | 1054 | 1.13s |
| `dotnet/http` | 598 | 635 | 1.89s |
| `c/socket` | 2007 | 2052 | 2.57s |
| `cpp/socket` | 1332 | 1364 | 5.78s |
| `c/dll` | 1859 | 1904 | 1.88s |
| `cpp/dll` | 1267 | 1308 | 3.20s |
| `dotnet/classlib` | 546 | 584 | 2.93s |
| `ts/canvas` | 716 | 739 | 1.13s |
| **Total** | **12,021** | | |

The gates are real: compile/pytest/ruff (Python), `node --check`/`node --test` (Node),
`tsc` (TypeScript), `cargo test` (Rust), `go test`/`go vet`, `javac` + self-test,
`dotnet build` + self-test, and `gcc`/`g++` compile + self-test.

Each stack has an acceptance script; `bash scripts/accept_stacks.sh` runs all of them.
On this machine it passed **16/16** suites (14 stacks plus multi-entity and fragment cases).

## Compression, honestly

For the todo example, 12 statement lines produce ~240 lines of source/config — **20.0×**
by line count at the recorded measurement (`docs/COMPRESSION.md`). It excludes `map.json`
and `manifest.json`; the audit below reports 264 lines including them.

Template investment is 12,021 lines across 14 stacks; per-stack break-even is `T/(P−S)`
apps of the same shape — about **one app** here. That total is the whole 11-stack template investment.

## What the local model does (and does not)

NLZ works with no model at all: `decisions.json` can be written by hand.
When a local 0.8B model fills slots, its entire job is one of two things:

- choose a letter for a choice slot (`A`, `B`, `C`, …);
- write a function body for a fragment slot: at most 4 lines, allow-listed names only.

It does not write routes, models, tests, or project files. On the todo example, about
2% of output lines carry a slot decision; the rest is fixed by the spec structure and
the templates.

Measured on held-out fragment tasks (12 tasks, greedy, temperature 0):

| Model | Fragment pass@1 |
| --- | ---: |
| `qwen3.5-wsp:0.8b` baseline | 2/12 (16.7%) |
| `nlz-frag:v1` tuned | 9/12 (75.0%) |

Letter-choice slots were measured on only 3 real delegated slots (with a separate
`nlz-slot:v2` tag); n=3 is not an accuracy claim.

The tuned model keeps the same weights; only the SYSTEM prompt and 4 few-shot examples
changed. Read 9/12 as a fragment result, not a code-generation score; the 3 remaining
failures were logic errors, and 12 tasks are too few for a confidence interval.

## Traceability

Every generated line points back to its origin:

```text
$ nlz explain src/routes.py:19 --out app
src/routes.py:19 ← 模板 routes.py.tpl:19 ← 说明书第 7 行：规则 title为空 -> 400 "标题不能为空"
```

The chain is: generated line ← template file:line ← spec line (plus the slot decision,
when the line carries one). CLI text is Chinese today; the arrow chain is the stable part.

`nlz audit` also catches edits that keep line counts, because `map.json` stores a utf-8
sha256 per file. It rejects unknown files and hand-edited output:

```text
8 个文件 / 264 行，可追溯 264 行（100.0%），模板固定行 0
```

"Template-fixed lines = 0" means even boilerplate lines have an owner — there are no
"source unknown" lines.

## Honest limits

- **Rules have one shape:** `str field empty -> 4xx "message"`. No ranges, combinations,
  cross-field checks, or business logic.
- **CRUD-shaped apps only:** no auth, pagination, joins, migrations, background jobs, or
  non-CRUD UI.
- **No general synthesis.** If the templates do not cover a feature, NLZ does not invent
  it; write a fragment (one slot, ≤4 lines, single-entity Python stack) or extend a template.
- **Tests assert status codes only.** Response bodies are not checked.
- **Per-stack toolchains required.** Gates run the local compiler/test/lint; no containers,
  no network. Go/Java/.NET/C/C++ toolchains live under `D:/tools` on the reference machine.
- **Template maintenance is real.** Adding a stack means writing `meta.json` + templates and
  making its gates pass; a template edit needs a relock.
- **Gates are the truth ceiling.** Passing compile/pytest/tsc means "does not crash and
  matches the stated cases", not "satisfies the user".
- **Determinism is verified on one machine.** Cross-platform byte-identical output and
  different toolchain versions are not tested.
- **No PyPI release yet**; install from git. CLI text is Chinese in v0.3.0; error codes
  (`E_LOCK`, `E_SLOT`, `E_GATE`, …) are stable.

## Comparison

This is a category comparison, not a benchmark.

| | Prompt-to-code (Copilot, Cursor, v0) | OpenAPI generator | NLZ |
| --- | --- | --- | --- |
| Input | free-form prompt | OpenAPI document | ~12-line controlled spec |
| Output | plausible app code | API stubs/models; handlers still yours | working CRUD app + tests |
| Determinism | not promised; output varies | stable for generated layers; byte-identity not promised | yes; byte-identical builds |
| Gates | not part of generation | usually not run | real compile/test/lint; fail = no output |
| Provenance | diff/commit level | template-level | every line → spec line |
| Scope | broad | API surface | CRUD-shaped apps only |

NLZ trades breadth for determinism and auditability: wrong for "build me anything", right
when the shape repeats, the stack varies, and someone asks where a line came from.

## Docs

- [Manual (Chinese)](docs/MANUAL.md) · GUI: `nlz gui` (local web workbench, screenshot in the manual).
- [Three products](docs/THREE-PRODUCTS.md) — program zip (`nlz-archive`), compiler (`nlz`), tools (MCP/DSH).
- [FAQ (English)](docs/FAQ.en.md) — "isn't this just templating?", security, stacks, limits.
- [常见问题（中文）](docs/FAQ.md)
- [Grammar reference (English)](docs/GRAMMAR.en.md) · [完整中文语法](docs/GRAMMAR.md) — all eight statements, with real error messages.
- [Accuracy benchmarks](docs/ACCURACY.md) — determinism, gates, traceability, rejection,
  model probes, scaling.
- [Compression measurements](docs/COMPRESSION.md) — ratios, marginal cost, per-stack table.
- [Detailed comparison (Chinese)](docs/COMPARISON.md) — per-axis, with evidence levels.
- [Template authoring](docs/TEMPLATE-AUTHORING.md) — add a stack and pass its gates.
- [Local model filler](docs/MODEL-FILLER.md) — the "one letter" contract.
- [Fragment tuning](docs/FRAGMENT-TUNING.md) — the 2/12 → 9/12 held-out experiment.
- [DSH plugin](docs/DSH-PLUGIN.md) — `nlz_check` / `nlz_build` / `nlz_tasks` / `nlz_explain`.

## License

MIT — see [LICENSE](LICENSE). Generated output is yours; the template-lock watermark marks
provenance and does not restrict use.

[中文 README](README.md)
