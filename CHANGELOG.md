# Changelog

All notable changes to this project. Format loosely follows Keep a Changelog; versions follow
`0.x` until the spec language stabilizes.

## [0.4.0] - 2026-12-01

### Removed

- **Program zip (`nlz-archive`) removed.** `pack` / `unpack` / `verify` / `info` and
  `tests/test_archive.py` are gone; the `nlz-archive` console script is no longer installed.
  Reason, measured on the same todo product: the NLZ package was **7,385 B** while `zip -9`
  of the same output was **7,231 B** — no size advantage — and the format only applies to
  programs the templates can rebuild. Byte compression of real trees is bounded by zip:
  OpenCV source 4.39×, full worktree 1.84×. `templates.lock` stays, because it makes builds
  reproducible and has nothing to do with packaging.

### Changed

- Positioning: NLZ is **not** a compressor. The published metrics are now "generation rate
  (spec → product)" and "expansion rate (small-model output → product)"; the docs state
  explicitly that NLZ loses to zip on bytes.
- `docs/THREE-PRODUCTS.md` → `docs/PRODUCTS.md` (two products: compiler and tools); the
  program-zip chapter is replaced by an honest "why it was removed" section.

## [0.3.0] - 2026-11-30

### Added

- **Template management (`nlz templates`)**: `list`, `new` scaffold, `verify` (lock drift),
  `fingerprint`, `dups` (cross-stack shingle similarity + identical files), `install` from git.
  The contract is documented in `docs/TEMPLATE-SPEC.md`.
- **Local web workbench (`nlz gui`)**: zero-dependency stdlib server bound to 127.0.0.1, edit
  spec/decisions and run `check/slots/lock/build/audit/explain` from the browser.
- **Learning manual (`docs/MANUAL.md`)**: 10-minute walkthrough, slots, multi-entity, audit,
  program zip, client-side template distribution, GUI, troubleshooting.
- **Program zip (`nlz-archive`)**: `pack` / `unpack` / `verify` / `info`; a `.nlzpkg`
  carries the spec, decisions, template lock (and optionally templates) and rebuilds the
  project byte-identically. todo: 498 B of intent → 6,939 B of code (13.9×).
- **14 stacks**, all gated on a real toolchain: `py/fastapi/sqlite`, `py/flask/sqlite`,
  `node/http/sqlite`, `ts/node`, `rust/std`, `go/net-http`, `java/httpserver`, `dotnet/http`,
  `c/socket`, `cpp/socket`, `c/dll`, `cpp/dll`, `dotnet/classlib`, `ts/canvas`.
- **Auditable provenance**: `map.json` records per-line template/spec provenance and a
  per-file SHA-256; `nlz audit` verifies bytes, and `nlz explain` answers "which spec line
  produced this line".
- **Fail-closed builds**: gates run in a staging directory; on failure the staging directory
  is deleted and the target never exists.
- **Template lock**: `templates.lock` hashes every template; `E_LOCK` on drift.
- **Slots and decisions**: choice slots (a letter) and fragment slots (≤4 lines) delegate to a
  human or a local 0.8B model; `nlz fill` fills decisions from files/model.
- **Language features**: multi-entity single app, macro binding (`用 crud-fa@1`), nested blocks,
  slot-based routes, multi-language `*_json` placeholders for non-Python stacks.
- **Packaging**: `pipx install git+https://…` / `uv tool install git+https://…`; the wheel ships
  the templates (`nlz/_templates/templates`), console entry point `nlz`.
- **Accuracy benchmark** (`scripts/accuracy.py`): determinism 7/7, traceability 7/7 (100%),
  rejection 16/16.
- **Promotion material**: English README, English grammar reference (`docs/GRAMMAR.en.md`),
  single-file landing page, launch posts, comparison page, terminal demo (`docs/demo.svg`),
  Codespaces devcontainer, GitHub Actions CI + PyPI trusted publishing.

### Changed

- Rules now reject leading-underscore and pydantic-reserved field names at parse time.
- Default values are parsed per type into literals (no raw code interpolation).
- 2xx `POST`/`PATCH`/`PUT` tests must carry required fields (fails at the spec line, not the gate).
- `PUT` supported by all 11 stacks.
- `templates.lock` ordering is platform-independent (relative POSIX path sort).

### Fixed

- Fragment whitelist bypass via `.format`/`.format_map`.
- `pytest-of-*` leftovers polluting products when the temp dir is not writable.
- Audit false negative on same-line-count tampering (now byte-level SHA-256).
- Crashes (tracebacks) on non-UTF-8 specs/decisions/products, missing output parents, and
  concurrent builds — all now report clean `E_*` errors.

## [0.2.0] - earlier

Multi-entity, macro references, fragment slots, `nlz audit`, template lock, ts/canvas stack.

## [0.1.0] - initial

Eight-statement spec, FastAPI + SQLite stack, deterministic expansion, gate + staging.
