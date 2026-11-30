# 片段特调：过滤流水线 + `nlz-frag:v1` + 基线对比

> 范围：0.8B 在「NLZ 片段槽」上写 `_check(payload: dict) -> None` 的函数体。
> 原模型 `qwen3.5-wsp:0.8b` 只读（ID `800ef9e61f48`、GGUF sha256 前后一致），
> 新增 tag `nlz-frag:v1`（ID `818b3cade787`）。**没有做权重训练**，这是 Modelfile 特调；
> 真 LoRA 的可行性证据见第 7 节和 `experiments/model/lora-feasibility.txt`。

## 0. 结论摘要（全部是脚本真跑出来的）

- 片段数据流水线五层齐备：223 条原始候选 → 硬性过滤通过 93 → 执行过滤通过 72 →
  语义过滤通过 65 → 质量打分通过 **33**（accepted 率 14.8%）。
- held-out（12 题，与调参题不重叠）：

  | 模型 | 硬性过滤 | pass@1（执行过滤） | 五层全过 |
  |---|---|---|---|
  | `qwen3.5-wsp:0.8b`（基线） | 2/12 | **2/12 = 16.7%** | 2/12 = 16.7% |
  | `nlz-frag:v1`（特调） | 12/12 | **9/12 = 75.0%** | 9/12 = 75.0% |

- 特调只改了三件事：SYSTEM 里烘死片段契约 + 4 个 few-shot、`temperature=0`、`top_p=1`；
  权重一个字节没动（`ollama create` 复用同一个 GGUF blob）。
- 失败模式、裁判可靠性、约束解码的边界都在下面写清；没有把 `pass_full` 当唯一真值。

## 1. 片段契约与验收口径

片段 = 一段 Python **函数体**，宿主把它放进生成的：

```python
def _check(payload: dict) -> None:
    <片段>
```

- 允许符号：`payload`、`str`、`len`、`HTTPException`；允许字面量、比较、布尔运算。
- 最多 4 个非空行；禁止 `import/from/def/class/lambda/try/global/nonlocal`、双下划线名字。
- 语义：违规时 `raise HTTPException(400, "消息")`；合法请求必须放过。
- 验收 = 把片段注入 `templates/py-fastapi` 的**临时副本**（整段替换 `_check` 函数体；
  模板 2026-11-28 已由 lead 加了 `校验片段` 槽，fallback=`return None`，注入方式不变），
  在系统临时目录里跑 `templates/py-fastapi/meta.json` 声明的三道门禁：

  ```text
  python -m compileall -q src tests
  python -m pytest -q
  ruff check --isolated --select E4,E7,E9,F src tests
  ```

  三道全过才算 accept。`cwd` = 临时目录，产物不落仓库；每次跑完 `shutil.rmtree`。

## 2. 五层流水线（`scripts/frag_dataset.py`）

```text
原始候选
  -> 硬性过滤（正则/AST/解析器）
  -> 执行过滤（沙箱编译 + 产物 pytest + ruff）
  -> 语义过滤（LLM 打分，阈值 >= 3）
  -> 质量打分器（5 维加权，阈值 >= 0.86）
  -> accepted.jsonl / rejected.jsonl（每条带 reason_code）
```

### 2.1 原始候选（223 条）

- 10 道 **dev** 题（造数据/烘 few-shot）各 2 个确定性正解 + 11 种定向变异，共 213 条
  （变异器对某些正解是 no-op 时自动跳过）；
- `experiments/model/raw-model-dev.jsonl`：基线模型在 dev 题上的 10 条真实输出，共 10 条；
- 另有 12 道 **held-out** 题（只用于测量，绝不参与造数据）。

原始候选是**合成种子 + 真实模型输出**的混合，不是外部人工标注语料——这是本机没有训练
数据集的现实；变异器是确定性的，脚本可离线复跑（语义层需要 ollama 在线）。

### 2.2 硬性过滤（正则 / AST / 解析器）

用 `ast.parse("def _check(payload):\n" + 缩进后的片段)` 当解析器，再逐节点检查：

