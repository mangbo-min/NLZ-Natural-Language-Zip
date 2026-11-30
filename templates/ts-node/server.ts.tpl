/**
 * {{包}}：HTTP 入口（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 说明书展开生成，不要手改 —— 改说明书或模板后重新展开。
 * 只做三件事：读请求体 → 交给 routes.handle → 写回 JSON。
 * node:http 的最小类型由 node-shims.d.ts 提供（本产物零第三方依赖，不引 @types/node）。
 */

import { createServer } from "node:http";

import { handle } from "./routes.js";

const DEFAULT_PORT = 3000;
const DEFAULT_HOST = "127.0.0.1";

/** 启动服务：读 PORT / HOST 环境变量，默认 3000 / 127.0.0.1。 */
export function start(): void {
  const port = Number(process.env["PORT"] ?? DEFAULT_PORT);
  const host = process.env["HOST"] ?? DEFAULT_HOST;
  const server = createServer((request, response) => {
    let raw = "";
    request.on("data", (chunk) => {
      raw += chunk.toString();
    });
    request.on("error", () => {
      response.statusCode = 400;
      response.end();
    });
    request.on("end", () => {
      let body: unknown = null;
      if (raw.trim() !== "") {
        try {
          body = JSON.parse(raw);
        } catch {
          response.statusCode = 400;
          response.setHeader("content-type", "application/json; charset=utf-8");
          response.end(JSON.stringify({ detail: "请求体不是合法 JSON" }));
          return;
        }
      }
      const reply = handle(request.method ?? "GET", request.url ?? "/", body);
      response.statusCode = reply.status;
      response.setHeader("content-type", "application/json; charset=utf-8");
      if (reply.status === 204) {
        response.end();
        return;
      }
      response.end(JSON.stringify(reply.body));
    });
  });
  server.listen(port, host, () => {
    process.stdout.write("{{包}} listening on http://" + host + ":" + String(port) + "\n");
  });
}

/** 直接 `node dist/server.js` 时启动；被 import 时只导出 start（端口不抢）。 */
const entry = process.argv[1] ?? "";
if (entry.endsWith("server.js")) {
  start();
}
