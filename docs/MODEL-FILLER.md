# 小模型 filler：只让模型回一个字母

`scripts/fill_with_model.py` 是 NLZ v3 管线里**唯一**把模型放进来的地方。模型的全部工作：
读一段题面，回一个大写字母。它不写代码、不写 JSON、不猜默认值。

```
说明书 ──(python -m nlz slots)──> slots.json
                                      │
                                      ▼
                         scripts/fill_with_model.py ──(ollama /api/chat)──> decisions.json
                                      │
                                      ▼
                        python -m nlz build <说明书> -o out --decisions decisions.json
```

## 用法

```bash
# 1. 题面（纯确定性，不调模型）
python -m nlz slots examples/todo.nlz > slots.json

# 2. 让模型每题回一个字母
python scripts/fill_with_model.py slots.json -o decisions.json

# 3. 展开 + 门禁 + 落盘
python -m nlz lock
python -m nlz build examples/todo.nlz -o out --decisions decisions.json
```

参数：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `-o, --out` | 必填 | 写出的 `decisions.json` |
| `--url` | `http://127.0.0.1:11434` | ollama 地址，实际请求 `<url>/api/chat` |
| `--model` | `qwen3.5-wsp:0.8b` | 模型名，可用 `ollama list` 查 |
| `--timeout` | `30` | 单次请求超时（秒） |

真实一次运行（本机 ollama，`qwen3.5-wsp:0.8b`）：

```text
$ python -m nlz slots examples/todo.nlz > slots.json
$ python scripts/fill_with_model.py slots.json -o decisions.json
路由 → A → /tasks
ok: 已写入 decisions.json（1 个槽位）

$ cat decisions.json
{
  "路由": "/tasks"
}
```

`decisions.json` 是 `{"槽位": "值"}`，写的是**选项的 value**，不是字母
（`slots.resolve` 两者都认，但值更可读，也和各示例保持一致）。

## 输入契约

输入就是 `nlz slots` 的产物，顶层 `package / stack / source / requests`；
每个 request 形如：

```json
{
  "slot": "路由",
  "question": "接口路由前缀用哪个？",
  "delegated": true,
  "default": "/tasks",
  "options": [
    { "letter": "A", "value": "/tasks", "label": "任务（/tasks）", "when": "实体是任务/待办" }
  ]
}
```

**只处理 `delegated: true` 的槽位。** `delegated: false` 的槽位说明说明书里已经钉死
（`槽 错误语言 = zh`），或者模板给了默认值——这部分由确定性规则决定，模型不该经手，
所以既不提问，也不写进 `decisions.json`。这是「模型只做决策、不做覆盖」的边界。

## 请求形态与 `think=false` 的坑

每次提问发的是这一坨（字段不可省）：

```json
{
  "model": "qwen3.5-wsp:0.8b",
  "messages": [{ "role": "user", "content": "问题：…\n选项：\n  A. 值=/tasks  说明=…\n…" }],
  "stream": false,
  "think": false,
  "options": { "temperature": 0 }
}
```

几个必须点名的坑：

- **`think: false` 必须显式传，且在顶层**（不在 `options` 里）。thinking 模型
  （`qwen3.5-wsp`、`deepseek-r1` 这类）默认把推理过程塞进 `message.reasoning`，
  `message.content` 是空字符串。不传 `think: false` 就会拿到空 content，脚本报
  `E_SLOT: 模型回答为空`——很容易被误当成「模型不会做题」。
- **不传 `system` 消息**。模型镜像里已经烘了自己的 SYSTEM 前缀，再塞一条 `system`
  会覆盖掉它，实测题面反而更容易答错。题面全部走 `user`。
- **`stream: false`**。否则 `/api/chat` 回的是逐行 JSON（NDJSON），解析不了。
- **`temperature: 0`**。这是「选一个」不是「创作」；固定采样也让复现时差异只来自模型本身。

## 解析规则：只接受单个大写字母

对每一题，`content.strip()` 后取**第一个字符**：

1. 必须是大写 `A`–`Z`；
2. 必须落在该槽位的选项字母集合里；
3. 否则报 `E_SLOT`，把原始回答和可选字母一起打出来，退出码 1，**不写 decisions**。