| 理由码 | 含义 |
|---|---|
| `H_EMPTY` | 空片段 |
| `H_SYNTAX` | 语法不成立 |
| `H_LINE_BUDGET` | 非空行 > 4 |
| `H_IMPORT` / `H_DEF` / `H_CLASS` / `H_LAMBDA` / `H_TRY` / `H_GLOBAL` / `H_NONLOCAL` | 禁结构 |
| `H_DUNDER` | 源码或属性里出现 `__` |
| `H_NAME` | AST `Name` 不在 `{payload, str, len, HTTPException}` 内 |
| `H_NO_RAISE` | 一个 `raise` 都没有 |
| `H_BAD_RAISE` | 不是 `raise HTTPException(400, "消息")`（位置参数、两个参数） |
| `H_BAD_STATUS` | 状态码不是字面量 400 |
| `H_BAD_MESSAGE` | 消息不是非空字符串字面量 |

### 2.3 执行过滤（真跑，不 mock）

把片段注入临时副本后跑三道门禁，失败码 `X_COMPILE` / `X_TEST` / `X_LINT`
（`result.layer` 大写）。这一层是**唯一有客观真值**的一层：产物真的能编译、测试真的能过、
lint 真的干净。

### 2.4 语义过滤（LLM 打分）

裁判模型 `qwen3.5-wsp:0.8b`（`think=false`、`temperature=0`、`num_predict=8`），
题面 = 需求 + 片段 + 「0 完全没实现 / 3 基本正确 / 5 完全正确，只输出一个 0-5 的整数」。
解析：整串单数字 → `x/5` → “分数/得分/评分/score”后的数字 → 第一个 0-5 数字；
解析不出记 `S_UNPARSEABLE`，分数 < 3 记 `S_LOW_SCORE`。

**裁判可靠性实测（重要）**：0.8B 当裁判判别力不足，见
`experiments/model/judge-reliability.txt`：对 4 个探针（正确 / 条件写反 / 规则写错 / 只判不抛），
原 prompt 只给出 1/4 正确判断；换 binary / task / score_words 三种 prompt 也都失败。
因此语义层只当粗筛，`pass_full` 会因裁判误判而波动；**验收真值以执行过滤为准**。
7B 裁判（`deepseek-r1:7b` / `deepseek-r1:Qwen2-7B`）实测 `think=false` 时 `content` 为空、
token 全在 `message.thinking`（`done_reason=length`），单次 1.0-11.4s，本次不采用。

### 2.5 质量打分器（多维度加权阈值）

| 维度 | 权重 | 口径 |
|---|---|---|
| `exec` | 0.40 | 执行过滤通过 = 1.0（能走到这一层就恒为 1.0） |
| `message` | 0.25 | 需求里引号内的消息文本命中比例；比对前去掉所有空白（`名称不能超过 10 个字符` 与 `名称不能超过10个字符` 等价） |
| `parsimony` | 0.15 | 无重复非空行且 AST 节点数 <= 60 才得 1.0 |
| `contract` | 0.10 | 行数 <= 4 得 1.0；出现 `payload["k"]` 直接下标降为 0.6（PATCH 部分字段时可能 KeyError） |
| `semantic` | 0.10 | 裁判分 / 5 |

阈值 **0.86**。`0.86` 是标定出来的：正确片段在裁判给 3 分时得 0.96；消息写错得 0.73；
重复守卫得 0.83；0.85 会把“重复守卫 + 裁判给 5”放进来，所以上移一档。

### 2.6 数据结果

```text
原始候选    223
硬性过滤    通过  93 / 拒绝 130（41.7%）  原因：H_BAD_STATUS=20 H_BAD_MESSAGE=20 H_NAME=20
                                          H_IMPORT=18 H_DEF=18 H_DUNDER=18 H_LINE_BUDGET=16
执行过滤    通过  72 / 拒绝  21（77.4%）  原因：X_TEST=21
语义过滤    通过  65 / 拒绝   7（90.3%）  原因：S_LOW_SCORE=7
质量打分    通过  33 / 拒绝  32（50.8%）  原因：Q_BELOW_THRESHOLD=32
最终 accepted 33 / 223（14.8%），rejected 190
```

> 括号里是**相对上一层的通过率**（93/223=41.7%、72/93=77.4%、65/72=90.3%、33/65=50.8%），
> 不是拒绝率；拒绝率分别是 58.3% / 22.6% / 9.7% / 49.2%。

