# readings：路由写死，错误语言交给 filler

- 实体 `读数`：`id:int, 设备:str, 温度:float`
- 规则：`设备为空 -> 400 "设备不能为空"`
- 用例：创建 201 / 空设备 400 / 列表 200 / 不存在 404
- 槽：`路由 = /items`（写死）、`错误语言 = ?`（委托）

`readings.decisions.json` 用字母 `B` 选了 `en`，产物里 `NOT_FOUND = "not found"`。

```bash
python -m nlz check examples/handoff/readings/readings.nlz
python -m nlz slots examples/handoff/readings/readings.nlz
python -m nlz build examples/handoff/readings/readings.nlz -o .tmp/handoff-readings \
  --decisions examples/handoff/readings/readings.decisions.json
```

注意：`温度` 没有默认值，`POST` 400 用例必须同时带 `温度=21.5`；
少了它 Pydantic 会先返回 422，规则根本不会执行。
