/**
 * {{包}}：接口验收用例（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 的 测试 语句逐条生成：一条语句一个 node:test 用例。
 * 测的是编译后的 dist/routes.js，不是 TypeScript 源码 —— 和线上跑的是同一份 JS。
 * 每条用例先 reset() 清库，用例之间互不依赖。
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import { handle, reset } from "../dist/routes.js";

{{#entities}}
{{#tests}}
test("{{func}}", () => {
  reset();
  const reply = handle("{{method}}", "{{path}}", {{body_json}});
  assert.equal(reply.status, {{status}}, JSON.stringify(reply));
});
{{/tests}}
{{/entities}}
