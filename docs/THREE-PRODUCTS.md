# 三个产品：程序 zip / 编译器 / 工具

NLZ 现在可以拆成三个对外产品，共用同一个内核（`src/nlz/` 的 parse / expand / gate / audit）。
三者边界清晰：一个负责「存储程序」，一个负责「编写程序」，一个负责「接入 AI 工具链」。

```text
                    ┌───────────────────────────────┐
                    │  nlz-core（内核，本仓库 src/） │
                    │  parse · expand · gate · audit │
                    └───────────┬───────────────────┘
          ┌─────────────────────┼─────────────────────────┐
          ▼                     ▼                         ▼
  ① 程序 zip              ② 编译器                  ③ 工具
  nlz-archive             nlz                      nlz-mcp / DSH 插件
  .nlzpkg ↔ 工程          说明书 → 工程            把能力暴露给 AI/IDE
```

---

## ① 程序 zip：`nlz-archive`（已实现 MVP）

**一句话**：把程序「压缩」成说明书 + 决策 + 模板锁；解压时用模板（codec）重建出逐字节相同的工程。

```bash
# 压缩（默认先真构建一次，记录每个产物文件的 sha256）
nlz-archive pack examples/todo.nlz --decisions examples/decisions.json -o todo.nlzpkg

# 解压重建（逐文件比对 sha256，不一致就报错）
nlz-archive unpack todo.nlzpkg -o out

# 只验证「这个包还能不能重建出一模一样的东西」
nlz-archive verify todo.nlzpkg

# 看清单（栈、哈希、压缩比、产物清单）
nlz-archive info todo.nlzpkg
```

### 包格式（zip / deflate）

| 成员 | 内容 |
| --- | --- |
| `archive.json` | 清单：format/version、栈、包名、spec/decisions/lock 的 sha256、产物清单与哈希、压缩比 |
| `spec.nlz` | 说明书原文（逐字节） |
| `decisions.json` | 决策（可选，逐字节） |
| `templates.lock` | 模板锁（codec 版本 + 每个模板文件哈希） |
| `templates/**` | 可选：`--embed-templates` 把模板一起塞进来（自包含，但大） |

### 为什么它能「更激进」

以本仓库两个真实样例（`scripts/` 可复跑）：

| 样例 | 代码字节 | gzip 后 | NLZ 核心（说明书+决策） | 代码/核心 | 代码/gzip |
| --- | ---: | ---: | ---: | ---: | ---: |
| todo | 6,939 | 2,320（3.0×） | **498 字节** | **13.9×** | 3.0× |
| tetris | 32,130 | 8,086（4.0×） | **286 字节** | **112×** | 4.0× |

- **按「每个程序实际要保存的输入」算，NLZ 比 gzip 少存 4.7–8×**（todo 498 vs 2,320；tetris 286 vs 8,086）。
- 而且存下来的是**可编辑的意图**（改一行说明书就改行为），不是不可读的压缩流。
- 但注意：**带模板锁的完整包并不小**（todo 6,017 字节、tetris 5,663 字节），
  因为锁要携带 codec 身份（93 个模板文件的哈希）。锁是「解压器版本号」，不是程序内容。
- `--embed-templates` 的包比代码还大（todo 135 KB vs 47 KB），那是把工具链也装进去了，不该拿来比压缩比。

### 模板在客户端（git 就是 registry）

包默认**不携带模板**：模板是客户端 codec，`templates.lock` 只是它的版本号。

- 新增模板：写 `templates/<栈>/` → `nlz lock` → `git commit/push`（可用 `nlz templates new` 生成骨架）；
- 其他人：`git pull`（+ 确认锁一致）后就能构建/解包；
- 本机管理：`nlz templates list/verify/fingerprint/dups/install`，规范见 `docs/TEMPLATE-SPEC.md`；
- 锁对不上：`E_LOCK`，不会静默生成「看起来差不多」的工程；
- 自包含分发：`--embed-templates`，或未来 `nlz-templates` 版本包 + registry。

长期可解压性的关键不是归档格式，而是**codec 能不能按 lock hash 找回来**。
这也是路线图里「模板 registry / codec 包」排在第二位的原因。

### 保证与边界

- **保证**：同包 + 同模板版本 + 同工具链 ⇒ 逐字节相同（`unpack` 会逐文件比对并拒绝不一致）；
  篡改包内任一字节会被 sha256 拒绝；`--embed-templates` 的包可脱离本地模板重建。
- **依赖 codec**：包不存模板，解压需要对应版本的 `templates/`；`templates.lock` 就是版本号，
  版本对不上直接 `E_LOCK`，不会静默生成一个「看起来差不多」的程序。