- accepted 33 条：31 条来自合成正解/可接受变异，**2 条来自基线模型的真实输出**
  （`d02_title_max20`、`d06_closed_needs_note`）——说明流水线确实在筛真实模型输出；
- accepted 质量分：0.96 ×20 条、0.92 ×13 条；
- rejected 每条都带 `reason_code` 和失败层细节（执行层保留 pytest/ruff 尾部输出）。

## 3. 基线 vs 特调 pass@1（`scripts/frag_probe.py`）

口径：`temperature=0`、`num_predict=240`、每模型每题**一次**出题（不重试），
`pass@1(exec)` = 硬性 + 执行过滤通过率；`pass_full` = 再叠加语义 + 质量。

### 3.1 汇总

| 模型 | 切分 | 题数 | 硬性通过 | pass@1(exec) | 五层全过 | 平均耗时 |
|---|---|---|---|---|---|---|
| `qwen3.5-wsp:0.8b` | dev | 10 | 2 | 2/10 = 20.0% | 2/10 = 20.0% | 0.40s/题 |
| `nlz-frag:v1` | dev | 10 | 10 | 7/10 = 70.0% | 6/10 = 60.0% | 0.23s/题 |
| `qwen3.5-wsp:0.8b` | **held-out** | 12 | 2 | **2/12 = 16.7%** | 2/12 = 16.7% | 0.52s/题 |
| `nlz-frag:v1` | **held-out** | 12 | 12 | **9/12 = 75.0%** | 9/12 = 75.0% | 0.24s/题 |

### 3.2 held-out 逐题

| 题 | 基线 exec | 基线 full | 特调 exec | 特调 full | 特调失败层/码 |
|---|---|---|---|---|---|
| h01_empty_body | FAIL | FAIL | PASS | PASS | |
| h02_name_max10 | PASS | PASS | PASS | PASS | |
| h03_kind_enum | FAIL | FAIL | PASS | PASS | |
| h04_level_range | FAIL | FAIL | PASS | PASS | |
| h05_two_bool_mutex | FAIL | FAIL | PASS | PASS | |
| h06_mode_reason | PASS | PASS | FAIL | FAIL | exec:test |
| h07_rating_bounds | FAIL | FAIL | PASS | PASS | |
| h08_contact_required | FAIL | FAIL | PASS | PASS | |
| h09_tag_len | FAIL | FAIL | PASS | PASS | |
| h10_amount_positive | FAIL | FAIL | FAIL | FAIL | exec:test |
| h11_cancelled_reason | FAIL | FAIL | FAIL | FAIL | exec:test |
| h12_blank_title | FAIL | FAIL | PASS | PASS | |

原始数据：`experiments/model/probe-*-{dev,heldout}.json`（含每题 prompt、原始回答、
抽取结果、硬性/执行/语义/质量逐层记录）；控制台表格在 `probe-*.log`。

## 4. 特调做法（`experiments/model/Modelfile.frag-v1`）

```text
FROM <你的 GGUF 路径>/model.Q4_K_M.gguf
PARAMETER temperature 0
PARAMETER top_p 1
PARAMETER num_predict 240
SYSTEM """<片段契约 + 4 个 few-shot + 输出格式>"""
```

- `SYSTEM` 里烘死：只输出函数体、允许名字、禁结构、≤4 行、消息逐字使用、`payload` 一定是 dict
  （基线爱加的 `isinstance` 类型检查被明确禁止）；
- 4 个 few-shot 全部来自 dev 题（空标题 / 枚举 / 区间 / 双字段），与 held-out 不重叠；
- `ollama create nlz-frag:v1 -f experiments/model/Modelfile.frag-v1`，复用同一个
  GGUF blob（`sha256:fb552fa7…`），只新增 manifest/SYSTEM 层；
- 出题 prompt（`scripts/frag_dataset.py::prompt_for`）对两个模型**逐字相同**，
  差异只在 Modelfile 的 SYSTEM / 采样参数——对比是公平的。

特调不需要 GPU、不写权重、秒级可复现；它改的是「格式/约束/示例」，不是「知识」。

## 5. 约束解码兜底（推理时）

现状：ollama 的 `/api/chat` 只返回文本，不暴露 logits / grammar / `logit_bias`，
所以**做不到真正的 token 级 CFG 约束解码**。这里做的是确定性的**输出后投影**：

