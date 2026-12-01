# 两个产品：编译器 / 工具

NLZ 内核（`src/nlz/` 的 parse / expand / gate / audit）之上有两个对外产品。
一个负责「写程序」，一个负责「把能力接进 AI 工具链」。

```text
                 ┌───────────────────────────┐
                 │  nlz-core（内核，本仓库）  │
                 │  parse · expand · gate    │
                 └──────────┬────────────────┘
                   ┌────────┴────────┐
                   ▼                 ▼
             ① 编译器            ② 工具
             nlz                 DSH 插件 / MCP
             说明书 → 工程       把能力暴露给 AI/IDE
```

---

## ① 编译器：`nlz`（现有主体）

写说明书，得到过门禁、可逐行溯源的工程。

```bash
nlz --version
nlz check spec.nlz          # 只解析
nlz slots spec.nlz          # 看槽位题面
nlz fill spec.nlz -o decisions.json
nlz build spec.nlz -o out --decisions decisions.json
nlz audit --out out         # 逐行对账，必须 100%
nlz explain src/routes.py:19 --out out
nlz gui --dir .             # 本地网页工作台
```

- 14 个栈（Python×2 / Node / TS / Rust / Go / Java / .NET / C / C++ / canvas
  + 三个共享库目标 C-DLL / C++-DLL / .NET classlib）；
- 门禁真跑，失败不落盘；`map.json` 记录每行来源与每个文件的 sha256；
- `templates.lock` 锁住模板版本，保证同一说明书在同一锁下可复现；
- 生成倍率：todo 12 行说明书 → 240 行代码（20.0×）；小模型只写 498 字节 → 6,939 字节代码（13.9×）。
  这是「说明书 → 产物」的倍率，**不是**和 zip 比体积。
- 模板作者手册：`docs/TEMPLATE-AUTHORING.md`。

产品化方向：保持「薄 CLI + 稳定错误码 + 可安装 wheel」；说明书语言冻结在八条语句，
新增能力优先走模板与槽位，而不是扩语言。

---

## ② 工具：DSH 插件 / MCP（插件已存在，MCP 待做）

目标：让 AI 助手/IDE 直接调用 NLZ，而不是让模型直接写代码。

已有：`dsh-plugin/`（`nlz_check` / `nlz_build` / `nlz_tasks` / `nlz_explain`）。

计划：`nlz-mcp` —— 一个 stdio MCP server，暴露同样的能力：

| 工具 | 作用 | 安全边界 |
| --- | --- | --- |
| `nlz_check` | 解析并返回 Spec 摘要/报错（带行号） | 只读，不写盘 |
| `nlz_slots` / `nlz_tasks` | 返回槽位题面或结构化任务包 | 只读 |
| `nlz_build` | 构建到指定目录（跑门禁） | 输出目录必须不存在；失败不落盘 |
| `nlz_audit` / `nlz_explain` | 对账 / 查某行来源 | 只读 |

接入形态：Claude Desktop / Cursor / 任何 MCP 客户端；DSH 插件继续保留（原生 UI/工作流）。

---

## 已移除：程序 zip（`nlz-archive`，v0.4.0）

曾经做过一版「把程序压成说明书」的产品：`.nlzpkg` 里只放 `spec.nlz` + `decisions.json` +
`templates.lock` + 产物哈希，解包时用模板重建出逐字节相同的工程。已删除，原因如实记录：

| 实测（todo，同一份产物） | 字节 |
| --- | ---: |
| NLZ 包 `.nlzpkg` | 7,385 |
| 同目录 `zip -9` | **7,231** |

- **体积上不占优**：包更小的是 zip；
- **适用范围极窄**：只有「模板能重建的程序」才有意义，Minecraft、OpenCV、任意别人的仓库一律 N/A；
- 对真实大仓库，字节压缩的上限就在 zip 那：OpenCV 源码 `zip -9` 4.39×，整棵工作树 1.84×。

保留下来的是 `templates.lock`：它保证「同一说明书 + 同一模板 = 同一产物」，
这和打包无关，是编译器本身的可复现机制。

---

## 仓库布局

```text
src/nlz/           内核 + CLI（nlz）
templates/         14 套模板（codec）
docs/              语法、基准、生成倍率、模板作者手册、FAQ、产品边界
scripts/           验收 / 基准 / 演示
```

如果将来真的要拆：`nlz-core`（PyPI 内核）、`nlz`（编译器 CLI）、`nlz-mcp`（MCP server）
各自独立发布，模板以版本化 codec 包分发。

---

## 路线图（按价值排序）

1. **`nlz-mcp` MVP**：stdio + 5 个工具，先用本仓库模板；补 MCP 客户端冒烟。
2. **模板 registry / codec 版本包**：`templates/<stack>/` 打版本包，解决「三年后还能不能复现」。
3. **语言最小扩展**：多实体片段槽、escape/patch 语句（只加能过门禁的）。
4. **跨平台确定性矩阵**：CI 上补 Linux/macOS 的 rebuild 比对。
5. **批量生成/摊销工具**：同一说明书生成 N 个应用，量边际成本（现在只能用脚本做）。

## 诚实结论

- 生成倍率只对「模板能重建的形状」成立，不是通用压缩；
- 和 zip 比体积，NLZ 输；和「大模型直接写代码」比可审计性，NLZ 赢；
- 价值在**可审计、可复现、多栈**，受众是需要可审计生成的团队/agent，不是普通开发者；
- 找不到这样的受众，它就只是一个研究/教学项目——这也是一个可接受的结局。