没有「默认取 A」、没有「猜一下最像的」、没有自动重试。允许与拒绝的例子：

| 模型原始回答 | 结果 |
| --- | --- |
| `B` | 接受 → `/todos` |
| ` B \n` | 接受（先 strip） |
| `B。` | 接受（首字符是 B，后续标点忽略） |
| `b` | 拒绝：不是大写字母 |
| `我觉得选 B` | 拒绝：首字符不是字母 |
| `Z`（选项只有 A/B） | 拒绝：越界 |
| ``（空） | 拒绝：并提示检查 `think=false` |

拒绝是**特性**不是缺陷：这样「模型决定了」和「模型没决定」在文件层面可以区分，
不会出现「其实没人管、但默认值悄悄生效」的假决策。

## 为什么只让它选字母

0007 的实测（同一台机器、同一批任务、同一个 0.8B 模型）：

| 让它做的事 | 结果 |
| --- | --- |
| 读题面 → 在选项里选一个（意图→选项映射） | **12/12** |
| 写整个文件（整份实现） | **0/9** |
| 把报错回灌给它再改 | 2 轮后仍 **0/9** |

结论：0.8B 的能力边界在「多选一」，不在「写对代码」。于是把自由度压到极限：

- 输出空间从「任意 Python 文本」缩到「一个字母」，错误面从「代码全错」变成
  「字母不对」，而后者是**确定性可检查**的（在不在集合里，一查便知）。
- 剩下的不确定性交给 `templates/` 和 `expand.py`：字母 → 值 → 模板变量，
  展开是纯函数。模型答对答错只影响选哪个分支，不影响产物结构。
- 「报错回灌修不好」这条决定了**不要做自愈循环**：0.8B 的自愈只会把同一个错误
  分布再采样一次，把「确定性失败」拖成「不确定的碰运气」。

## 失败时怎么办

脚本的失败一律走 stderr + 退出码 1，不打印裸 traceback：

| 错误码 | 含义 | 处理 |
| --- | --- | --- |
| `E_INPUT` | slots 文件读不到 / JSON 坏 / 缺 `requests` | 检查是不是 `nlz slots` 的原始输出 |
| `E_SLOT` | 回答空、非大写字母、越界 | **不重试**：回人工读题面自己选，或换更强的模型重跑；把原始回答记进交接评论 |
| `E_MODEL` | 连不上 / 超时 / HTTP 非 200 / 模型不存在 | `ollama serve`、`ollama list`、`ollama pull <模型>`；网络慢就加 `--timeout` |
| `E_WRITE` | 决策文件写不了 | 检查路径与权限 |

关键纪律：**失败不重试兜底。** 重试只会把「模型没决定」伪装成「模型决定了」。
正确动作是降级：`E_SLOT` → 人工（或高级模型）按同一份题面选一个字母写进
`decisions.json`，并在交接说明里注明「此项由人决定」。决策文件是谁写的，必须查得到。

## 测试

```bash
python -m pytest tests/test_filler.py -q
```

测试用 `http.server` 在后台线程起假 ollama（绑定 `127.0.0.1:0` 拿端口），
不依赖网络、不依赖真模型，覆盖：

- 正常单字母 → `decisions.json` 值正确、打印 `槽位 → 字母 → 值`；
- 请求体里 `think=false`、`stream=false`、`temperature=0`、没有 `system` 消息；
- 越界字母 / 非字母垃圾 / 小写字母 / 空回答 → 退出 1，`E_SLOT`，不落盘；
- `delegated=false` 的槽位不发请求（断言假服务器收到的请求数）；
- HTTP 500、不可达端口、超时 → 退出 1 且错误信息可读（无 traceback）；
- 直接吃 `python -m nlz slots examples/todo.nlz` 的真实产物（契约测试）。

## 片段槽不归它管

本脚本只处理 `type == choice` 的槽位（回字母）。`type == fragment` 的槽位要的是
一段函数体，走 `scripts/frag_dataset.py` / `scripts/frag_probe.py` 那条线（数据过滤 + 特调），
验收标准是 `nlz build` 的三道门禁。
