# 准确性基准（NLZ）

> 这份文档只回答一个问题：**NLZ 现在准不准，准在哪、不准在哪。**
> 所有数字都能用本页命令原样复现；没有「看着像成功」的口径。

四条轴 + 模型侧两栏：

| 轴 | 问的问题 | 口径 | 结果 |
| --- | --- | --- | --- |
| 可复现 | 同一说明书 + 同一决策，产物是否逐字节相同？ | 7 套说明书各构建两遍，比对全部文件 sha256 | **7/7 一致** |
| 门禁 | 产物是否真跑过模板声明的每道门禁？ | `build` 返回 0（compile/test/lint 或 tsc/node） | **7/7 通过** |
| 溯源 | 产物每一行是否指回说明书？ | `nlz audit` 对 `map.json` 逐行数 | **7/7 = 100%**（252–736 行/套） |
| 拒错 | 坏输入是否被拒在正确位置？ | 11 个语法错比对行号+关键词，5 个语义错比对 code | **16/16** |
| 片段准确率 | 0.8B 写的校验片段能不能过门禁？ | held-out 12 题 pass@1 | 原始 **2/12**，特调 **9/12** |
| 字母槽（样本小） | 只回字母的选择准不准？ | 3 道真实委托槽，对照 examples 里的人工决策 | 原始 0/3，特调 1/3 |
| 体量 | 一份大说明书扛不扛得住？ | N 个实体真构建 + audit | **120 实体：844 行 → 10585 行，11.4s，100% 可追溯** |

环境：Windows 10（19045）+ Python 3.13 + FastAPI 栈；ollama 0.34.0，`OLLAMA_MODELS=D:/APP/OLO`。

---

## 1. 可复现（确定性）

```bash
python scripts/accuracy.py
```

脚本对 7 套说明书各构建两遍，比对**所有产物文件的 sha256**（跳过 `__pycache__`、`.pytest_cache`、`*.db` 这些门禁残留）：

| 说明书 | 产物文件数 | 两遍比对 | 两次构建耗时 |
| --- | --- | --- | --- |
| `examples/todo.nlz` | 9 | 逐字节一致 | 4.22s |
| `examples/shop.nlz` | 9 | 逐字节一致 | 3.61s |
| `examples/fragment.nlz` | 9 | 逐字节一致 | 3.54s |
| `examples/tetris.nlz` | 7 | 逐字节一致 | 2.68s |
| `examples/handoff/ledger/ledger.nlz` | 9 | 逐字节一致 | 3.40s |
| `examples/handoff/books/books.nlz` | 9 | 逐字节一致 | 3.24s |
| `examples/handoff/readings/readings.nlz` | 9 | 逐字节一致 | 3.31s |

单次构建 1.3–2.1s，其中大半是门禁（pytest/tsc）时间。

这条轴为什么重要：NLZ 的产物必须只由「说明书 + 决策 + 模板」决定。只要有一处隐藏输入
（时间戳、随机数、字典序、模型温度），确定性就破了，`map.json` 的溯源和 `templates.lock`
的模板锁也就失去意义。当前实现里没有任何时间戳/随机量——`manifest.json` 与水位线里的
`模板锁` 都是内容哈希。

## 2. 门禁（真跑，不是「声明有」）

`build` 内部按 `meta.json` 的 `gates` 顺序执行，任何一道失败就 `E_GATE`、删掉暂存目录、
目标目录**不会出现**。所以「构建返回 0」就等于「每一道门禁都真跑过且真通过」。

反例（同一套基准里现场制造）：

```
$ python -m nlz build .tmp/accuracy/neg/no-tests.nlz -o .tmp/accuracy/neg-out-gate
E_GATE: 生成物没通过门禁（未落盘）。
[test] test 层没通过（退出码 5）      # pytest 没收集到用例也算失败
```

产物目录 `neg-out-gate` 不存在——失败不落盘，不是「先写进去再报错」。

python 栈的门禁：`compile`（compileall）、`test`（pytest）、`lint`（ruff，
`--isolated --select E4,E7,E9,F`）。
ts 栈的门禁：`tsc --noEmit`、`tsc` 构建、`node --test tests/tetris.test.mjs`。

## 3. 溯源（事后可校验）

