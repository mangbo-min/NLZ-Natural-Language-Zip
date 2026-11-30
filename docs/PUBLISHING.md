# 发布到 PyPI（Trusted Publishing，不需要存 token）

> 仓库已经包含 `.github/workflows/publish.yml`；你只需要在 PyPI 侧点一次「信任这个仓库」。

## 一次性配置（约 3 分钟，只有你能做）

1. 登录 PyPI → **Your projects** → **Publishing** → **Add a new pending publisher**
   （若项目已存在：项目页 → **Publishing** → Add publisher）。
2. 填：

   | 字段 | 值 |
   | --- | --- |
   | PyPI Project Name | `nlz` |
   | Owner | `mangbo-min` |
   | Repository name | `NLZ-Natural-Language-Zip` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

3. 保存。之后 **不需要** 在 GitHub 里加 `PYPI_TOKEN`。

## 发版流程

```bash
# 1) 改版本号（pyproject.toml 的 version）
# 2) 跑一遍本地验证
python -m pytest -q                 # 258 passed
bash scripts/accept_stacks.sh       # 16 套验收

# 3) 打 tag 并推送（tag 必须 v 开头，workflow 只认 v*）
git tag v0.3.0
git push origin main --tags
```

- GitHub Actions：`build` job 先构建 wheel/sdist，并检查 wheel 内模板数量 > 50；
  `publish` job 通过 OIDC 发布到 PyPI（environment `pypi`）。
- 发布后验证：

```bash
pipx install nlz==0.3.0
nlz --help
```

## 如果还没有配置 Trusted Publisher

workflow 会在 `publish` 步骤失败（`invalid-publisher`）。这时先完成上面第 1 步，
然后在 Actions 里 **Re-run failed jobs**，不需要重新打 tag。

## 版本策略

- `0.x` 期间允许破坏性变更；`nlz` 的 **错误码（E_*）**与 **说明书八条语句** 尽量稳定。
- 每次发版在 `CHANGELOG.md` 写清楚：新增栈、语言变化、破坏性变更。
