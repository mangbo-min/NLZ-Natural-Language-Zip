# NLZ v3 — Natural Language Zip（简压语）

[English](README.en.md) · **中文**

[![tests](https://github.com/mangbo-min/NLZ-Natural-Language-Zip/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/mangbo-min/NLZ-Natural-Language-Zip/actions/workflows/tests.yml)
[![license](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![stacks](https://img.shields.io/badge/stacks-14-informational.svg)](docs/GRAMMAR.md)
[![Open in Codespaces](https://img.shields.io/badge/Codespaces-Open-blue?logo=github)](https://codespaces.new/mangbo-min/NLZ-Natural-Language-Zip)

一句话：**受控自然语言说明书 → 确定性展开成完整工程 → 门禁裁决 → 失败不落盘**。
说明书里只写确定的（实体、字段、规则、验收用例），不确定的参数写成 `槽 = ?` 交给决策文件；
`templates.lock` 保证可复现，`map.json` 保证每一行生成代码都能追回说明书行号。

## 实测数据（都能复跑，不是估算）

| 指标 | 实测 | 复跑 |
| --- | --- | --- |
| 压缩比（说明书→产物） | todo：**12 行 → 240 行（20.0× 行 / 19.5× 字符）**；CRUD 栈 17–23×；tetris 103× | `python scripts/measure.py` |
| 压缩比（程序 zip） | todo：**498 字节意图 → 6,939 字节代码（13.9×）**；tetris 286 → 32,130（112×） | `nlz-archive pack/verify` |
| 逐行溯源 | 7 套样例 **100.0%**（含每文件 sha256） | `python scripts/accuracy.py` |
| 确定性 / 拒错 | 两遍构建 **7/7** 逐字节一致；坏输入 **16/16** 按行拒绝 | 同上 |
| 测试 / 验收 | **277 tests**；**16 套**端到端验收 | `python -m pytest -q`；`bash scripts/accept_stacks.sh` |
| 模板规模 | 14 栈，**12,021 行** `.tpl`；摊薄回本 ≈67 个典型应用 | `cat templates/*/*.tpl | wc -l` |

> 压缩比随体量下降是正常的：单实体约 20×，120 实体 8.1×（固定模板开销被摊薄）。
> 三种口径（说明书/模型输出/含一次性投入）见 [docs/COMPRESSION.md](docs/COMPRESSION.md) §4。

## 数据流

```text
todo.nlz ──parse──▶ Spec（八条语句，每个节点带说明书行号）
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

## 安装

```bash
# 一条命令装成独立命令行工具（模板随包安装，wheel 内自带 templates/）
pipx install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip

# 或者用 uv
uv tool install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip

# 也可以从源码装（开发用）
pip install -e .
```

安装后在任意空目录里就能跑：

```bash
mkdir demo && cd demo
printf '包 t\n栈 py/fastapi/sqlite\n实体 任务: id:int, title:str\n路由 任务 = /tasks\n测试 POST /tasks 带 title="a" 期望 201\n' > spec.nlz
nlz lock
nlz build spec.nlz -o out
```

> 生成的应用需要自己的运行依赖：FastAPI 栈 `pip install fastapi uvicorn pytest httpx`；
> Flask 栈 `pip install flask pytest`；其它栈只需要对应编译器/运行时（见
> [docs/TEMPLATE-AUTHORING.md](docs/TEMPLATE-AUTHORING.md) 第 7 节）。
> `nlz lock` 把模板锁写在**当前目录**；没有锁时 `build` 会报 `E_LOCK` 并提示先 lock。
>
> 不想本地装环境：点上面的 **Codespaces** 徽章，在浏览器里直接跑
> `python -m nlz build examples/todo.nlz -o out --decisions examples/decisions.json`。

## 程序 zip（`nlz-archive`）

把程序「压缩」成说明书 + 决策 + 模板锁，解压时用模板（codec）重建出**逐字节相同**的工程：

```bash
nlz-archive pack examples/todo.nlz --decisions examples/decisions.json -o todo.nlzpkg
nlz-archive verify todo.nlzpkg      # 解压重建并逐文件比对 sha256
nlz-archive unpack todo.nlzpkg -o out
```

实测（本仓库）：todo 的说明书+决策 **498 字节**，重建出 6,939 字节代码（13.9×；同代码 gzip 后 2,320 字节）；
tetris **286 字节 → 32,130 字节（112×）**。代价是要有对应版本的模板——`templates.lock` 就是 codec 版本号。
详见 [docs/THREE-PRODUCTS.md](docs/THREE-PRODUCTS.md)。

## 网页工作台（`nlz gui`）

不想敲命令就用本地工作台：左边选说明书，中间改 spec/决策，顶部按钮就是
`check / slots / lock / build / audit / explain`，底部是真实输出。只监听 `127.0.0.1`，
模板仍是客户端的（用本机 `templates.lock`）。

```bash
nlz gui --dir .
```

![NLZ GUI](docs/gui.png)

## 快速开始

```bash
# 0) 确认安装
nlz --version

# 1) 解析（不写盘）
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

# 6) 事实校验：map.json 和产物逐行对账
python -m nlz audit --out out --sample 8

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

## 输入编译器：任务包

```bash
python -m nlz tasks examples/todo.nlz
python -m nlz tasks examples/todo.nlz --decisions examples/decisions.json   # 先过 Schema 再放行
```

任务包是给「人 / 小模型 / 高级模型」的同一份结构化输入：

| 字段 | 内容 |
| --- | --- |
| `schema` | 决策文件的形状：choice 槽是 `enum`，fragment 槽是 `max_lines/allowed/fallback`；`required` 是必须有人决定的槽位 |
| `evidence` | 说明书里支撑这次构建的原句 + 行号（知识绑定） |
| `questions` | 缺字段时该问什么（追问文本，含选项/约束） |
| `expected_format` / `constraints` | 期望输出形态与硬约束 |

决策坏掉（多键 / 类型错 / 值不在选项 / 与说明书冲突 / 该给没给）在**编译器阶段**就 `E_SLOT`，
不会等到展开。`--decisions` 通过时任务包带 `decisions_valid: true`。

## 事实校验：`nlz audit`

```bash
python -m nlz audit --out out          # 行数对账 + 来源可查 + 无来源文件检查
python -m nlz audit --out out --json   # 给 CI 用
```

它不重新展开，只核对三件事：每个文件的行数与 `map.json` 一致（手改产物会被抓）、
每条说明书行号都能在 `map.json` 里找到原文、产物里没有 `map.json` 不认识的「来源不明」文件。
实测 `examples/todo.nlz` 的产物 **264 行 100% 可追溯**：每行都指回某个语句
（栈 / 实体 / 规则 / 测试 / 槽），外加模板文件:行。

## 三条硬保证

1. **可复现**：模板内容被 `templates.lock` 的 sha256 锁住，`build` 前强制校验；
   展开是纯替换，同输入逐字节同输出（`tests/test_build.py` 断言两次 build 完全一致）。
2. **可追溯**：`map.json` 给每行生成代码记下「模板文件:行 + 说明书行 + 槽位决策」，
   `nlz explain <文件>:<行> --out <产物>` 直接回答来源；说明书行号从第一版起就没丢。
3. **失败不落盘**：先渲染到 `staging`，门禁全过才 `rename` 到目标；任何一层失败都删掉
   staging，目标路径不会出现（`E_GATE` 里保留编译器/测试的尾部输出）。

## 目录结构

```text
src/nlz/            parse 八条语句 · expand 槽位/占位符/片段/多实体/宏 · write 唯一写入口 · gate 门禁
                    lock 模板锁 · slots 决策协议 · tasks 输入编译器 · mapfile explain · __main__ CLI
templates/
  py-fastapi/       meta.json + 7 个 .tpl（FastAPI + sqlite + pytest，门禁 compile/pytest/ruff）
  py-flask/         Flask + sqlite3（门禁 compile/pytest/ruff，缺必填字段 422 与 py 栈一致）
  node-http/        Node 24 标准库 http + node:sqlite（零依赖，门禁 node --check + node --test）
  ts-node/          TypeScript + node:http（零依赖，门禁 tsc type/build + node --test）
  rust-std/         Rust 标准库（零 crate，门禁 cargo test --offline + cargo clean）
  go-nethttp/       Go 标准库 net/http（门禁 go test + go vet）
  java-httpserver/  JDK 内置 HttpServer（无 Maven/JUnit，门禁 javac + 自测 main）
  dotnet-http/      C# + .NET 8 HttpListener（零 NuGet，门禁 dotnet build + --test）
  c-socket/         C11 + WinSock2（门禁 gcc 编译 + 自测 + clean）
  cpp-socket/       C++17 + WinSock2（门禁 g++ 编译 + 自测 + clean）
  c-dll/            C11 共享库：导出 nlz_handle，宿主 LoadLibrary 验收（门禁 gcc -shared + host + clean）
  cpp-dll/          C++17 共享库：extern "C" 导出，C 宿主真加载（门禁 g++ -shared + host + clean）
  dotnet-classlib/  C# 类库：App.dll 公开 Api.Handle，console 宿主断言（零 NuGet）
  ts-canvas/        ts/canvas 画布应用（门禁 tsc type/build + node --test）
examples/
  todo.nlz          最小可 build 样例（一个 ? 槽 + decisions.json）
  flask.nlz / node.nlz / tsnode.nlz / rust.nlz   各栈单实体样例
  flask-multi / node-multi / tsnode-multi / rust-multi / go-multi / java-multi /
  dotnet-multi / c-multi / cpp-multi.nlz        各栈两实体样例
  cdll / cppdll / dotnetlib.nlz（+ -multi）     DLL/类库栈样例

> 第二批栈（Go/Java/.NET/C/C++）的工具链装在 `D:/tools`，验收脚本会自动补 PATH；
> 直接 `python -m nlz build` 前需自行 export（见 `docs/TEMPLATE-AUTHORING.md` 第 7 节）。
  shop.nlz          多实体样例：商品 + 订单，各自路由/规则/测试
  fragment.nlz      片段槽样例：模型写一段校验函数体，由门禁裁决
  tetris.nlz        ts/canvas 样例（无实体，只有槽）
  handoff/          三个交接样例：说明书 → nlz slots 题面 → decisions → build 产物
docs/MANUAL.md          学习手册：十分钟跑通 → 槽位/多实体/审计 → 程序 zip → 模板分发 → GUI
docs/THREE-PRODUCTS.md  三个产品：程序 zip（nlz-archive）/ 编译器（nlz）/ 工具（MCP、DSH 插件）
docs/GRAMMAR.md     八条语句完整参考（与 parse.py 行为逐条对齐）
docs/GRAMMAR.en.md  英文语言参考（八条语句 + 报错 + 限制）
docs/FAQ.md             常见问题（模板引擎？vs OpenAPI？为什么不直接让大模型写？安全边界？）
docs/FRAGMENT-TUNING.md  片段数据流水线 + nlz-frag:v1 特调与基线对比
docs/COMPRESSION.md      压缩/解压实测：19–22×、边际成本、模型触达面
docs/ACCURACY.md         准确性基准：确定性 7/7、溯源 100%、拒错 16/16、片段 2/12→9/12、120 实体 11.4s
docs/COMPARISON.md       与 Copilot/Cursor/v0/OpenAPI Generator/低代码的诚实对比
docs/TEMPLATE-AUTHORING.md  模板作者手册（契约、验收线、工具链）
docs/TEMPLATE-SPEC.md   模板规范（生成机制、meta.json 契约、版本/锁/分发、查重）
docs/demo.svg            终端演示（真实输出渲染，CSS 逐行动画）
docs/launch/             发布文案：Show HN / Reddit / V2EX / 掘金 / 知乎
docs/PUBLISHING.md       PyPI Trusted Publishing 发布流程
docs/index.html          GitHub Pages 落地页（单文件、无外链）
docs/MODEL-FILLER.md     小模型只回选项字母的 filler 用法
tests/              仓库测试（parse/build/lock/slots/map/examples/ts 栈）
dsh-plugin/         DSH 工具壳：nlz_check / nlz_build / nlz_tasks / nlz_explain（见 docs/DSH-PLUGIN.md）
scripts/            accept*.sh（每栈一套，accept_stacks.sh 汇总）、accuracy.py、scale.py、steps.py（构建逐段计时）、llm_time.py / llm_speed.py（模型侧）、measure.py、fill_with_model.py、fill_fragment.py
templates.lock      模板哈希锁
```

## 小模型现状（都是实测，不是设想）

| 任务 | 模型 | 结果 | 依据 |
| --- | --- | --- | --- |
| 槽位选择（回字母） | `qwen3.5-wsp:0.8b` | 意图→选项 12/12（0007 的旧数据；0008 只测了 3 例，见 ACCURACY §6） | [docs/ACCURACY.md](docs/ACCURACY.md) |
| 片段生成（写函数体） | `qwen3.5-wsp:0.8b` 基线 | held-out 12 题：**2/12** | [docs/FRAGMENT-TUNING.md](docs/FRAGMENT-TUNING.md) |
| 片段生成（写函数体） | `nlz-frag:v1`（Modelfile 特调） | held-out 12 题：**9/12（75%）** | 同上 |

特调**没有动权重**：只是把片段契约 + 4 个 few-shot 烘进 SYSTEM，`temperature=0`；原模型
`qwen3.5-wsp:0.8b` 的 ID（`800ef9e61f48`）与 GGUF sha256 前后逐字节一致（证据在
`experiments/model/original-*` 与 `after-*`）。真 LoRA 的边界写在
`experiments/model/lora-feasibility.txt`：本机只有 Q4_K_M GGUF、无训练工具链、ollama 不训练，
至少还要 4.5 GB 下载 + HF→GGUF 转换，本次没走。

> 结论：0.8B 当「槽位选择器」和「片段写手」都可用，但当**语义裁判**判别力不足
> （4 个探针只中 1 个，见 `judge-reliability.txt`）——所以流水线的语义层只做粗筛，
> 真值以执行过滤（编译/测试/lint）为准。

## 决策路由：`nlz fill`

```bash
python -m nlz fill examples/todo.nlz -o decisions.json --choice-model qwen3.5-wsp:0.8b
python -m nlz fill examples/fragment.nlz -o decisions.json --fragment-model nlz-frag:v1
```

来源优先级：**说明书里写死 > decisions 文件 > 模型**。每个来源失败只记一笔、交给下一个，
**不重试**（0007 实测：报错回灌 2 轮仍 0/9）。全都填不上就 `E_SLOT`，并把「该问什么」写出来：

```text
没有决策来源能填满这些槽位（还没开始展开）：
  路由 —— 追问：接口路由前缀用哪个？（可选：A=/tasks；B=/todos；C=/items）
  各来源的尝试：
    [choice-model] 填了 0 个，问题：E_SLOT: 模型返回 HTTP 404：model not found
```

> 片段槽有额外一层：`nlz tasks` 会从「2xx 放过 vs 4xx 拒绝」的用例归纳一行**条件 hint**
> （空值 / 字符串长度 / 数值区间 / 等值枚举 / 布尔互斥 / 合取；归纳不出来就写
> 「无法从用例归纳」，不硬凑），放进 `schema.properties.<片段槽>.hint` 与 questions。
> `nlz fill --fragment-model` 和 `scripts/fill_fragment.py` 都优先用它；模型只负责把条件
> 落成合法函数体，门禁仍是唯一裁判。为什么不让模型自己归纳：0.8B 会编字段、写反、
> 或只实现一半（实测见 `docs/FRAGMENT-TUNING.md` 第 10 节）。

## 多模块产物与显式宏

产物不再是一个大 `main.py`，而是四个模块：

```text
src/main.py     应用入口：只做装配（挂 router）
src/models.py   每个实体的 In/Out 模型 + 可写列
src/routes.py   每个实体一个 APIRouter：CRUD + 规则校验（+ 可选片段）
src/db.py       sqlite 通用存储层（表名/字段由调用方传）
```

说明书可以显式绑定宏版本：

```text
包 shop
栈 py/fastapi/sqlite
用 crud-fa@1        # 模板 meta 声明了 crud-fa@1；不一致就 E_MACRO
```

`manifest.json` 记 `macro: {name, version, explicit}`；不写 `用` 时 `explicit: false`，
仍然沿用 `栈` 的隐式选择（向后兼容）。当前只做声明与版本校验，宏库本身还没做。

## 许可与出处

- **许可**：MIT（见 [LICENSE](LICENSE)）——可自由使用、修改、再分发，保留版权与许可声明即可。
- **出处水印**：每个生成文件首行带「模板锁 `<sha256 前 12 位>`」，`manifest.json` 记宏名/版本与锁指纹，
  `map.json` 记逐行来源。水印是出处标记，**不限制使用**，也不改变产物归属（产物是你的）。
- **作者与开发方式**：见 [AUTHORS.md](AUTHORS.md)（与 DSH 编码 agent 协作，能力以可复跑测试为准）。

## 当前限制

- **多实体**：支持多个 `实体`，但要给每个实体写 `路由 <实体> = /路径`，规则/测试要带实体名；
  多实体不支持片段槽，也不允许 `槽 路由`。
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