```bash
python -m nlz audit --out <产物目录> --sample 8
```

`audit` 拿 `map.json` 和磁盘上的真实产物对账：文件集合、每行行数、每一行指向的说明书行号是否存在。

| 说明书 | 可追溯行 / 总行 | 覆盖率 | 模板固定行 |
| --- | --- | --- | --- |
| todo | 264 / 264 | 100.0% | 0 |
| shop | 340 / 340 | 100.0% | 0 |
| fragment | 255 / 255 | 100.0% | 0 |
| tetris | 739 / 739 | 100.0% | 0 |
| handoff-ledger | 254 / 254 | 100.0% | 0 |
| handoff-books | 260 / 260 | 100.0% | 0 |
| handoff-readings | 254 / 254 | 100.0% | 0 |

「模板固定行 = 0」的意思是：连 `from __future__ import annotations` 这种纯模板行也有归属
（指向 `栈` 或所属 `实体` 行），没有「来源不明」的行。

audit 不只数行数：`map.json` 里每个文件还记了 **utf-8 字节的 sha256**，audit 会按字节重算。
所以「行数不变的内容篡改」（把 404 改成 200、把换行符换成 CRLF、加 BOM）都会被抓住；
`manifest.json` 的产物清单与 `map.json` 也必须一致，手改任一份都会 FAIL。
门禁生成的编译产物（ts 栈的 `dist/tetris.js`）在 `meta.json` 里声明为 `build_outputs`，
audit 单独报「编译器产物 1」，不算来源不明，也不参与逐行溯源。

**归因对不对，抽样人读**（`nlz explain`，节选 todo 产物）：

```
src/routes.py:19   ← 模板 routes.py.tpl:19 ← 说明书第 7 行：规则 title为空 -> 400 "标题不能为空"
src/models.py:11   ← 模板 models.py.tpl:11 ← 说明书第 4 行：实体 任务: id:int, title:str, done:bool=false
tests/test_api.py:24 ← 模板 test_api.py.tpl:19 ← 说明书第 9 行：测试 POST /tasks 带 title="" 期望 400
src/main.py:1      ← 模板 main.py.tpl:1    ← 说明书第 2 行：包 todo
```

规则生成的那行指回规则行、字段声明指回实体行、测试体指回测试行——**内容行**都指到了
产生它的那句话。结构行（`from __future__`、空行）指向所属语句块，这也是 `audit` 认的口径。

篡改检测（同一套基准里现场制造）：

```
$ printf '\n# tampered\n' >> <产物>/src/main.py
$ python -m nlz audit --out <产物>
FAIL: 8 个文件 / 242 行，可追溯 242 行（100.0%），模板固定行 0
  src/main.py 实际 18 行，map.json 记了 16 行（被手改过？）
```

## 4. 拒错（宁失败，不静默错）

坏说明书必须死在**写错的那一行**，坏模板/坏产物必须给**机器可读的 code**。

语法错（`nlz check`，11 例全部命中行号 + 关键词）：

| 输入 | 报错 |
| --- | --- |
| `实体 任务:` | `…:3: 实体至少要有一个字段` |
| `实体 任务: 标题:text` | `…:3: 字段 '标题' 的类型只认 int/str/bool/float，拿到 'text'` |
| `实体 任务: 标题:str, 标题:int` | `…:3: 字段 '标题' 重复` |
| `实体 任务: 标题` | `…:3: 字段 '标题' 缺少类型，应写成 名字:类型` |
| `规则 任务.不存在为空 -> 400 "x"` | `…:5: 规则引用了实体 '任务' 里不存在的字段 '不存在'` |
| `规则 任务.完成为空 -> 400 "x"` | `…:5: 规则只支持 str 字段的「为空」判断，'完成' 是 bool` |
| `路由 不存在 = /x` | `…:4: 路由 指向的实体 '不存在' 不存在（实体有：任务）` |
| `测试 任务 POST /todos 带 不存在=1 期望 201` | `…:7: 测试引用了实体 '任务' 里不存在的字段 '不存在'` |
| `测试 任务 POST /todos 带 完成=abc 期望 201` | `…:7: 测试里 完成='abc' 与字段类型 bool 不符` |
| 追加 `槽 错误语言 = en` | `…:9: 槽位 '错误语言' 重复` |
| 追加 `包 另一个` | `…:9: 包 只能写一次` |

