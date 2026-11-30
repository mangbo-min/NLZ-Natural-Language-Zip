# 模板规范（TEMPLATE-SPEC）

模板（codec）是 NLZ 的核心资产：**同一份说明书 + 同一套模板 ⇒ 同一个工程**。
这份文档定义模板的生成机制、目录契约、版本与分发、校验与查重——写新栈或改旧栈之前先读它。

配套：[TEMPLATE-AUTHORING.md](TEMPLATE-AUTHORING.md)（怎么写出第一套模板）、[GRAMMAR.md](GRAMMAR.md)（说明书语言）。

---

## 1. 生成机制（生命周期）

```text
nlz templates new templates/x-stack --stack x/stack --name demo
        │  （生成 meta.json + main.txt.tpl + README + examples/demo.nlz + scripts/accept_demo.sh）
        ▼
实现模板（拆成多个 .tpl / 写 gates / 写 slots）
        ▼
登记栈名：src/nlz/expand.py 的 STACKS = {"x/stack": "x-stack", ...}
        ▼
python -m nlz lock                       # 写 templates.lock（codec 版本号）
        ▼
python -m nlz build examples/demo.nlz -o .tmp/x-demo
python -m nlz audit --out .tmp/x-demo --sample 8     # 必须 100%
bash scripts/accept_demo.sh                          # 验收脚本
        ▼
nlz templates verify    # 本机模板与锁一致
nlz templates dups      # 与现有模板查重（防复制粘贴）
nlz templates fingerprint --json   # 记录指纹
        ▼
git add templates/ src/nlz/expand.py templates.lock examples/ scripts/
git commit && git push               # 分发 = git
```

规则：

1. **模板是代码**：`nlz build` 会执行 `meta.json` 里的 `gates`，并嵌入模板内容。
   只从可信来源安装模板（见 §6 安全）。
2. **一栈一目录**：`templates/<目录名>/`；目录名进锁、进归档的 `template` 字段，改名等于换 codec。
3. **模板文件一产物一文件**：`models.py.tpl` / `routes.py.tpl` / `main.py.tpl` / `test_api.py.tpl` …，
   不写「一个 .tpl 生成整个工程」的大模板。
4. **确定性**：模板里不许出现时间、随机数、环境探测；需要变化就开槽位。
5. **改模板必重锁**：`nlz lock` 与模板改动同一个 commit；否则 `build`/`unpack` 会 `E_LOCK`。

---

## 2. 目录契约

```text
templates/<目录名>/
├── meta.json          必需：栈声明、产物映射、门禁、槽位、宏
├── *.tpl              必需：至少一个产物模板
├── README.md          建议：这栈的语义/限制/工具链
└── NOTICE.md          可选：用了 MIT/BSD/Apache 代码时写来源与许可证
```

模板文件名只允许 `[A-Za-z0-9._-]`，**不能带子目录**；`outputs[].to` 必须是相对 posix 路径。

---

## 3. `meta.json` 契约

```jsonc
{
  "stack": "py/xxx",                    // 仅供人看；真正生效的是 STACKS 映射
  "macro": {"name": "crud-xxx", "version": 1},   // 可选：`用 crud-xxx@1` 的声明
  "outputs": [                          // 必需：模板文件 → 产物路径
    {"from": "main.py.tpl", "to": "src/main.py"}
  ],
  "gates": [                            // 必需：真门禁（离线、可重复）
    {"name": "compile", "command": ["python", "-m", "compileall", "-q", "src"]},
    {"name": "test", "command": ["python", "-m", "pytest", "-q"]}
  ],
  "slots": {                            // 可选：choice / fragment
    "路由": {"question": "路由前缀？", "default": "/items",
             "options": [{"letter": "A", "value": "/items", "label": "/items", "when": "默认"}]}
  },
  "build_outputs": ["dist/*.js"],       // 可选：门禁生成的编译产物（不参与逐行溯源）
  "ignores": ["实体"]                    // 可选：本栈不消费的语句，写了就 E_SLOT
}
```

硬校验（引擎执行，违反即失败）：

| 规则 | 失败形态 |
| --- | --- |
| `outputs[].to` 相对、无 `..`、无盘符、非 `.` | `E_SLOT` |
| `from` 文件存在、文件名合法 | `E_SLOT` |
| `gates[].command` 非空数组 | `E_GATE` |
| `slots` 是对象；槽名不含空格/`=`/引号 | `E_SLOT` |
| `gates: []` 表示**零门禁**（`null`/缺省才回落默认 compileall） | — |
| `build_outputs` 是字符串数组、相对、无 `..` | `E_SLOT` |
| `ignores` 是字符串数组 | `E_SLOT` |