1. 抽代码块：优先 ``` 围栏里的内容，再退回全文；
2. 去包装：丢掉 `def _check(...)` 行、末尾单独的 `return` / `return None` / `return payload`；
3. AST 当文法：把候选块 `ast.parse("def _check(payload): …")`，从每个起点向后取
   **能解析且含 `raise HTTPException(...)` 的最长前缀**（等价于一次 grammar-guided 截断，
   把模型爱加的“代码 + 解释”后半段切掉）；
4. 交给同一套五层过滤；**不重试**：一次出题一次裁决，抽不出就按失败记。

实测：基线 22 题投影成功 22/22（其中 7/22 来自 fenced 代码块）；特调 22/22（全 raw）。
投影是格式兜底，不改变代码语义——语义错误必须靠执行过滤抓。

## 6. 已知失败模式（全部来自身份可查的测量）

| 现象 | 例子 | 结果 |
|---|---|---|
| 基线爱写完整 `def` + `return` + `isinstance` 类型检查 + 局部变量 | dev d01：5 行，`isinstance`、`title = …` | `H_LINE_BUDGET` + `H_NAME` 拒绝 |
| 条件写反 | dev d05 特调：`if not (done and closed): raise` | 执行过滤失败（合法请求被 400） |
| 复合条件被拆成两个独立守卫 | h06/h11 特调：`if mode != "reject": raise` + `if reason 为空: raise` | 执行过滤失败（`auto` 请求被 400） |
| 边界写错 | h10 特调：`if not (1 <= amount <= 0)` | 执行过滤失败 |
| `not` 与 `==` 优先级 | dev d06 特调：`if not str(...) == "closed":` | 执行过滤失败 |
| 直接下标 | h02 基线：`len(payload["name"])` | 仍过执行过滤，但 `contract` 0.6、质量分不足 |
| 消息少空格/多空格 | h02/h07/h09 特调：`名称不能超过 10 个字符` | 质量分做去空白比对后通过（否则会被误杀） |
| 0.8B 裁判误判 | dev d09 特调：正确片段被裁判打 0 分 | `pass_full` 失败；`pass_exec` 仍通过（记录在案） |

## 7. 真 LoRA：为什么本次没走（证据在 `experiments/model/lora-feasibility.txt`）

| 步骤 | 本机现状（实测） | 要补齐 |
|---|---|---|
| 可训练 HF 权重 | 只有 Q4_K_M GGUF（529,297,504 B，sha256 `fb552fa7…`）；目录里没有 `config.json`/safetensors/tokenizer | 经 hf-mirror 下 1.747 GB safetensors（同族派生仓库存在，但不是本 GGUF 的逐字节同源导出） |
| 训练栈 | 全局 Python 与 `.venv-train` 都没有 torch/transformers/peft/datasets/accelerate | pip 解析可装：torch 2.11.0+cu128（win wheel 2,753,196,039 B）+ 其余约 200 MB |
| 网络 | `huggingface.co` 直连 `status=000`（15s 超时）；`hf-mirror.com` 200；PyPI/`download.pytorch.org`/GitHub 200 | 只能走镜像 |
| 训练显存 | RTX 5060 / 8151 MiB / compute 12.0 | 0.75B 全参 AdamW 需 >10GB，放不下；LoRA fp16 理论可放 |
| 导出 + 托管 | 无 llama.cpp（`convert_hf_to_gguf.py` / `llama-finetune` 都不存在）；ollama 0.34.0 无训练命令，Modelfile `ADAPTER` 只能挂**已训练好的** LoRA | 合并 adapter + HF→GGUF 转换（qwen3_5 新架构支持未验证）+ `ollama create` |

本次实测边界：依赖解析、权重可用性与大小、网络、显存都量过了；**没有下载 1.747 GB 权重、
没有安装 2.75 GB CUDA 轮子、没有训练**。这条链至少 4.5 GB 下载，且合并/转换/8GB 显存
三个未知数都还没验证——属于“能做但不在本次边界内”，不是“理论上不可能”。
按可行性排序，先落地的是 Modelfile 特调（第 4 节）+ 约束解码兜底（第 5 节），
它们已经给出可复现的真数字。

## 8. 复现

```bash
cd <仓库根>

