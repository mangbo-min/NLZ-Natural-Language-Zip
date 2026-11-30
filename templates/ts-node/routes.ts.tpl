/**
 * {{包}}：路由层（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 说明书展开生成，不要手改 —— 改说明书或模板后重新展开。
 * handle(method, path, body) 是唯一入口：只做路由 + 校验 + 存储调度，返回 {status, body}。
 * server.ts 把它接到 node:http；tests/api.test.mjs 直接 import 编译后的 dist/routes.js。
 */

import * as store from "./store.js";
import * as models from "./types.js";

/** 统一响应：状态码 + 可 JSON 化的响应体。 */
export interface Reply {
  status: number;
  body: unknown;
}

/** 测试与进程内调用用的清库入口（直接转给存储层）。 */
export { reset } from "./store.js";

{{#entities}}
const {{ident}}_ROUTE = {{route_json}};
const {{ident}}_MISSING = {{missing_message_json}};

function missing_{{ident}}(): Reply {
  return { status: 404, body: { detail: {{ident}}_MISSING } };
}

function collection_{{ident}}(method: string, payload: models.Payload): Reply {
  if (method === "POST") {
    const stored = models.withDefaults_{{ident}}(payload);
    const rejected = models.check_{{ident}}(stored);
    if (rejected !== null) return rejected;
    return { status: 201, body: store.insert("{{table}}", models.{{ident}}_KINDS, stored) };
  }
  if (method === "GET") {
    return { status: 200, body: store.listAll("{{table}}") };
  }
  return { status: 405, body: { detail: "集合路由只支持 GET/POST" } };
}

function item_{{ident}}(method: string, id: number, payload: models.Payload): Reply {
  if (method === "GET") {
    const row = store.get("{{table}}", id);
    if (row === null) return missing_{{ident}}();
    return { status: 200, body: row };
  }
  if (method === "PATCH" || method === "PUT") {
    const rejected = models.check_{{ident}}(payload);
    if (rejected !== null) return rejected;
    const row = store.update("{{table}}", models.{{ident}}_KINDS, id, payload);
    if (row === null) return missing_{{ident}}();
    return { status: 200, body: row };
  }
  if (method === "DELETE") {
    if (!store.remove("{{table}}", id)) return missing_{{ident}}();
    return { status: 204, body: null };
  }
  return { status: 405, body: { detail: "单条路由只支持 GET/PATCH/PUT/DELETE" } };
}

/** 路径 {{route}}/123 → 123；不是单条路径就 null。 */
function itemId_{{ident}}(path: string): number | null {
  const prefix = {{ident}}_ROUTE + "/";
  if (!path.startsWith(prefix)) return null;
  const rest = path.slice(prefix.length);
  if (!/^\d+$/.test(rest)) return null;
  return Number(rest);
}
{{/entities}}

/** 请求体 → 对象；null/数组/标量都当成空对象（路由层只认 JSON 对象）。 */
function payloadOf(body: unknown): models.Payload {
  if (typeof body === "object" && body !== null && !Array.isArray(body)) {
    return body as models.Payload;
  }
  return {};
}

/** 唯一的请求入口：method 大小写不敏感，path 不带 query。 */
export function handle(method: string, path: string, body?: unknown): Reply {
  const verb = method.toUpperCase();
  const payload = payloadOf(body);
{{#entities}}  if (path === {{ident}}_ROUTE) return collection_{{ident}}(verb, payload);
{{/entities}}
{{#entities}}  const id_{{ident}} = itemId_{{ident}}(path);
  if (id_{{ident}} !== null) return item_{{ident}}(verb, id_{{ident}}, payload);
{{/entities}}
  return { status: 404, body: { detail: "路由 " + path + " 不存在" } };
}
