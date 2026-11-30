# Security policy

## What NLZ executes

NLZ is a **build-time code generator**. By design:

- Template files under `templates/` become part of generated code, and gate commands declared
  in `templates/<stack>/meta.json` are executed during `nlz build`.
- A template lock (`templates.lock`) makes accidental drift visible, but it is a **content
  hash, not a signature**. Treat template directories from untrusted sources as executable code.
- Fragment slots run through a validator (line limit, banned AST nodes, symbol whitelist), but
  generated output is still code: review fragments like you would review a PR.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting:
**Security → Advisories → Report a vulnerability** on
`https://github.com/mangbo-min/NLZ-Natural-Language-Zip`.

Do not open a public issue for an exploitable finding. Include:

- affected version / commit,
- a minimal spec + decision file (or template) that reproduces it,
- the exact command and observed behavior,
- whether it can write outside the output directory or execute beyond the gated build.

We aim to acknowledge within 7 days. There is no bug bounty.

## Supported versions

Only the latest published release (currently `0.3.x`) receives security fixes.