语义错（5 例，全部 code + 不落盘）：

| 输入 | 输出 |
| --- | --- |
| `用 crud-fa@9`（模板声明 `@1`） | `E_MACRO: 宏不匹配：说明书写 crud-fa@9，模板声明 crud-fa@1` |
| 槽位决策写 `xx`（可选 zh/en） | `E_SLOT: 槽位 '错误语言' 的值 'xx' 不在选项里（可选：zh, en）` |
| 说明书没有测试 | `E_GATE: 生成物没通过门禁（未落盘）。[test] 退出码 5` |
| 改一个模板字节 | `E_LOCK: 模板与 templates.lock 不一致…py-fastapi/main.py.tpl 内容变了` |
| 手改产物一行 | `audit` 退出 1：`src/main.py 实际 18 行，map.json 记了 16 行（被手改过？）` |

拒错率 **16/16**。这里没有「宽容解析」：不认识的语法直接报错，不猜意图。

## 5. 模型侧：片段写手

口径是 `scripts/frag_probe.py` 的 pass@1：模型写一段校验函数体 → 约束解码投影（AST 当文法）
→ 硬性过滤（限行/禁结构/查符号）→ 执行过滤（真注入产物跑 compile+pytest+ruff）→ 语义过滤。

held-out 12 题（`--split heldout`，题面与 `frag_dataset.py` 逐字一致）：

| 模型 | pass@1(exec) | 五层全过 | 硬性过滤 | 平均耗时 |
| --- | --- | --- | --- | --- |
| `qwen3.5-wsp:0.8b`（原始） | **2/12 = 16.7%** | 2/12 | 2/12 | 0.49s/题 |
| `nlz-frag:v1`（Modelfile 特调） | **9/12 = 75.0%** | 9/12 | 12/12 | 0.26s/题 |

模型 digest：`800ef9e61f48…`（原始）/ `818b3cade787…`（特调）。
特调没动权重（SYSTEM + 4 few-shot + `temperature=0`），原始模型前后 GGUF sha256 一致，
边界见 `experiments/model/lora-feasibility.txt`。

逐题看，特调把「硬性过滤都过不了」的 10 题压到 0 题，剩下 3 题都是**逻辑错**：h06 把条件写反
（`if not mode == "reject": raise`，变成「非拒绝时反而报错」）、h10 把区间写成不可能
（`1 <= amount <= 0`，永远抛错，合法请求也被拒）、h11 同样把条件写反。门禁只能看到
「用例失败」，看不出是哪种错——这一类错误只能靠语义层或人，这正是「0.8B 能写片段、
不能当裁判」的实证。

## 6. 字母槽（样本太小，只作观察）

`nlz slots` 出题 → 模型只回一个字母 → `fill_with_model.py` 翻成决策。仓库里 7 套样例中
只有 3 个委托的 choice 槽，对照 `examples/**/decisions.json` 里的人工决策：

| 题目 | 人工决策 | 原始 0.8B | `nlz-slot:v1` | `nlz-slot:v2` |
| --- | --- | --- | --- | --- |
| todo 路由 | `/todos` | `/tasks` ✗ | `/todos` ✓ | `/todos` ✓ |
| ledger 路由 | `C`（`/items`） | `/tasks` ✗ | `/todos` ✗ | `/todos` ✗ |
| readings 错误语言 | `B`（`en`） | `zh` ✗ | `zh` ✗ | `zh` ✗ |

**不要拿这张表当准确率**：n=3，其中两题（ledger/readings）的人工决策本身是「按语境微调」的结果。
能说的只有：三个模型**格式合规 3/3**（都只回了一个合法字母，没有夹带解释）；
特调模型在语义最明显的 todo 题上从默认值纠正到了人工值。要谈准确率得先做出 ≥50 题的标注集。

## 7. 体量（scaling）

```bash
python scripts/scale.py            # 1/4/12/30/60/120 个实体，各真构建一遍
python scripts/scale.py --counts 30 --emit examples/large.nlz   # 只落说明书
```

每实体 5 字段 + 1 规则 + 4 测试；`build` 全流程（展开 + compile/pytest/ruff 门禁）：