# 1) 片段数据集（需要 ollama；--extra-raw 可省，省略则只用合成种子）
python scripts/frag_dataset.py --extra-raw experiments/model/raw-model-dev.jsonl

# 2) 基线测量（held-out；dev 用 --split dev）
python scripts/frag_probe.py --model qwen3.5-wsp:0.8b --split heldout

# 3) 特调（只新增 tag，不碰原模型）
ollama create nlz-frag:v1 -f experiments/model/Modelfile.frag-v1

# 4) 特调测量 + 对比
python scripts/frag_probe.py --model nlz-frag:v1 --split heldout
```

脚本会打印各层统计和逐题表，并把原始 JSON 写到 `experiments/model/`。
额外做了一次「与引擎片段槽对齐」的交叉验证（`experiments/model/engine-compat.txt`）：
用 lead 的 `src/nlz/expand.py::validate_fragment`（槽位 `校验片段`，max_lines=4，
allowed=`payload/str/len/HTTPException`）检查本流水线的产物——
accepted 33/33、特调 held-out 片段 12/12 通过；基线 held-out 只有 2/12 通过
（其余被引擎按“超过 4 行/用了 isinstance 等表外名字”拒绝），与我的硬性过滤口径一致。

原模型只读证据：

- `original-ollama-list.txt` / `after-ollama-list.txt`：`qwen3.5-wsp:0.8b` 恒为 `800ef9e61f48`；
- `original-ollama-tags.json` / `after-ollama-tags.json`：原模型 digest/size 未变；
- `original-gguf.sha256` / `after-gguf.sha256`：`fb552fa730705398675f49b08c9b15cc38e39a23ee1242b2b213021280a54740`；
- `original-ollama-show.txt` 与 `after-ollama-show-original.txt` 逐字节相同；
- `tuned-ollama-*.txt`：新 tag 的 Modelfile/SYSTEM/show 快照。

## 9. 风险与边界

1. 语义过滤用的是 0.8B 自裁判，判别力实测不足（第 2.4 节），`pass_full` 不可当唯一真值；
2. held-out 只有 12 题、每题 1 次 greedy 采样：75% vs 16.7% 的方向可信，但绝对值有采样/题量噪声；
3. 数据集是合成种子 + 10 条真实模型输出，不是大规模人工语料；“accepted 33 条”只证明流水线工作，
   不足以支撑一次真正的微调；
4. Modelfile 特调只改 SYSTEM/few-shot/采样参数，遇到没见过的规则形状（复合条件、边界）
   仍会错（h06/h10/h11 就是证据）；
5. 约束解码是输出后 AST 投影，不是 token 级 grammar；模型如果从头就写错语义，投影救不了。

## 10. 接进引擎：`nlz tasks` → 片段 filler → `nlz build` 闭环

`scripts/fill_fragment.py` 与 `python -m nlz fill` 把本特调接进真实构建链路，产物不再是
「评测用的片段」，而是能直接喂给 `nlz build --decisions` 的 decisions.json：

```text
说明书 .nlz
  └─ python -m nlz tasks <file>            # 任务包：schema（含 hint）+ questions + evidence（含测试行）
       └─ 片段 filler                      # 只问 required 里 type=fragment 的槽
            ├─ 条件 hint                   # src/nlz/tasks.py::infer_fragment_hint 从 规则+测试 归纳
            ├─ ollama /api/chat            # 默认 nlz-frag:v1；不传 system；think=false；temp=0；num_predict=240
            ├─ 围栏剥离 + AST 投影          # 复用 frag_probe.constrained_extract
            └─ nlz.expand.validate_fragment # 引擎真实现：限行/禁结构/查符号，失败即 E_SLOT
       └─ decisions.json                   # 只含片段槽（choice 槽不碰）
  └─ python -m nlz build <file> --decisions decisions.json
       └─ compileall + pytest + ruff       # 全过才落盘
