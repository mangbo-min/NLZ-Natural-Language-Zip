# Contributing

Thanks for taking a look. NLZ is deliberately small and strict; the rules below are what keep
it honest.

## What we accept

- **New stacks** (templates + example spec + acceptance script) — the biggest win. See
  [`docs/TEMPLATE-AUTHORING.md`](docs/TEMPLATE-AUTHORING.md). Only MIT/BSD/Apache-2.0 sources,
  and record third-party code in `templates/<stack>/NOTICE.md`.
- **Bug reports with a reproducer**: the spec text, the exact command, the output.
- **Docs fixes** where the docs disagree with the code.
- **Not accepted**: "make it generate anything" changes that break the deterministic,
  gate-passing contract; features that need network access inside a gate; templates that
  cannot be gated on a dev machine.

## Dev setup

```bash
python -m pip install -e ".[dev]"   # or: pip install fastapi uvicorn pytest httpx flask ruff
python -m pytest -q                  # 258 tests, ~90s
bash scripts/accept_stacks.sh        # per-stack end-to-end acceptance
```

Stack-specific toolchains (Go/JDK/MinGW/.NET) are documented in
[`docs/TEMPLATE-AUTHORING.md`](docs/TEMPLATE-AUTHORING.md) §7. Tests skip stacks whose
toolchain is missing instead of failing.

## Non-negotiables

1. **Determinism**: same spec + same decisions + same templates ⇒ byte-identical output.
   No timestamps, randomness, environment sniffing, or model calls inside `build`.
2. **Fail closed**: gate failure must delete staging and leave the target absent.
3. **Traceability**: every generated line needs a provenance entry in `map.json`
   (`nlz audit` must stay at 100%).
4. **No fake success**: if you cannot run it, say so; do not loosen a gate to make CI green.
5. **Template lock**: after editing anything under `templates/`, run `python -m nlz lock`
   and commit `templates.lock` together with the template change.

## Pull request checklist

- [ ] `python -m pytest -q` passes
- [ ] `bash scripts/accept_stacks.sh` passes (or says which stack is skipped and why)
- [ ] new stack: `scripts/accept_<stack>.sh` exists and is referenced in the docs
- [ ] docs updated where the behavior changed (`docs/GRAMMAR.md`, `README.md`, `docs/ACCURACY.md`)
- [ ] no credentials, machine-local paths, or `.tmp/` artifacts in the diff
