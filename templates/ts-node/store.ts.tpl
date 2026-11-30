/**
 * {{包}}：内存存储层（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 说明书展开生成，不要手改 —— 改说明书或模板后重新展开。
 * 零依赖：一个实体一张 Map<id, Row>，进程内有效（重启即清空；要落盘就换实现，接口不变）。
 */

import { kindDefault, type Kind, type Row } from "./types.js";

const TABLES = new Map<string, Map<number, Row>>();
const COUNTERS = new Map<string, number>();

function table(name: string): Map<number, Row> {
  let rows = TABLES.get(name);
  if (rows === undefined) {
    rows = new Map<number, Row>();
    TABLES.set(name, rows);
  }
  return rows;
}

function nextId(name: string): number {
  const next = (COUNTERS.get(name) ?? 0) + 1;
  COUNTERS.set(name, next);
  return next;
}

/** 清空所有表：等价于清库，测试每条用例之间调用。 */
export function reset(): void {
  TABLES.clear();
  COUNTERS.clear();
}

/** 插入一行：缺失字段补中性默认值，id 自增。 */
export function insert(name: string, kinds: Record<string, Kind>, payload: Row): Row {
  const row: Row = {};
  for (const field of Object.keys(kinds)) {
    const kind = kinds[field];
    if (kind === undefined) continue;
    row[field] = Object.hasOwn(payload, field) ? payload[field] : kindDefault(kind);
  }
  const id = nextId(name);
  row["id"] = id;
  table(name).set(id, row);
  return { ...row };
}

/** 列出所有行（按 id 升序）。 */
export function listAll(name: string): Row[] {
  const rows = [...table(name).values()];
  rows.sort((left, right) => Number(left["id"]) - Number(right["id"]));
  return rows.map((row) => ({ ...row }));
}

/** 取一行；没有就 null。 */
export function get(name: string, id: number): Row | null {
  const row = table(name).get(id);
  return row === undefined ? null : { ...row };
}

/** 合并更新一行（只改传进来的字段）；没有就 null。 */
export function update(
  name: string,
  kinds: Record<string, Kind>,
  id: number,
  payload: Row,
): Row | null {
  const row = table(name).get(id);
  if (row === undefined) return null;
  for (const field of Object.keys(kinds)) {
    if (Object.hasOwn(payload, field)) row[field] = payload[field];
  }
  return { ...row };
}

/** 删除一行；返回是否真的删掉了。 */
export function remove(name: string, id: number): boolean {
  return table(name).delete(id);
}
