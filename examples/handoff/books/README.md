# books：两个槽全部写死，不经过 filler

- 实体 `图书`：`id:int, 书名:str, 作者:str, 在架:bool=true`
  （`在架` 有默认值，创建时可以不带）
- 规则：`书名为空 -> 400 "书名不能为空"`
- 用例：创建 201 / 空书名 400 / 列表 200 / PATCH 置空 400 / 删除不存在 404
- 槽：`路由 = /items`、`错误语言 = en`，都在说明书里定死，没有 `?`

```bash
python -m nlz check examples/handoff/books/books.nlz
python -m nlz slots examples/handoff/books/books.nlz   # 两个槽 delegated 都是 false
python -m nlz build examples/handoff/books/books.nlz -o .tmp/handoff-books \
  --decisions examples/handoff/books/books.decisions.json
```

两个坑（都实测过）：

1. 模板的 PATCH 复用同一个 `图书In` 模型，必填字段 `书名`、`作者` 都得带；
   只带 `书名=""` 会在 Pydantic 层先报 422，轮不到规则。所以 400 用例两个字段都写。
2. `错误语言 = en` 只影响模板写死的 404 文本（产物里 `NOT_FOUND = "not found"`）；
   规则消息始终是说明书里写的那串中文。