门禁约定：**不联网**、依赖本机预装；总耗时目标 <10s（C#/Rust 冷编译可放宽）。
`python` 会被引擎替换成当前解释器，`pytest` 替换成 `python -m pytest`。

---

## 4. 模板语法契约

| 写法 | 含义 |
| --- | --- |
| `{{包}}` `{{栈}}` `{{模板锁}}` | 标量；`模板锁` 必须出现在产物首行注释 |
| `{{#entities}}…{{/entities}}` | 按实体重复，内部可嵌 `fields` / `rules` / `tests` |
| `{{片段:槽名}}` | 片段槽，必须单独占一行且带缩进；由 `fallback` 兜底 |

语言中立占位符（非 Python 栈必须用）：`{{kind}}` `{{default_value_json}}` `{{sample_json}}`
`{{body_json}}` `{{message_json}}` `{{route_json}}` `{{missing_message_json}}`。
Python 栈可用 `{{type}}` `{{default}}` `{{sample}}` `{{body}}` `{{kwargs}}`。

---

## 5. 版本、锁与分发

- `templates.lock` = `{相对路径: "sha256:..."}`，外加 `version`；**锁 hash 就是 codec 版本**。
- 归档（程序 zip）只记 `lock_sha256`；解压要求本地模板与锁一致，否则 `E_LOCK`。
- 分发 = git：
  - 新模板：提交 `templates/` + `STACKS` + `templates.lock`；
  - 使用者：`git pull`；或 `nlz templates install <git-url>[@rev] [--only 目录名]`；
  - 长期可解压：给模板打 tag（如 `templates-0.3.0`），发布说明里写锁 hash；
    将来用 `nlz-templates` 版本包 / registry 自动化（见路线图）。
- 改模板不重锁 = 破坏可复现性；`nlz templates verify` 会列 added/missing/changed。

---

## 6. 校验与查重

```bash
nlz templates list                  # 栈/文件/行/锁状态/指纹
nlz templates verify                # 与 templates.lock 的差异
nlz templates fingerprint --json    # 每栈内容指纹（记录到发布说明）
nlz templates dups --threshold 0.3  # 跨栈重复度
```

查重口径：

- **行 shingle**：每 5 行（去空行/注释、压缩空白）一个 shingle，栈内取集合，栈间 Jaccard；
  默认阈值 **0.3**，超过就列出来；数值只是提示，最终人看 diff。
- **全等文件**：跨栈内容 sha256 相同的 `.tpl` 直接列出（复制粘贴的最强信号）。
- 已知边界：查重是文本级，不做 AST/语义等价；不同语言模板天然相似度低；
  0.3 在 14 栈上只剩「有意复用」的几对：`c/dll↔c/socket` 0.716、`cpp/dll↔cpp/socket` 0.638、
  `dotnet/classlib↔dotnet/http` 0.361——同语言共用 JSON/存储/校验核心，差异在传输层。
  这类相似是预期内的，压下去需要模板 include（路线图第 2 条）；其它跨语言对 ≈0。

模板多了以后的动作：

1. 相似对 → 抽公共 `.tpl` 片段（引擎目前不支持 include，需先加 include 机制）；
2. 全等文件 → 抽成共享模板目录，或由构建期复制（进锁）；
3. 查重结果写进 CI（阈值可先宽松，防回归）。

---

## 7. 验收线（新栈 Definition of Done）

- `nlz templates verify` 通过；
- `nlz build examples/<name>.nlz` 通过（门禁真跑）；
- `nlz audit` 100% 可追溯；
- 同说明书两遍构建逐字节一致；
- `scripts/accept_<name>.sh` 覆盖：lock → build → audit → 真跑产物测试 → 确定性比对；
- `nlz templates dups` 无未解释的高相似对；
- 文档：`templates/<目录>/README.md` 写清语义、工具链、限制；
- `templates.lock` 与模板改动在同一 commit。

---

## 8. 路线图

1. `nlz templates dups` 进 CI（阈值先 0.5，再收紧）；
2. 模板 include / 公共片段（减少跨栈复制）；
3. `nlz-templates` 版本包 + registry（按 `lock hash` 拉取 codec，解决长期解压）；
4. AST / 结构级查重（文本 shingle 的下一步）。
