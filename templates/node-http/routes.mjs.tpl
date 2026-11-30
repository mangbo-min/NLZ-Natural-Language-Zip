// {{包}}：路由层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。
//
// 请求进来后：匹配实体路由（集合 / 单条）→ 读 JSON → 规则与类型校验 → 落库。
// 状态码与 py 栈一致：POST 201、GET 200、PATCH 200、DELETE 204、缺失 404、规则不过用规则自带状态码。

import { ENTITIES, applyDefaults, findMissingRequired, findTypeError } from "./models.mjs";
import {
  get as getRow,
  insert as insertRow,
  listAll,
  remove as removeRow,
  update as updateRow,
} from "./store.mjs";

const CONTENT_TYPE = "application/json; charset=utf-8";

function sendJson(res, status, value) {
  const body = JSON.stringify(value);
  res.writeHead(status, {
    "content-type": CONTENT_TYPE,
    "content-length": Buffer.byteLength(body),
  });
  res.end(body);
}

function sendEmpty(res, status) {
  res.writeHead(status);
  res.end();
}

async function readPayload(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString("utf8").trim();
  if (!text) return {};
  const parsed = JSON.parse(text);
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new SyntaxError("请求体必须是 JSON 对象");
  }
  return parsed;
}

// 最长前缀优先：/a 和 /a/b 同时存在时，/a/b 下的请求归 /a/b。
function matchEntity(pathname) {
  const routes = Object.keys(ENTITIES).sort((left, right) => right.length - left.length);
  for (const route of routes) {
    if (pathname === route) return { spec: ENTITIES[route], rawId: null };
    if (pathname.startsWith(route + "/")) {
      const rest = pathname.slice(route.length + 1);
      if (rest && !rest.includes("/")) return { spec: ENTITIES[route], rawId: rest };
    }
  }
  return null;
}

function parseId(rawId) {
  const id = Number(rawId);
  return Number.isInteger(id) && id > 0 ? id : null;
}

// 规则只有一种：字段为空 → 4xx + 消息；只在请求真的带上该字段时校验（和 py 栈一致）。
function findEmptyRule(spec, payload) {
  for (const rule of spec.rules) {
    if (!Object.hasOwn(payload, rule.field)) continue;
    const value = payload[rule.field];
    if (typeof value === "string" && value.trim() === "") return rule;
  }
  return null;
}

function findViolation(spec, payload) {
  const rule = findEmptyRule(spec, payload);
  if (rule) return { status: rule.status, message: rule.message };
  const typeError = findTypeError(spec, payload);
  if (typeError) return { status: 422, message: typeError };
  return null;
}

// 缺必填字段 → 422。pydantic 的校验先于路由里的规则校验，所以这里也放在规则之前。
function rejectMissing(res, spec, payload) {
  const missing = findMissingRequired(spec, payload);
  if (missing === null) return false;
  sendJson(res, 422, { detail: `字段 ${missing} 为必填` });
  return true;
}

export async function handle(req, res) {
  let pathname;
  try {
    pathname = new URL(req.url, "http://localhost").pathname;
  } catch {
    return sendJson(res, 400, { detail: "请求路径不合法" });
  }

  const match = matchEntity(pathname);
  if (!match) return sendJson(res, 404, { detail: "路由不存在" });
  const { spec, rawId } = match;

  try {
    if (rawId === null) {
      if (req.method === "GET") {
        return sendJson(res, 200, listAll(spec.table, spec.fields));
      }
      if (req.method === "POST") {
        const payload = applyDefaults(spec, await readPayload(req));
        if (rejectMissing(res, spec, payload)) return;
        const problem = findViolation(spec, payload);
        if (problem) return sendJson(res, problem.status, { detail: problem.message });
        return sendJson(res, 201, insertRow(spec.table, spec.fields, payload));
      }
      return sendJson(res, 405, { detail: "方法不支持" });
    }

    const itemId = parseId(rawId);
    if (itemId === null) return sendJson(res, 404, { detail: spec.missingMessage });

    if (req.method === "GET") {
      const row = getRow(spec.table, spec.fields, itemId);
      if (row === null) return sendJson(res, 404, { detail: spec.missingMessage });
      return sendJson(res, 200, row);
    }

    if (req.method === "PATCH" || req.method === "PUT") {
      const payload = await readPayload(req);
      if (rejectMissing(res, spec, payload)) return;
      const problem = findViolation(spec, payload);
      if (problem) return sendJson(res, problem.status, { detail: problem.message });
      const row = updateRow(spec.table, spec.fields, itemId, payload);
      if (row === null) return sendJson(res, 404, { detail: spec.missingMessage });
      return sendJson(res, 200, row);
    }

    if (req.method === "DELETE") {
      if (!removeRow(spec.table, spec.fields, itemId)) {
        return sendJson(res, 404, { detail: spec.missingMessage });
      }
      return sendEmpty(res, 204);
    }

    return sendJson(res, 405, { detail: "方法不支持" });
  } catch (error) {
    if (error instanceof SyntaxError) {
      return sendJson(res, 400, { detail: "请求体不是合法 JSON" });
    }
    throw error;
  }
}