| 实体数 | 说明书行 | 构建秒 | 代码产物行 | 压缩比（字符） | 可追溯 |
| --- | --- | --- | --- | --- | --- |
| 1 | 11 | 1.66 | 232 | 20.2× | 100% |
| 4 | 32 | 1.86 | 493 | 11.6× | 100% |
| 12 | 88 | 2.42 | 1189 | 9.4× | 100% |
| 30 | 214 | 3.79 | 2755 | 8.7× | 100% |
| 60 | 424 | 6.69 | 5365 | 8.4× | 100% |
| 120 | 844 | 11.36 | 10585 | 8.3× | 100% |

读法：

- **规模是线性的**，没有悬崖：构建时间从 1.7s 到 11.4s，主要花在门禁上（120 实体 = 480 条
  pytest 用例），展开本身很便宜。
- **压缩比随体量下降是正常的**：`db.py`（81 行）、`main.py`（38 行）、测试骨架这些固定开销
  会被小说明书摊薄；单实体 20.1×，120 实体 8.1×。别把 20× 当常数宣传。
- **溯源不随体量退化**：120 实体 10585 行代码，`audit` 仍是 100%，模板固定行 0。
- **确定性在体量下仍成立**：`python scripts/scale.py --counts 60` 之后，对 `.tmp/scale/scale-60.nlz`
  再 `build` 一遍到另一个目录，9 个文件逐字节一致（本机实测）。
- `map.json` 在 120 实体时 1.6 MB（元数据，不参与压缩比）。

## 8. 本次测出来的问题（已修）

**8.1 片段探针静默失效**：多模块拆分后 `def _check_<实体>(payload…)` 从 `main.py` 搬到了
`routes.py`，但 `scripts/frag_dataset.py` 的 `inject_fragment()` 仍硬编码
`def _check(payload: dict)` + 只读 `main.py`，于是探针一跑就
`RuntimeError: 生成的 main.py 里 _check 定义数量=0`——**探针挂了，但仓库测试全绿**
（258 个测试没有一个覆盖到 `scripts/` 的完整流程）。

修法：`_check_host()` 按内容在渲染结果里找唯一宿主，找不到 / 找到多个都报错；
`execution_filter` 与 `render_status` 都用它。新增 `tests/test_frag_host.py`（3 例）钉住契约：
宿主必须是 `src/routes.py`、注入只换函数体、双宿主必须报错。

这条也说明第 1–4 轴的价值：它们测的是**产品**，而仓库单测测的是**库**。两者不能互相替代。

**8.2 只有 `id` 的实体 → IndentationError**：`实体 任务: id:int` 能过 `check`，
`id` 被模板排除出可写字段后，入参模型成了空类，产物在 compile 门禁才炸：

```
*** Error compiling 'src\models.py'... IndentationError: expected an indented block
```

修法：`parse` 直接拒——「实体至少要有一个 id 以外的字段」，行号指回实体那一行。

**8.3 期望 2xx 的用例缺必填字段 → 只能靠门禁发现**：`测试 POST /users 带 name="a" 期望 201`，
但 `email:str` 没默认值，pydantic 先回 422，用例永远过不了——用户要等一次完整门禁才知道。
修法：`parse` 对 `POST/PATCH/PUT` 且期望 `2xx` 的用例检查必填字段，缺了就在测试那一行报
「请求体缺必填字段 email」。**`4xx`/`5xx` 不拦**（「故意缺字段测 422」是合法写法）。
这条规则上线后立刻抓出了体量脚本自己的 bug（`note:str` 没给值），属于自证有效。

**8.4 带 BOM 的说明书被当成坏语句**：Windows 编辑器写了 UTF-8 BOM，第一行变成
`未知语句 '\ufeff包'`。修法：`parse` 去掉开头 BOM，文件按 `utf-8-sig` 读，行号不平移。

**8.5 多智能体只读审查（5 个子代理）又抓出的一批**

安全（高）：**字段默认值可注入任意 Python 表达式，构建期执行**。`n:int=__import__("pathlib")...write_text("pwn")`
曾能让门禁 pytest 导入 `models.py` 时在构建机上写文件。修法：`parse` 按字段类型把默认值解析成
bool/int/float/str 字面量（`int` 只认整数、`float` 必须有限、`bool` 只认 true/false、字符串走
`json.dumps` 转义），`expand._default_expr` 只输出字面量，永不拼原始文本。

