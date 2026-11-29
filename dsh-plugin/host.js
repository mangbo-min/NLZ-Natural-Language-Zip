/**
 * dsh-plugin-nlz —— 宿主半边：把 NLZ 的 CLI 暴露成两个动态工具。
 *
 * 纪律（来自 dsh-taskboard 的踩坑记录）：
 * 1. 不在 dependencies 里写 @deepseek-ai/*，也不 import 它们；
 *    随 dsh 出货的包只能由 dsh 安装目录解析，profile 里多一份镜像会遮蔽 base 层。
 * 2. defineTool 自带一份结构兼容实现（参数编译 + 校验），只吃 ctx.tools 运行时 seam。
 * 3. 所有副作用（工具注册）都走 ctx.tools.register 返回的 disposer，随插件停止移除。
 */

import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const run = promisify(execFile);

export const name = "dsh-plugin-nlz";
export const inject = ["tools"];

const HERE = fileURLToPath(import.meta.url);
// host.js 位于 <repo>/dsh-plugin/；link: 安装时这个路径就是仓库里的真实目录。
const REPO = process.env.NLZ_REPO || resolve(HERE, "..", "..");

// ---------------------------------------------------------------------------
// 自带 defineTool：把作者友好的参数表编译成注册表认的 JSON Schema 子集
// ---------------------------------------------------------------------------

function compileValue(spec) {
  const node = {};
  if (typeof spec.description === "string" && spec.description) node.description = spec.description;
  const type = spec.type;
  if (type === undefined || type === "json") return node;
  if (type === "object") {
    node.type = "object";
    if (spec.additionalProperties !== undefined) node.additionalProperties = spec.additionalProperties;
    if (spec.properties !== undefined) node.properties = compilePropertyMap(spec.properties).properties;
    return node;
  }
  if (type === "array") {
    node.type = "array";
    if (spec.items !== undefined) node.items = compileValue(spec.items);
    return node;
  }
  node.type = type;
  if (spec.enum !== undefined) node.enum = [...spec.enum];
  if (spec.const !== undefined) node.const = spec.const;
  return node;
}

function compilePropertyMap(spec) {
  const properties = {};
  const required = [];
  for (const [key, entry] of Object.entries(spec || {})) {
    const { required: isRequired, ...valueSpec } = entry;
    properties[key] = compileValue(valueSpec);
    if (isRequired === true) required.push(key);
  }
  return required.length > 0 ? { properties, required } : { properties };
}

function matchesScalarType(value, type) {
  switch (type) {
    case "string":
      return typeof value === "string";
    case "number":
      return typeof value === "number";
    case "integer":
      return Number.isInteger(value);
    case "boolean":
      return typeof value === "boolean";
    default:
      return true;
  }
}

function renderResult(args, value) {
  const result = value && typeof value === "object" ? value : {};
  if (result.ok) return [{ type: "text", text: String(result.summary || "ok") }];
  const detail = [result.error, result.summary, result.stderr].filter(Boolean).join("\n");
  return [{ type: "text", text: `失败（exit ${result.exitCode ?? "?"}）\n${detail}` }];
}

function compileTool(tool) {
  const parameters = compilePropertyMap(tool.parameters || {});
  return {
    name: tool.name,
    description: tool.description,
    parameters: { type: "object", ...parameters, additionalProperties: false },
    output: { schema: {}, render: renderResult },
  };
}

function validateArgs(schema, args) {
  const problems = [];
  const values = args && typeof args === "object" ? args : {};
  for (const key of schema.required || []) {
    if (values[key] === undefined) problems.push(`缺少参数 ${key}`);
  }
  for (const [key, value] of Object.entries(values)) {
    const spec = schema.properties[key];
    if (spec === undefined) {
      problems.push(`不认识的参数 ${key}`);
      continue;
    }
    if (!matchesScalarType(value, spec.type)) {
      problems.push(`参数 ${key} 应该是 ${spec.type}`);
      continue;
    }
    if (Array.isArray(spec.enum) && !spec.enum.includes(value)) {
      problems.push(`参数 ${key} 只能是 ${spec.enum.join(" / ")}`);
    }
  }
  return problems;
}

// ---------------------------------------------------------------------------
// 跑 NLZ CLI
// ---------------------------------------------------------------------------

function repoRoot(args) {
  const chosen = typeof args?.cwd === "string" && args.cwd ? resolve(args.cwd) : REPO;
  return chosen;
}

async function callNlz(repo, argv, timeout) {
  const python = process.env.NLZ_PYTHON || "python";
  const started = Date.now();
  try {
    const { stdout, stderr } = await run(python, ["-m", "nlz", ...argv], {
      cwd: repo,
      timeout,
      maxBuffer: 16 * 1024 * 1024,
      windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
    });
    return { ok: true, code: 0, stdout: String(stdout), stderr: String(stderr), ms: Date.now() - started };
  } catch (error) {
    return {
      ok: false,
      code: typeof error.code === "number" ? error.code : -1,
      stdout: String(error.stdout || ""),
      stderr: String(error.stderr || error.message || ""),
      ms: Date.now() - started,
    };
  }
}

function firstLines(text, count) {
  return String(text)
    .split(/\r?\n/)
    .filter((line) => line.trim())
    .slice(0, count)
    .join("\n");
}

function repoProblem(repo) {
  if (!existsSync(join(repo, "nlz.py"))) {
    return `不是 NLZ 仓库（找不到 nlz.py）：${repo}。用参数 cwd 指定仓库根，或设置 NLZ_REPO。`;
  }
  return "";
}

