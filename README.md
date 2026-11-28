# NLZ v3

一句话：**受控自然语言说明书 → 确定性展开成完整工程 → 门禁裁决 → 失败不落盘**。
说明书里只写确定的（实体、字段、规则、验收用例），不确定的参数写成 `槽 = ?` 交给决策文件；
`templates.lock` 保证可复现，`map.json` 保证每一行生成代码都能追回说明书行号。

## 数据流

```text
todo.nlz ──parse──▶ Spec（六条语句，每个节点带说明书行号）
                      │
  templates/*/meta.json ──slots──▶ 题面 JSON ──人 / filler──▶ decisions.json
                      ▼
                   expand（模板 + 决策，逐行记录来源；不读时间/随机/环境）
                      ▼
                   gate（compile → pytest → ruff，第一条失败即停）
                      ▼
        staging 目录 ──通过──▶ out/ + map.json
                      └─失败──▶ 连 staging 一起删掉，out/ 根本不存在
```

## 快速开始

```bash
# 0) 解析（不写盘）
python -m nlz check examples/todo.nlz

# 1) 锁模板（模板一改就要重锁，否则 build 报 E_LOCK）
python -m nlz lock

# 2) 看槽位题面：delegated=true 的槽必须有决策
python -m nlz slots examples/todo.nlz

# 3) 展开 + 门禁 + 落盘；-o 必须落在当前目录内且不能已存在
python -m nlz build examples/todo.nlz -o out --decisions examples/decisions.json

# 4) 产物是一份能独立跑的工程
cd out && python -m pytest -q && cd ..

# 5) 追溯：这行代码来自说明书哪一行
python -m nlz explain src/main.py:1 --out out

# 6) 片段槽：模型写一段函数体，门禁裁决对错
python -m nlz build examples/fragment.nlz -o out-frag --decisions examples/fragment.decisions.json
```

起服务后，四个状态码（实测 `examples/todo.nlz` + `examples/decisions.json`）：

```bash
cd out && python -m uvicorn src.main:app --port 8792   # 另开一个终端
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H 'Content-Type: application/json' \
  -d '{"title":"买菜"}' http://127.0.0.1:8792/todos                         # 201
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8792/todos       # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8792/todos/999   # 404
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H 'Content-Type: application/json' \
  -d '{"title":""}' http://127.0.0.1:8792/todos                             # 400
```

## 三条硬保证

1. **可复现**：模板内容被 `templates.lock` 的 sha256 锁住，`build` 前强制校验；
   展开是纯替换，同输入逐字节同输出（`tests/test_build.py` 断言两次 build 完全一致）。
2. **可追溯**：`map.json` 给每行生成代码记下「模板文件:行 + 说明书行 + 槽位决策」，
   `nlz explain <文件>:<行> --out <产物>` 直接回答来源；说明书行号从第一版起就没丢。
3. **失败不落盘**：先渲染到 `staging`，门禁全过才 `rename` 到目标；任何一层失败都删掉
   staging，目标路径不会出现（`E_GATE` 里保留编译器/测试的尾部输出）。

## 目录结构

```text
src/nlz/            parse 六条语句 · expand 槽位/占位符 · write 唯一写入口 · gate 门禁
                    lock 模板锁 · slots 决策协议 · mapfile explain · __main__ CLI
templates/
  py-fastapi/       meta.json + 5 个 .tpl（FastAPI + sqlite + pytest，门禁 compile/pytest/ruff）
  ts-canvas/        meta.json + 模板（ts/canvas，门禁 tsc type/build + node --test）
examples/
  todo.nlz          最小可 build 样例（一个 ? 槽 + decisions.json）
  fragment.nlz      片段槽样例：模型写一段校验函数体，由门禁裁决
  tetris.nlz        ts/canvas 样例（无实体，只有槽）
  handoff/          三个交接样例：说明书 → nlz slots 题面 → decisions → build 产物
docs/GRAMMAR.md     六条语句完整参考（与 parse.py 行为逐条对齐）
docs/MODEL-FILLER.md  小模型只回选项字母的 filler 用法
tests/              仓库测试（parse/build/lock/slots/map/examples/ts 栈）
scripts/            accept.sh、accept_tetris.sh、fill_with_model.py
templates.lock      模板哈希锁
```

## 当前限制

- **单实体**：第二个 `实体` 直接报错；多实体未实现。
- **规则只有一种**：`规则 <str 字段>为空 -> 4xx "消息"`；没有范围/组合/跨字段校验。
- **规则必须有测试兜住**：同状态码、请求体带该字段，否则 `check` 失败。
- **槽值必须在模板选项里**：例如 `py-fastapi` 的路由只能 `/tasks`、`/todos`、`/items`；
  写 `?` 就必须有 decisions，否则 `E_SLOT` 且不落盘。
- **`id` 被模板固定**：`py-fastapi` 把它当自增主键，不进请求体；字段类型只有 int/str/bool/float。
- **测试只断言状态码**：不校验响应体；状态码只收 2xx/4xx/5xx；无多行语句、无转义序列、半角标点。
- **片段槽只有一处**：`py-fastapi` 只在 `_check` 里留坑；片段不得是 `def`/`class`/`import`，最多 4 行，符号表锁在 `payload/str/len/HTTPException`，语义对错由门禁裁决。
- **栈**：`py/fastapi/sqlite`（`templates/py-fastapi`）与 `ts/canvas`
  （`templates/ts-canvas`，示例 `examples/tetris.nlz`，需要 PATH 上有 `tsc`/`node`）。
- **门禁是本机的**：compile/pytest/ruff（或 tsc/node），没有容器化或远程执行。

## 与 0007 的关系

0007 是已验证的实验原型，0008 是重写；源映射和模板锁这两笔「血债」从 0008 第一版起就是内建的。
