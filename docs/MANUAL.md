# NLZ 学习手册（从 0 到能交付）

这份手册面向第一次用 NLZ 的人：不要求先读完全部文档，按顺序做完就能得到
「一份说明书 → 一个过门禁、可追溯的工程 → 一个可重建的程序包」。

- 想先看概念：§2；想直接跑：§1；想搞清错误：§10；想做模板/分发：§8。
- 语言细节：[GRAMMAR.md](GRAMMAR.md)；GUI：[§9](#9-网页工作台nlz-gui)；程序 zip：[THREE-PRODUCTS.md](THREE-PRODUCTS.md)。

---

## 1. 十分钟跑通

```bash
# 安装（任选其一）
pipx install git+https://github.com/mangbo-min/NLZ-Natural-Language-Zip

# 或者不安装：浏览器打开 Codespaces（README 顶部徽章）
```

新建一个空目录，写 `todo.nlz`：

```text
包 todo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
槽 路由 = /todos
槽 错误语言 = zh
规则 任务.title为空 -> 400 "标题不能为空"
测试 POST /todos 带 title="" 期望 400
测试 POST /todos 带 title="买菜" 期望 201
测试 GET /todos 期望 200
测试 GET /todos/999 期望 404
```

跑：

```bash
nlz lock
nlz build todo.nlz -o out
nlz audit --out out
cd out && python -m pytest -q && cd ..
```

你应该看到 `ok: 已生成 out`、`可追溯 ... 100.0%`、产物测试全过。

---

## 2. 五个概念

| 概念 | 一句话 | 在哪看 |
| --- | --- | --- |
| **说明书 `.nlz`** | 用八条语句描述「要什么」 | [GRAMMAR.md](GRAMMAR.md) |
| **模板 `templates/<栈>/`** | 把「说明书 + 决策」渲染成某语言工程的 codec | [TEMPLATE-AUTHORING.md](TEMPLATE-AUTHORING.md) |
| **模板锁 `templates.lock`** | 模板版本号（每个模板文件的 sha256） | `nlz lock` 生成 |
| **决策 `decisions.json`** | 槽位的答案（字母或 ≤4 行片段） | `nlz slots` / `nlz fill` |
| **门禁 + 溯源** | 产物必须真编译/真测试；每行可追回说明书 | `nlz audit` / `nlz explain` |

关键顺序：**先 lock，再 build**。锁不存在或模板改了没重锁，会直接 `E_LOCK`。

---

## 3. 八条语句速查

```text
包 todo                          # 包名
栈 py/fastapi/sqlite             # 用哪套模板
用 crud-fa@1                     # 可选：显式宏引用（要匹配模板声明）
实体 任务: id:int, title:str     # 字段类型只有 int/str/bool/float
路由 任务 = /todos               # 多实体必写；单实体可省略（用槽/默认）
槽 路由 = ?                      # ? = 委托给决策文件/模型
规则 任务.title为空 -> 400 "…"   # 只支持 str 字段为空
测试 任务 POST /todos 带 title="" 期望 400
```

用 `nlz check spec.nlz` 先验证语法；报错会给 `文件:行`。

---

## 4. 槽位与决策

```bash
nlz slots todo.nlz
```

输出里 `delegated: true` 的槽必须给决策：

```bash
# 手写
echo '{"路由": "/todos"}' > decisions.json
nlz build todo.nlz -o out --decisions decisions.json

# 或让本地小模型只回字母
nlz slots todo.nlz > slots.json
python scripts/fill_with_model.py slots.json -o decisions.json --model qwen3.5-wsp:0.8b
```

片段槽（`槽 校验片段 = ?`）的决策值是**函数体**（≤4 行），由模板插进生成的校验函数里；
模型写的片段仍要过门禁，不合格就构建失败。

---

## 5. 多实体

```text
实体 商品: id:int, name:str, price:int=0
实体 订单: id:int, note:str
路由 商品 = /products
路由 订单 = /orders
规则 商品.name为空 -> 400 "商品名不能为空"
测试 商品 POST /products 带 name="" 期望 400
测试 订单 POST /orders 带 note="尽快" 期望 201
```

规则/测试要带实体名；路由全局唯一、不能以 `/` 结尾。多实体暂不支持片段槽。

---

## 6. 审计与溯源

```bash
nlz audit --out out --sample 8      # 100% 才算对
nlz explain src/routes.py:19 --out out
```

`explain` 会给出「产物行 ← 模板行 ← 说明书行」。`map.json` 里还有每个文件的 sha256，
所以「行数不变的内容篡改」（改状态码、CRLF、BOM）也会被 audit 抓住。

---

## 7. 程序 zip（模板在客户端）

```bash
nlz-archive pack todo.nlz --decisions decisions.json -o todo.nlzpkg
nlz-archive verify todo.nlzpkg
nlz-archive unpack todo.nlzpkg -o out
```

- 包里只有：说明书、决策、`templates.lock`（+ 可选模板）；
- 解压需要**同版本的本地模板**——模板是客户端 codec，不在包里（除 `--embed-templates`）；
- 解压会逐文件比对 sha256，不一致直接报错，不会给你一个「差不多」的工程。

实测：todo 的说明书+决策 498 字节 → 6,939 字节代码（13.9×；同代码 gzip 3.0×）。

---

## 8. 模板在客户端：新模板怎么「上传」和共享

模板不是服务端资源，**每个客户端自己持有**；分发就是 git：

1. 在 `templates/<新栈>/` 写 `meta.json` + `.tpl`（参考 [TEMPLATE-AUTHORING.md](TEMPLATE-AUTHORING.md)）；
2. 在 `src/nlz/expand.py` 的 `STACKS` 登记栈名；
3. `python -m nlz lock` 生成/更新 `templates.lock`；
4. `git add templates/ templates.lock src/nlz/expand.py && git commit && git push`；
5. 其他人 `git pull` 后跑一次 `nlz lock`（或确认锁已更新），即可构建/解包；
6. 归档只记录 `lock_sha256`——**锁就是 codec 版本号**。锁对不上时：
   - 要么拿到同版本模板（`git checkout <tag/commit>` + `nlz lock`）；
   - 要么用 `--embed-templates` 的自包含包。

版本化建议：给模板打 tag（如 `templates-0.3.0`），并在 README/发布说明里写清
「本版模板锁 hash」。常用命令：

```bash
nlz templates new templates/x-stack --stack x/stack --name demo   # 生成空骨架
nlz templates list                  # 装了哪些栈、锁状态、指纹
nlz templates verify                # 与 templates.lock 的差异
nlz templates fingerprint --json    # 记录指纹
nlz templates dups --threshold 0.3  # 跨栈查重（模板多了防复制粘贴）
nlz templates install <git-url>@<rev> --only <目录名>  # 从 git 装模板
```

规范细节（meta.json 契约、生成机制、查重口径、验收线）见 [TEMPLATE-SPEC.md](TEMPLATE-SPEC.md)。

---

## 9. 网页工作台：`nlz gui`

```bash
nlz gui --dir .            # 自动打开 http://127.0.0.1:<随机端口>/
nlz gui --dir . --port 8801 --no-open
```

- 左侧：工作区里的 `.nlz` 文件；中间：说明书 / 决策两个编辑区；
- 顶部：`check / slots / lock / build / audit / explain`，以及「删除输出目录」；
- 底部：命令真实输出（失败就是失败）；
- 只监听 `127.0.0.1`，所有文件读写限制在 `--dir` 内；不做任何联网。
- 模板仍是客户端的：GUI 不打包模板，build 用本机 `templates.lock`。

![NLZ GUI](gui.png)

---

## 10. 常见错误与排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `E_LOCK: 模板未锁定` | 当前目录没有 `templates.lock` | `nlz lock` |
| `E_LOCK: 模板与 lock 不一致` | 模板改了没重锁 / 版本不同 | 确认模板版本后 `nlz lock` |
| `E_SLOT: 槽位 ... 不在选项里` | 决策值不合法 | `nlz slots` 看可选项 |
| `E_SLOT: 需要 filler 给出决策` | 有 `?` 槽没给决策 | 加 `--decisions` 或 `nlz fill` |
| `E_GATE: ... 没通过门禁` | 产物没编译过/测试失败 | 看门禁尾部输出；先 `nlz check` |
| `E_WRITE: 输出目录已存在` | `-o` 目录已存在 | 删掉或换目录（GUI 有删除按钮） |
| `E_READ: 说明书不是 UTF-8` | 文件编码不对 | 存成 UTF-8（BOM 可以） |
| `explain` 报 `E_MAP` | 查的是编译产物或行号越界 | 只查模板展开的文件 |

调试顺序：`check` → `slots`/决策 → `lock` → `build` → `audit` → `explain`。

---

## 11. 一个完整的 TODO 练习

1. 用 §1 的 spec 构建，跑产物测试；
2. 加一条规则 `规则 任务.title为空 -> 400 "标题不能为空"` 与对应测试，重跑；
3. 加一个字段 `priority:int=0`，观察 `nlz explain` 指向的说明书行；
4. 改成多实体（任务 + 标签），补 `路由`；
5. `nlz-archive pack` 打包，删掉 `out`，再 `unpack` 验证逐字节一致；
6. 故意改坏一行测试期望，确认门禁拦住且目标目录不出现。

做完这六步，你已经覆盖了日常 90% 的用法。

---

## 12. 下一步

- 让 AI 助手接入：`nlz-mcp`（设计中，见 [THREE-PRODUCTS.md](THREE-PRODUCTS.md)）；
- 新增栈：`docs/TEMPLATE-AUTHORING.md`；
- 调小模型：`docs/MODEL-FILLER.md`、`docs/FRAGMENT-TUNING.md`；
- 数字与基准：`docs/ACCURACY.md`、`docs/COMPRESSION.md`。
