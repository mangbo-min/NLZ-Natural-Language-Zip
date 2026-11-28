# 交接样例：说明书 → 题面 → 决策 → 产物

这条链要解决的问题：让写说明书的人只写**确定的**部分（实体、字段、规则、验收用例），
把**不确定的**参数写成 `槽 名字 = ?`，交给人类或小模型 filler 只回答一个选项字母，
最后 `build` 把两边合成一份可运行、可追溯的工程。

## 链路

```text
<名>.nlz                  ← 写：包/栈/实体/规则/测试；? 标记待决策
   │ python -m nlz slots <名>.nlz
   ▼
题面 JSON                 ← 每个槽位的 question/options；delegated=true 的就是 ? 槽
   │ 人看题面，或 scripts/fill_with_model.py 让 0.8B 模型只回字母
   ▼
<名>.decisions.json       ← {"槽位": "选项字母或值"}
   │ python -m nlz build <名>.nlz -o <产物目录> --decisions <名>.decisions.json
   ▼
产物目录（src/ tests/ … + map.json）← 门禁全过才落盘
```

## 三个样例

| 样例 | 实体 | 委托的槽 | decisions | 实测路由 |
| --- | --- | --- | --- | --- |
| [ledger](ledger/README.md)（记账本） | 账目 | `路由 = ?` | `{"路由": "C"}` → `/items` | `/items` |
| [books](books/README.md)（图书） | 图书 | 无（全部写死） | 路由 `/items`、错误语言 `en` | `/items` |
| [readings](readings/README.md)（读数） | 读数 | `错误语言 = ?` | `{"错误语言": "B"}` → `en` | `/items` |

三份说明书里的测试路径都写成模板默认路由 `/tasks`；build 时按实际路由前缀重写
（所以 books 的产物里出现的是 `/items`）。这是模板的既有行为，不是样例自己改的。

## 跑一遍

```bash
# 1. 解析（不写盘）
python -m nlz check examples/handoff/ledger/ledger.nlz

# 2. 看题面：delegated=true 的槽必须有人给决策
python -m nlz slots examples/handoff/ledger/ledger.nlz

# 3. 展开 + 门禁（失败不落盘）；产物放 .tmp，别污染仓库根
python -m nlz build examples/handoff/ledger/ledger.nlz -o .tmp/handoff-ledger \
  --decisions examples/handoff/ledger/ledger.decisions.json

# 4. 追溯一行
python -m nlz explain src/main.py:1 --out .tmp/handoff-ledger
```

三个样例同理，换成 `books` / `readings`。仓库测试见 `tests/test_examples.py`。

## 硬性约定

- `?` 没有决策 → `E_SLOT`，不落盘；决策里多出模板不认识的槽 → 也是 `E_SLOT`。
- 说明书里写死的槽值也必须落在模板声明选项里（`py-fastapi` 的路由只能 `/tasks`、`/todos`、`/items`）。
- 决策值可以写选项字母（filler 的产物）或选项值（人手写更直观）。
- 槽位可以整条不写：不写时用模板 `meta.json` 里的 default（例如不写 `槽 路由` 就是 `/tasks`）。
