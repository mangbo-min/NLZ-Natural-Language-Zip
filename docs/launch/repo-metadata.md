# GitHub 仓库元数据（直接抄）

## Description（About 栏，≤350 字符）

```text
Tiny controlled-NL spec → deterministic template expansion → real toolchain gates → auditable app. 11 stacks, 100% line traceability, fail-closed builds. MIT.
```

中文版（若想用中文 description）：

```text
受控自然语言说明书 → 确定性模板展开 → 真门禁 → 可逐行追溯的工程。11 个技术栈，失败不落盘。MIT。
```

## Topics（最多 20 个）

```text
code-generation  codegen  deterministic  reproducible-builds  auditability
template-engine  natural-language  dsl  fastapi  flask  nodejs  typescript  rust  golang
java  dotnet  cpp  developer-tools  cli  mit-license
```

## 设置命令（有 gh CLI + 登录时）

```bash
gh repo edit mangbo-min/NLZ-Natural-Language-Zip \
  --description "Tiny controlled-NL spec → deterministic template expansion → real toolchain gates → auditable app. 11 stacks, 100% line traceability, fail-closed builds. MIT." \
  --add-topic code-generation --add-topic codegen --add-topic deterministic \
  --add-topic reproducible-builds --add-topic auditability --add-topic template-engine \
  --add-topic natural-language --add-topic dsl --add-topic developer-tools
```

## GitHub Pages（落地页）

1. Settings → Pages → Source: **Deploy from a branch** → Branch: `main` / folder: **`/docs`** → Save。
2. 等 1–2 分钟，页面地址：`https://mangbo-min.github.io/NLZ-Natural-Language-Zip/`。
3. 把该地址填回 About 的 Website 栏（可选）。

## 建议的社交预览

- 用 `docs/demo.svg` 或 `docs/index.html` 首屏截图作为 Social preview（Settings → General → Social preview）。
- 不要用无关图片；预览里应出现「12 行 → 240 行 / 100% traceable」这类可验证的字样。

## 发布前检查

```bash
git status                     # 干净
python -m pytest -q            # 258 passed
bash scripts/accept_stacks.sh  # 13 套验收
python -m nlz audit --out .tmp/num-todo   # 100.0%
```