// ---------------------------------------------------------------------------
// 工具
// ---------------------------------------------------------------------------

const tools = [
  {
    name: "nlz_check",
    description:
      "解析一份 NLZ 说明书（.nlz）并打印摘要：包/栈/实体/规则/测试/槽位。不写盘。参数：file（说明书路径，相对仓库根）、cwd（可选，NLZ 仓库根）。",
    parameters: {
      file: { type: "string", description: "说明书路径，例如 examples/todo.nlz", required: true },
      cwd: { type: "string", description: "NLZ 仓库根（默认插件所在仓库）" },
    },
    async execute(args) {
      const repo = repoRoot(args);
      const problem = repoProblem(repo);
      if (problem) return { ok: false, error: problem };
      const result = await callNlz(repo, ["check", args.file], 120000);
      return {
        ok: result.ok,
        exitCode: result.code,
        summary: firstLines(result.stdout, 12),
        stderr: firstLines(result.stderr, 12),
        ms: result.ms,
      };
    },
  },
  {
    name: "nlz_build",
    description:
      "展开一份 NLZ 说明书并过门禁，通过才落盘。参数：file（说明书路径）、out（产物目录，必须在 cwd 下且不存在）、decisions（可选，决策 JSON 路径）、cwd（可选，NLZ 仓库根）。失败时返回门禁摘要，产物目录不会出现。",
    parameters: {
      file: { type: "string", description: "说明书路径，例如 examples/todo.nlz", required: true },
      out: { type: "string", description: "产物目录（相对 cwd，必须不存在）", required: true },
      decisions: { type: "string", description: "可选的决策 JSON 路径" },
      cwd: { type: "string", description: "NLZ 仓库根（默认插件所在仓库）" },
    },
    async execute(args) {
      const repo = repoRoot(args);
      const problem = repoProblem(repo);
      if (problem) return { ok: false, error: problem };
      const argv = ["build", args.file, "-o", args.out];
      if (args.decisions) argv.push("--decisions", args.decisions);
      const result = await callNlz(repo, argv, 300000);
      return {
        ok: result.ok,
        exitCode: result.code,
        summary: firstLines(result.stdout, 12),
        stderr: firstLines(result.stderr, 20),
        ms: result.ms,
      };
    },
  },
  {
    name: "nlz_tasks",
    description:
      "输出 NLZ 的结构化任务包（输入编译器）：schema / evidence / questions / expected_format。参数：file（说明书路径）、decisions（可选，给了就先过 Schema 校验）、cwd（可选）。",
    parameters: {
      file: { type: "string", description: "说明书路径，例如 examples/todo.nlz", required: true },
      decisions: { type: "string", description: "可选的决策 JSON 路径" },
      cwd: { type: "string", description: "NLZ 仓库根（默认插件所在仓库）" },
    },
    async execute(args) {
      const repo = repoRoot(args);
      const problem = repoProblem(repo);
      if (problem) return { ok: false, error: problem };
      const argv = ["tasks", args.file];
      if (args.decisions) argv.push("--decisions", args.decisions);
      const result = await callNlz(repo, argv, 120000);
      return {
        ok: result.ok,
        exitCode: result.code,
        summary: firstLines(result.stdout, 40),
        stderr: firstLines(result.stderr, 12),
        ms: result.ms,
      };
    },
  },
  {
    name: "nlz_explain",
    description:
      "查某行生成代码的来源：模板文件:行 + 说明书行号 + 槽位决策。参数：target（产物内路径:行，例如 src/routes.py:12）、out（产物目录，默认 .）、cwd（可选）。",
    parameters: {
      target: { type: "string", description: "产物内文件:行，例如 src/routes.py:12", required: true },
      out: { type: "string", description: "产物目录（相对 cwd，默认 .）" },
      cwd: { type: "string", description: "NLZ 仓库根（默认插件所在仓库）" },
    },
    async execute(args) {
      const repo = repoRoot(args);
      const problem = repoProblem(repo);
      if (problem) return { ok: false, error: problem };
      const argv = ["explain", args.target];
      if (args.out) argv.push("--out", args.out);
      const result = await callNlz(repo, argv, 60000);
      return {
        ok: result.ok,
        exitCode: result.code,
        summary: firstLines(result.stdout, 6),
        stderr: firstLines(result.stderr, 8),
        ms: result.ms,
      };
    },
  },
];

// ---------------------------------------------------------------------------
// 挂载
// ---------------------------------------------------------------------------

export function apply(ctx) {
  const disposers = [];
  const registry = ctx.tools;
  if (!registry || typeof registry.register !== "function") {
    throw new Error("tools 服务不可用：ctx.tools.register 不存在");
  }
  for (const tool of tools) {
    const compiled = compileTool(tool);
    // 必须保留 this：注册表内部用 this.layers.effect 记账，拆开调用会炸。
    disposers.push(
      registry.register({
        ...compiled,
        async execute(args, exec) {
          const problems = validateArgs(compiled.parameters, args);
          if (problems.length > 0) {
            return { ok: false, error: `参数不合法：${problems.join("；")}` };
          }
          return tool.execute(args, exec);
        },
      }),
    );
  }
  return () => {
    for (const dispose of disposers) {
      try {
        if (typeof dispose === "function") dispose();
      } catch {
        // 卸载时单个 disposer 失败不应影响其它工具
      }
    }
  };
}
