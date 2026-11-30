# FAQ

Short answers to the questions that come up in reviews, Hacker News threads and issues.
Every claim below is checkable with a command in this repository.

## Is this just templating / a code generator with extra steps?

It is a code generator — deliberately. The difference is what is *guaranteed*:

- input is a **controlled language** (8 statements, no expressive freedom), not free text or a
  general-purpose config;
- output is **deterministic**: same spec + same decisions + same templates ⇒ byte-identical files;
- output is **gated**: the generated project is compiled, tested and linted in a staging
  directory; if any gate fails, the staging directory is deleted and the target never exists;
- every generated line is **traceable** to a spec line (`map.json`, verified by `nlz audit`,
  100% on all examples).

A plain template engine gives you (1)+(2) but not (3)+(4). That is the whole point.

## How is it different from OpenAPI Generator or `create-*` scaffolding?

| | OpenAPI Generator | NLZ |
| --- | --- | --- |
| Input | OpenAPI document (verbose, schema-first) | ~12-line controlled spec |
| Output checked by real toolchain | Usually not | Always: compile + tests + lint before writing |
| Line-level provenance | No | Yes (`nlz explain src/routes.py:19`) |
| Same spec across 14 stacks | No | Yes |
| Ecosystem / maturity | Huge | Young, CRUD-shaped |

OpenAPI is the right tool when you already have a schema contract; NLZ is for "I want to
describe a small service and know the generated code passed its own tests".

## Why not just ask an LLM to write the app?

Because the properties above are not what LLMs are good at: reproducibility, gate-passing, and
line-level provenance. NLZ uses a local model only where the decision is small and checkable —
a slot value (one letter) or a ≤4-line validation fragment. Measured on 12 held-out fragment
tasks: baseline 0.8B passes 2/12, the tuned 0.8B 9/12. The rest of the app is template output.

If you want exploratory, one-off code, a general coding assistant is the better tool. NLZ is
for the boring-but-repeated CRUD service you have to build, review and audit.

## Can I use this in a real project?

Only if the project matches the shape:

- CRUD resources with flat fields (`int/str/bool/float`) and at most one "field is empty → 4xx"
  rule per resource;
- no relations, pagination, auth, file upload, background jobs (not expressible today);
- you accept generated code as a scaffold (fragments can add ≤4 lines of extra validation).

For anything outside that, write it by hand or use your assistant — NLZ will not secretly
stretch to cover it.

## Is the generated code readable and editable?

Yes: it is ordinary FastAPI/Flask/Express/TypeScript/Rust/Go/Java/C#/C/C++ code with a watermark
comment and a `map.json` next to it. But re-running `nlz build` overwrites the output directory;
don't patch generated files in place. Options:

1. model the change in the spec/template (preferred);
2. put validation in a `槽 校验片段 = ?` fragment (≤4 lines, whitelisted symbols);
3. copy the output and take over maintenance (you lose regeneration, keep the tests).

## What about security?

- Templates are code: `nlz build` executes the gate commands declared in `templates/*/meta.json`
  and embeds template files into output. Treat untrusted template directories as executable code.
- `templates.lock` is a content hash, not a signature: it detects drift, not a malicious author.
- Fragment slots are validated (line budget, banned AST nodes, symbol whitelist), but fragments
  are still code in your app.
- The build itself performs no network calls; there is no model call inside `build`.

See [SECURITY.md](../SECURITY.md).

## Why so many stacks? Isn't that a maintenance burden?

It is. The realistic math: one stack's templates are 253–2007 lines, and a spec that produces
~240 lines saves ~228 lines of hand-written code per app. So a stack pays for itself after about
one app of that shape; the whole tool (engine + 14 stacks ≈ 15.3k lines) after ~50 typical apps,
or one big app (a 120-entity spec generates ~10.6k lines).

If you only ever ship Python, install only Python — the other templates cost you nothing at
build time, only in repository maintenance (which is why they are covered by CI).

## Do I need all the toolchains?

No. A stack only needs its own toolchain:

| Stack | Needs |
| --- | --- |
| `py/fastapi/sqlite`, `py/flask/sqlite` | Python + fastapi/flask + pytest (+ ruff for the lint gate) |
| `node/http/sqlite`, `ts/node`, `ts/canvas` | Node ≥ 22.5 (for `node:sqlite`) / TypeScript `tsc` |
| `rust/std` | `cargo` (no crates) |
| `go/net-http` | Go ≥ 1.21 |
| `java/httpserver` | JDK ≥ 17 |
| `dotnet/http` | .NET SDK 8 |
| `c/socket`, `cpp/socket` | MinGW gcc/g++ (Windows; WinSock2) |
| `c/dll`, `cpp/dll` | MinGW gcc/g++ (Windows; exports `nlz_handle`, host loads it) |
| `dotnet/classlib` | .NET SDK 8 (library `Api.Handle` + console host) |

CI runs on Windows with Python/Node/JDK/.NET/Go/Rust and skips stacks whose toolchain is absent.

## Is it really deterministic?

The benchmark rebuilds 7 example specs twice and compares every byte: 7/7 identical
(`scripts/accuracy.py`). This is tested on one machine and one toolchain set — **cross-platform
determinism is not tested**, and gate output (pytest/tsc) can differ across versions. Determinism
is a property of the expansion step, not of your compiler.

## Can it work with a different model / bigger model?

The model only fills slots, so any model that can answer "pick a letter" or "write ≤4 lines"
works. Bigger models are not obviously better here: the tuned 0.8B beat the baseline because it
stopped rambling, not because it knew more. The model is also optional — you can always write
`decisions.json` by hand.

## Is there a license trap on generated code?

No. NLZ is MIT; generated output is yours. The `模板锁 <sha256>` watermark only records which
template version produced the file; it does not restrict use or require attribution.

## What is missing / what's next?

Known gaps, in rough priority:

1. **Per-entity fragment slots in multi-entity apps** (currently single-entity only);
2. **Escape / patch statements** for logic the language cannot express (today: write it by hand);
3. More stacks and more rules (numbers, enums, cross-field) — only with real gates;
4. PyPI publishing (workflow is ready; trusted publisher needs one-time configuration);
5. Cross-platform determinism matrix in CI.

## Where can I see it run without installing anything?

- `docs/demo.svg` — a real transcript rendered as an animated terminal;
- **Codespaces**: the badge in the README opens a browser devcontainer with everything installed;
- or just: `pipx install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip`, then follow
  the quickstart.
