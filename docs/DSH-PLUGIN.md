# NLZ 的 DSH 插件：`nlz_check` / `nlz_build`

把 NLZ 的 CLI 包成 DSH 动态工具，会话里直接调，不用敲 `python -m nlz`。

包在仓库的 [`dsh-plugin/`](../dsh-plugin/)，通过 `link:` 装进 desktop profile
（软链，改代码不用重装；但本机 `module-comparison` 不可比，**改完要重启 DSH** 才生效）。

## 包结构

```text
dsh-plugin/
  package.json        ESM；main→host.js；dsh.bundle.patch→cordis.patch.yml
  cordis.patch.yml    insert: [{id: dsh-plugin-nlz, name: dsh-plugin-nlz}]
  host.js             name / inject: ['tools'] / apply(ctx)；注册四个工具（check/build/tasks/explain）
```

三条纪律（照着 `dsh-taskboard` 的事故记录来的）：

1. **`dependencies` 里不写 `@deepseek-ai/*`**。随 dsh 出货的包只能由 dsh 安装目录解析；
   profile 里多一份 npm 镜像会遮蔽 base 层，症状是「所有工具调用崩」而不是「插件坏了」。
2. 需要 `defineTool` 时自带一份结构兼容实现（参数编译 + 校验），只吃 `ctx.tools` 这个运行时 seam。
3. 工具必须声明 `output: { schema, render }` —— 注册表在激活时检查，缺了会报
   `tool "nlz_check" must declare output { schema, render, presentationMeta? }`。

## 工具

| 工具 | 参数 | 行为 |
|---|---|---|
| `nlz_check` | `file`（必填）、`cwd`（可选） | 跑 `python -m nlz check <file>`，返回摘要 / 退出码 / stderr |
| `nlz_build` | `file`（必填）、`out`（必填）、`decisions`（可选）、`cwd`（可选） | 跑 `python -m nlz build …`，门禁失败时返回分层摘要，产物目录不会出现 |
| `nlz_tasks` | `file`（必填）、`decisions`（可选）、`cwd`（可选） | 跑 `python -m nlz tasks …`，返回任务包（schema/evidence/questions） |
| `nlz_explain` | `target`（必填，`文件:行`）、`out`（可选）、`cwd`（可选） | 跑 `python -m nlz explain …`，返回模板行 + 说明书行 + 槽位 |

`cwd` 默认是插件所在仓库（`host.js` 往上两级），也可以用环境变量 `NLZ_REPO` 覆盖；
Python 解释器默认 `python`，可用 `NLZ_PYTHON` 覆盖。

## 安装与生效

```bash
# 已执行：plugin_manager install_bundle，target = link:<你的仓库>/dsh-plugin
# 等价 CLI（本机 dsh 不在 PATH，未验证）：
dsh plugin --profile desktop add link:<你的仓库>/dsh-plugin
```

装完返回 `application: failed` 并带诊断，本机踩了两层，记下来：

1. `tool "nlz_check" must declare output { schema, render }` —— 注册表在激活时检查，补上即可。
2. `TypeError: Cannot read properties of undefined (reading 'layers')` —— **不是 output 的问题**。
   栈指向 `dsh-tools/lib/index.js:441` 的 `this.layers.effect(...)`：宿主里 `register` 是
   service 方法，内部依赖 `this`。如果写成 `const register = ctx.tools.register; register(tool)`，
   `this` 就丢了，报出的却是「reading 'layers'」。必须 `ctx.tools.register(tool)` 直接调用
   （或 `bind`）。

排查手段（本机验证过）：`~/.dsh/logs/desktop-next.log` 里有完整栈；`dsh-tools` 在
`app.asar` 里，可用 asar 头部（4 字节长度前缀 + JSON header）直接解析出源文件对照，
不用装 asar 工具。

改代码后 `set_plugin(enabled)` 会返回 `restart-required`（`module-comparison`：DSH 无法把
已加载的插件模块和磁盘文件做比对，`link:` 包尤其如此）。**所以每次改 host.js 都要重启 DSH Desktop。**

## 验证记录（重启后，在会话里真调）

```text
nlz_check {file: "examples/todo.nlz"}
  → ok: examples/todo.nlz  包=todo  栈=py/fastapi/sqlite  实体=1  规则=1  测试=6  槽=2（委托 1）

nlz_build {file: "examples/todo.nlz", out: ".tmp/plugin-out", decisions: "examples/decisions.json"}
  → ok: 已生成 <仓库>\.tmp\plugin-out

nlz_build {…, out: ".tmp/plugin-out"}   # 目录已存在（负例）
  → 失败（exit 1）E_WRITE: 输出目录已存在，先删掉或换一个：…
```

同一会话里 `ops_bash` / `plugin_manager` 仍正常 —— base 层没被遮蔽。

## 自检清单（本机实测）

| 检查 | 结果 |
|---|---|
| `dependencies` 里没有 `@deepseek-ai/*` | ✅ package.json 没有 dependencies |
| 包内没有 `import … from '@deepseek-ai/dsh-tools'` | ✅ 只用 node: 内建模块 |
| 独立冒烟（node 直接 import + 假 ctx） | ✅ 四个工具注册成功（check/build/tasks/explain），`check`/`tasks`/`explain` 真跑出 ok，参数校验拦下缺参 |
| `install_bundle` | ✅ pnpm 装上 `dsh-plugin-nlz 0.1.0 <- link:…`，list_bundles 可见（installed） |
| 激活 | ✅ `include:dsh-plugin-nlz` → `fiberPhase: active`（4 个工具：check/build/tasks/explain） |
| base 层工具仍可用 | ✅ 会话内 `ops_bash` / `plugin_manager` 正常 |

## 卸载

```text
plugin_manager: set_plugin(include:dsh-plugin-nlz, enabled=false)
plugin_manager: remove_bundle("dsh-plugin-nlz")
```

卸载后同样需要重启 DSH；profile 的 `package.json` 与 `cordis.patch.yml` 已备份为
`*.bak-nlz-<时间戳>`。
