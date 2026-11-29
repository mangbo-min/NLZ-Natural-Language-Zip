# NLZ tools

把 NLZ（Natural Language Zip）的命令行能力挂进 DSH 会话，不用手动敲 `python -m nlz`。

## 提供的工具

| 工具 | 作用 |
| --- | --- |
| `nlz_check` | 解析一份 `.nlz` 说明书，返回包/栈/实体/规则/测试/槽位摘要 |
| `nlz_build` | 展开 + 过门禁 + 落盘；门禁失败时返回分层摘要，目标目录不会出现 |
| `nlz_tasks` | 输出结构化任务包（schema / evidence / questions / expected_format） |
| `nlz_explain` | 查某行生成代码的来源：模板行 + 说明书行 + 槽位决策 |

## 用法

```text
nlz_check  {file: "examples/todo.nlz"}
nlz_build  {file: "examples/todo.nlz", out: ".tmp/out", decisions: "examples/decisions.json"}
nlz_tasks  {file: "examples/todo.nlz"}
nlz_explain {target: "src/routes.py:12", out: ".tmp/out"}
```

`cwd` 默认是插件所在仓库（`host.js` 往上两级），也可以用环境变量 `NLZ_REPO` 覆盖；
Python 解释器默认 `python`，可用 `NLZ_PYTHON` 覆盖。

## 限制

- 只做调用转发与结果整形；解析、展开、门禁、追溯全部在 NLZ 仓库里实现。
- 不缓存、不重试：失败就是失败，错误摘要原样返回（门禁是唯一裁判）。
- 本插件是 Host-only（没有 Client UI），因此不需要浏览器端资源。