解析（高/中）：以下划线开头的字段名（`_x`）会被 pydantic 当私有属性——**build 全绿但这一列永远存不进去**；
`model_dump` 这类 pydantic 成员名要到门禁才炸；`float` 默认值 `nan` 生成 `NameError`；
多实体缺路由的报错行指向第一个实体；`槽 "a=b" = 1` 被静默切分；4xx 用例可以合法缺字段（保留）。
以上全部改为在说明书那一行直接拒。

展开（中）：路由 `/a/b` 与 `/a_b` 会归一成同一张表（产物过门禁、跑起来 500）；尾斜杠路由
生成 `//{item_id}`；`meta.json` 的 `to` 可写 `C:/x.py` 跳出 staging；`map.slots` 混入派生标量；
ts 栈静默丢弃 `实体/规则/测试`。修法：表名唯一性检查、拒绝尾斜杠、`_safe_output` 拒盘符/`.`、
`slots` 只收模板声明槽位、模板用 `ignores` 声明不消费的语句（写了就 `E_SLOT`）。

审计（高）：**只比行数不比内容**——把 404 改成 200（行数不变）、CRLF、BOM 全都判 ok；
`manifest.json` 没人校验；map 里的 `build_outputs` 可被手改成 `**` 放行任意文件。
修法：map 记每个文件的 utf-8 sha256、audit 按字节重算、manifest 与 map 交叉校验；
编译产物由模板 `meta.json` 的 `build_outputs` 声明（ts 栈的 `dist/tetris.js`），audit 单独计数。

健壮性（中）：非 UTF-8 的说明书/决策/产物、把目录当输入、`-o a/b` 父目录不存在、
并发构建撞目标目录、`fill/lock` 输出目录不存在——以前都是 traceback（或 audit 崩掉），
现在统一成带 code 的 `E_READ`/`E_SLOT`/`E_WRITE`/`E_MAP`；`gate` 不再覆盖调用者的 `PYTHONPATH`。

基准脚本自身（高）：`accuracy.py` 的溯源轴只看覆盖率百分比、不看 audit 退出码，
ts 栈 audit 实际 FAIL 也被计成 100%（**假绿**）；拒错关键词能被**文件名**满足（用例文件就叫
`字段重复.nlz`）；模板锁用例会重写仓库根的 `templates.lock`。三处都已修，并在本页数字上重跑确认。

## 9. 局限（如实写）

- **单机、单版本**：确定性只证明「同机同 Python 同模板」逐字节一致；跨平台（Linux/macOS、
  不同 pytest 版本、不同 ruff 版本）没测，门禁输出可能不同。
- **样本量**：片段 12 题、字母槽 3 题。12 题能区分 16.7% 和 75%，但给不出置信区间意义上的精确值；
  3 题不足以下任何结论。
- **准确性 ≠ 需求理解**：这四条轴测的是「说明书 → 产物」这一段。说明书本身写错（人写错或模型
  把需求翻错），NLZ 会忠实地生成一个错的应用。需求理解那一段只能靠 `nlz tasks` 的追问和人来兜。
- **门禁即真值上限**：pytest/tsc 过的产物未必满足需求，只保证「不编译错、不测试错、不 lint 错」。

## 复现

```bash
# 四条轴（约 25s，含 7 套说明书 × 2 次构建 + 门禁）
python scripts/accuracy.py

# 模型侧（需要 ollama；模型在 D:/APP/OLO）
OLLAMA_MODELS=D:/APP/OLO ollama serve &
python scripts/frag_probe.py --model qwen3.5-wsp:0.8b --split heldout --json experiments/model/probe-baseline-heldout.json
python scripts/frag_probe.py --model nlz-frag:v1        --split heldout --json experiments/model/probe-tuned-heldout.json

# 字母槽
python -m nlz slots examples/todo.nlz > /tmp/slots.json
python scripts/fill_with_model.py /tmp/slots.json -o /tmp/dec.json --model nlz-slot:v2

# 体量曲线（120 实体 ≈ 9s）
python scripts/scale.py
```

机器可读明细：`python scripts/accuracy.py --json .tmp/accuracy/report.json`。