```

### 10.1 hint 从哪来、怎么进题面

`src/nlz/tasks.py::infer_fragment_hint(spec)` 只从「2xx 放过用例 vs 4xx 拒绝用例」的
差异字段归纳一行**拒绝条件**（条件为 true 时 raise），规则已经覆盖的 400 不算片段的职责：

| 谓词 | 例子（hint 片段） |
|---|---|
| 空值 | `not str(payload.get("title") or "").strip()` |
| 字符串长度 | `len(str(payload.get("title") or "")) > 10`（上界）/ `< 10`（下界） |
| 数值区间 | `payload.get("quantity") <= 0 or payload.get("quantity") >= 100` |
| 等值/枚举 | `payload.get("status") not in ("done", "open")` |
| 布尔互斥 | `(payload.get("done", False) is True) and (payload.get("archived", False) is True)` |
| 合取 | 多字段谓词用 `and` 连接，且必须对全部放过用例为假 |

归纳不出来（没有可区分的拒绝/放过用例、字段缺失等）就返回 `None`，任务包里
`schema.properties.<片段槽>.hint = null`，questions 写「条件提示：无法从用例归纳」，
**不硬凑**。`tests/test_conditions.py` 对每种谓词和 None 都有单测（断言语义，不做文本比对）。

任务包带 hint 后，两条路径共用同一份题面：

- `src/nlz/model.py::fragment_prompt(request, context, hint)` 把 hint 写成
  「条件提示（从规则/测试归纳的拒绝条件；条件为 true 时 raise）」；
- `python -m nlz fill <file> --fragment-model nlz-frag:v1` 由 `__main__.py` 的
  `fragment_source` 传入 hint；
- `scripts/fill_fragment.py` 优先用任务包里的 `hint`，没有时退回 `--spec` 现场归纳；
  两者都没有就只按追问写（不保证过门禁）。

例子（`nlz tasks examples/fragment.nlz`，实际输出）：

```text
hint: (len(str(payload.get("title") or "")) > 2) and (payload.get("done", False) is True)
question: 要不要再加一条额外校验？（写函数体，最多 4 行）（写一段函数体，最多 4 行；
          允许的名字：payload, str, len, HTTPException；条件提示：(len(...) > 2) and (... is True)）
```

### 10.2 命令（不需要 `--spec` 了）

```bash
cd <仓库根>          # build 需要仓库根目录的 templates.lock

# 引擎内路由：fill 直接用 hint
python -m nlz fill examples/fragment.nlz -o .tmp/t7/dec-frag.json --fragment-model nlz-frag:v1
python -m nlz build examples/fragment.nlz -o .tmp/t7/out-frag --decisions .tmp/t7/dec-frag.json

# 独立脚本：从任务包读 hint（--spec 只是旧旁路，可省）
python -m nlz tasks examples/fragment.nlz > .tmp/t7/tasks-frag.json
python scripts/fill_fragment.py .tmp/t7/tasks-frag.json -o .tmp/t7/dec2-frag.json
python -m nlz build examples/fragment.nlz -o .tmp/t7/out2-frag --decisions .tmp/t7/dec2-frag.json
```

`--spec` 仍保留：当任务包 hint 为 null、或想用说明书全文补充行为用例时可用；
它不再是把闭环跑通的必要条件。

### 10.3 四个真实端到端样例（真跑，不加 `--spec`，产物在 `.tmp/t7/`）

| 样例 | 归纳出的 hint（拒绝条件） | fill 输出 | build |
|---|---|---|---|
| `examples/fragment.nlz` | `(len(str(payload.get("title") or "")) > 2) and (payload.get("done", False) is True)` | 4 行，校验 ok | ok（compile+pytest+ruff 全过） |
| `.tmp/t7/spec_range.nlz` | `payload.get("quantity") <= 0 or payload.get("quantity") >= 100` | 4 行，校验 ok | ok |
| `.tmp/t7/spec_length.nlz` | `len(str(payload.get("title") or "")) > 10` | 4 行，校验 ok | ok |
| `.tmp/t7/spec_mutex.nlz` | `(payload.get("done", False) is True) and (payload.get("archived", False) is True)` | 4 行，校验 ok | ok |

`nlz fill` 实际写出的片段（节选）：

```json
// examples/fragment.nlz
{"校验片段": "if len(str(payload.get(\"title\") or \"\")) > 2 and payload.get(\"done\", False) is True:\n    raise HTTPException(400, \"标题过长\")\nelse:\n    pass"}

// spec_range.nlz
{"校验片段": "if payload.get(\"quantity\") <= 0 or payload.get(\"quantity\") >= 100:\n    raise HTTPException(400, \"quantity 必须在 1 到 100 之间\")\nelse:\n    pass"}

