// 接口验收用例：由 NLZ 的 测试 语句逐条生成（模板锁 {{模板锁}}），一条语句一个用例。
//
// 真起一个 node:http 服务（临时端口）+ 临时 sqlite 文件，用 fetch 打真实 HTTP，
// 断言状态码；不 mock handler，避免「测试过了、服务起不来」。

import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

import { start } from "../src/server.mjs";

const workdir = mkdtempSync(join(tmpdir(), "nlz-node-"));
process.env.NLZ_DB = join(workdir, "nlz.db");

let server;
let base;

before(async () => {
  ({ server, url: base } = await start(0));
});

after(async () => {
  await new Promise((resolve) => server.close(resolve));
  rmSync(workdir, { recursive: true, force: true });
});

async function call(method, pathname, payload) {
  const options = { method };
  if (method === "POST" || method === "PATCH" || method === "PUT") {
    options.headers = { "content-type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  return fetch(base + pathname, options);
}

{{#entities}}
{{#tests}}
test("{{func}} {{method}} {{path}}", async () => {
  const response = await call("{{method}}", "{{path}}", {{body_json}});
  assert.equal(response.status, {{status}});
});

{{/tests}}
{{/entities}}
