# ledger：路由交给 filler

- 实体 `账目`：`id:int, 摘要:str, 金额:float`（`id` 被模板固定成自增主键，不进请求体）
- 规则：`摘要为空 -> 400 "摘要不能为空"`
- 用例：创建 201 / 空摘要 400 / 列表 200 / 不存在 404
- 槽：`路由 = ?`（委托）、`错误语言 = zh`（写死）

`ledger.decisions.json` 用选项字母 `C` 选了 `/items`。build 后 `map.json` 的
`slots.路由` 就是 `/items`，产物 `src/main.py` 里是 `ROUTE = "/items"`。

```bash
python -m nlz check examples/handoff/ledger/ledger.nlz
python -m nlz slots examples/handoff/ledger/ledger.nlz
python -m nlz build examples/handoff/ledger/ledger.nlz -o .tmp/handoff-ledger \
  --decisions examples/handoff/ledger/ledger.decisions.json
```

`check` 实测输出：`包=ledger 实体=1 规则=1 测试=4 槽=2（委托 1）`。