// spec_length.nlz
{"校验片段": "if len(str(payload.get(\"title\") or \"\")) > 10:\n    raise HTTPException(400, \"标题长度超过 10 个字符\")\nelse:\n    pass"}

// spec_mutex.nlz
{"校验片段": "if payload.get(\"done\", False) is True and payload.get(\"archived\", False) is True:\n    raise HTTPException(400, \"条件提示\")\nelse:\n    pass"}
```

两个临时 spec（`.tmp` 被 gitignore，这里留原文便于复现）：

```text
# .tmp/t7/spec_range.nlz
包 t7range
栈 py/fastapi/sqlite
实体 库存: id:int, name:str, quantity:int
槽 路由 = /items
槽 错误语言 = zh
槽 校验片段 = ?
测试 POST /items 带 name="笔", quantity=5 期望 201
测试 POST /items 带 name="笔", quantity=0 期望 400
测试 POST /items 带 name="笔", quantity=100 期望 400
测试 GET /items 期望 200
```

```text
# .tmp/t7/spec_length.nlz
包 t7length
栈 py/fastapi/sqlite
实体 文章: id:int, title:str
槽 路由 = /items
槽 错误语言 = zh
槽 校验片段 = ?
测试 POST /items 带 title="1234567890" 期望 201
测试 POST /items 带 title="12345678901" 期望 400
测试 GET /items 期望 200
```

```text
# .tmp/t7/spec_mutex.nlz
包 t7mutex
栈 py/fastapi/sqlite
实体 工单: id:int, title:str, done:bool=false, archived:bool=false
槽 路由 = /items
槽 错误语言 = zh
槽 校验片段 = ?
测试 POST /items 带 title="x", done=true, archived=false 期望 201
测试 POST /items 带 title="x", done=true, archived=true 期望 400
测试 POST /items 带 title="x", done=false, archived=false 期望 201
测试 GET /items 期望 200
```

### 10.4 关键实现点

- **hint 在引擎里，不在脚本里**：归纳逻辑只有一份（`src/nlz/tasks.py`），任务包、
  `nlz fill`、`scripts/fill_fragment.py` 共用；脚本不再自己维护第二套归纳器
  （旧 `condition_hint` 保留为无 hint 时的 `--spec` 旁路）。
- **不传 system**：`messages` 只有一条 `{"role": "user"}`，payload 顶层也没有 `system` 字段。
  特调模型的契约/few-shot 在 Modelfile 的 SYSTEM 里，再传 system 会覆盖它；测试里断言了这点。
- **think=false / temperature=0 / num_predict=240**：与 `Modelfile.frag-v1` 的 PARAMETER 一致。
- **校验用引擎真实现**：`nlz.expand.validate_fragment(text, SlotRequest(...))`，不是脚本里另写
  一套规则；`E_SLOT` 时打印原因、退出 1、不写 decisions、不重试。
- **只写片段槽**：decisions.json 只含 required 里的 fragment 槽（`nlz fill` 会把写死的
  choice 槽也一起写进来，二者都合法）。
- **失败处置**：`E_SLOT`（模型输出不合契约 / 超行 / 语义对不上用例）→ 回人工或换
  `--fragment-model`，脚本**不自动重试、不自动降级**；`E_MODEL`（连不上 / 404 / 空 content）
  → 查 ollama。宁可停住，也不让猜出来的片段落盘。

### 10.5 测试与边界

- `tests/test_conditions.py`：空值 / 长度上下界 / 数值单边两端 / 枚举 / 布尔互斥 / 合取 /
  规则已覆盖 / 归纳不出返回 None / hint 进 `fragment_prompt`，共 13 个用例；`tests/test_tasks.py`
  断言 hint 进
  `schema.properties` 与 `questions`、None 时写「无法从用例归纳」。
- `tests/test_fill_fragment.py` 保持 12 个假 ollama 用例（请求形状、围栏、失败不落盘等）。
- 条件归纳只覆盖单字段谓词 + 合取；跨字段算术、正则、`id` 这类请求体里不出现的字段
  归纳不出来会返回 None。hint 只保证给定用例充分，**不保证泛化**——门禁仍是唯一裁判。
- 片段契约里 `is True` 这类写法已避开 ruff E712（不能写 `== True`）；这是第一次端到端时
  真实踩到的 lint 门禁问题。