- **只覆盖模板能表达的形状**：CRUD 资源、扁平字段、单条「str 为空 → 4xx」规则。
  超出这个形状，说明书根本写不出来——这是「激进」的代价，不是实现缺陷。
- **不是通用压缩器**：不能拿它压任意文件；它只压「能用本仓库模板重建的程序」。

---

## ② 编译器：`nlz`（现有主体）

对开发者：写说明书，得到过门禁、可逐行溯源的工程。

```bash
nlz --version
nlz check spec.nlz          # 只解析
nlz slots spec.nlz          # 看槽位题面
nlz fill spec.nlz -o decisions.json
nlz build spec.nlz -o out --decisions decisions.json
nlz audit --out out         # 逐行对账，必须 100%
nlz explain src/routes.py:19 --out out
```

- 14 个栈（Python×2 / Node / TS / Rust / Go / Java / .NET / C / C++ / canvas + 三个共享库目标 C-DLL / C++-DLL / .NET classlib）；
- 门禁真跑，失败不落盘；`map.json` 记录每行来源与文件 sha256；
- 模板作者手册：`docs/TEMPLATE-AUTHORING.md`。

产品化方向：保持「薄 CLI + 稳定错误码 + 可安装 wheel」；说明书语言冻结在八条语句，
新增能力优先走模板与槽位，而不是扩语言。

---

## ③ 工具：DSH 插件 / MCP（插件已存在，MCP 待做）

目标：让 AI 助手/IDE 能直接调用 NLZ，而不是让模型直接写代码。

已有：`dsh-plugin/`（`nlz_check` / `nlz_build` / `nlz_tasks` / `nlz_explain`）。

计划：`nlz-mcp` —— 一个 stdio MCP server，暴露同样的能力：

| 工具 | 作用 | 安全边界 |
| --- | --- | --- |
| `nlz_check` | 解析并返回 Spec 摘要/报错（带行号） | 只读，不写盘 |
| `nlz_slots` / `nlz_tasks` | 返回槽位题面或结构化任务包 | 只读 |
| `nlz_build` | 构建到指定目录（跑门禁） | 需要输出目录不存在；失败不落盘 |
| `nlz_audit` / `nlz_explain` | 对账 / 查某行来源 | 只读 |
| `nlz_pack` / `nlz_verify` | 程序 zip 的打包与校验 | 只写指定 `.nlzpkg` |

接入形态：Claude Desktop / Cursor / 任何 MCP 客户端；DSH 插件继续保留（原生 UI/工作流）。

---

## 仓库布局（现在与以后）

现在（单仓库、共享内核，最快）：

```text
src/nlz/           内核 + CLI（nlz）+ 归档（nlz-archive）
templates/         11 套模板（codec）
docs/              语法、基准、压缩、模板作者手册、FAQ、三产品方案
scripts/           验收 / 基准 / 演示
```

以后（如果三个产品各自有用户，再拆）：

- `nlz-core`（PyPI 包，内核）← 三个产品都依赖；
- `nlz`（编译器 CLI）、`nlz-archive`（程序 zip）、`nlz-mcp`（MCP server）各自独立发布；
- `nlz-templates`（版本化 codec 包 + registry）：程序 zip 长期可解压的关键；
  归档里只存 `template:<name>@<lock hash>`，解压时按 registry 拉取对应 codec。

在模板 registry 出现之前，**程序 zip 的长期可解压性依赖本仓库的模板版本**；
这是当前最需要在文档里讲清楚的限制。

---

## 路线图（按价值排序）

1. **`nlz-mcp` MVP**：stdio + 6 个工具，先用本仓库模板；补 MCP 客户端冒烟。
2. **模板 registry / codec 包**：`templates/<stack>/` 打版本包，归档记录 codec 引用；
   解决「三年后还能解压」的问题。
3. **`nlz-archive` 增强**：`--from-git`（直接打包某个仓库的 spec）、归档签名（可选）、
   多程序归档（一个包多份 spec）。
4. **语言最小扩展**：多实体片段槽、escape/patch 语句（只加能过门禁的）。
5. **跨平台确定性矩阵**：CI 上补 Linux/macOS 的 rebuild 比对。

## 诚实结论

- ① 的「激进」来自**不存程序，只存意图 + codec 版本**，代价是 codec 依赖与形状限制；
- ② 是现有主体，价值在「可审计、可复现、多栈」；
- ③ 是放大器：让 AI 生成的东西从「看起来对」变成「过门禁、可追溯」。
