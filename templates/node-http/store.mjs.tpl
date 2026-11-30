// {{包}}：sqlite 存储层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。
//
// 只用 Node 内置 node:sqlite（Node 22.5+ 提供，Node 24 免 flag），零第三方依赖。
// 多实体共用这一层：表名和字段列表由调用方传入；字段值统一 JSON 编码进 TEXT 列，
// 读出来再 JSON 解码，bool/int/float/str 的类型不会在 SQLite 里被抹平。

import { DatabaseSync } from "node:sqlite";

function databaseFile() {
  return process.env.NLZ_DB || "nlz.db";
}

export function quote(name) {
  return '"' + String(name).replaceAll('"', '""') + '"';
}

// 每次操作开新连接：无跨请求共享状态；表不存在时顺手建出来（和 py 栈的 _ensure 对齐）。
function open(table, fields) {
  const db = new DatabaseSync(databaseFile());
  const columns = fields.map((name) => `${quote(name)} TEXT`).join(", ");
  const suffix = columns ? `, ${columns}` : "";
  db.exec(`CREATE TABLE IF NOT EXISTS ${quote(table)} (id INTEGER PRIMARY KEY AUTOINCREMENT${suffix})`);
  return db;
}

function encode(value) {
  return JSON.stringify(value);
}

function decodeRow(row, fields) {
  const decoded = { id: Number(row.id) };
  for (const name of fields) {
    const raw = row[name];
    decoded[name] = raw === null ? null : JSON.parse(raw);
  }
  return decoded;
}

export function insert(table, fields, payload) {
  const usable = fields.filter((name) => Object.hasOwn(payload, name));
  const sql = usable.length
    ? `INSERT INTO ${quote(table)} (${usable.map(quote).join(", ")}) VALUES (${usable.map(() => "?").join(", ")})`
    : `INSERT INTO ${quote(table)} DEFAULT VALUES`;
  const db = open(table, fields);
  try {
    const info = db.prepare(sql).run(...usable.map((name) => encode(payload[name])));
    return get(table, fields, Number(info.lastInsertRowid));
  } finally {
    db.close();
  }
}

export function listAll(table, fields) {
  const db = open(table, fields);
  try {
    return db
      .prepare(`SELECT * FROM ${quote(table)} ORDER BY id`)
      .all()
      .map((row) => decodeRow(row, fields));
  } finally {
    db.close();
  }
}

export function get(table, fields, itemId) {
  const db = open(table, fields);
  try {
    const row = db.prepare(`SELECT * FROM ${quote(table)} WHERE id = ?`).get(itemId);
    return row === undefined ? null : decodeRow(row, fields);
  } finally {
    db.close();
  }
}

export function update(table, fields, itemId, payload) {
  const usable = fields.filter((name) => Object.hasOwn(payload, name));
  if (usable.length) {
    const assignments = usable.map((name) => `${quote(name)} = ?`).join(", ");
    const db = open(table, fields);
    try {
      db.prepare(`UPDATE ${quote(table)} SET ${assignments} WHERE id = ?`).run(
        ...usable.map((name) => encode(payload[name])),
        itemId
      );
    } finally {
      db.close();
    }
  }
  return get(table, fields, itemId);
}

export function remove(table, fields, itemId) {
  const db = open(table, fields);
  try {
    const info = db.prepare(`DELETE FROM ${quote(table)} WHERE id = ?`).run(itemId);
    return info.changes > 0;
  } finally {
    db.close();
  }
}
