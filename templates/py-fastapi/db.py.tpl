"""{{包}}：sqlite 存储层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

多实体共用这一层：表名与字段列表由调用方传进来，不在这里写死。
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any


def _connect(table: str, fields: list[str]) -> sqlite3.Connection:
    connection = sqlite3.connect(os.environ.get("NLZ_DB", "nlz.db"))
    connection.row_factory = sqlite3.Row
    _ensure(connection, table, fields)
    return connection


def _ensure(connection: sqlite3.Connection, table: str, fields: list[str]) -> None:
    columns = "".join(f', "{name}" TEXT' for name in fields)
    connection.execute(
        f'CREATE TABLE IF NOT EXISTS "{table}" (id INTEGER PRIMARY KEY AUTOINCREMENT{columns})'
    )
    connection.commit()


def _encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _decode_row(row: sqlite3.Row, fields: list[str]) -> dict:
    decoded = {"id": row["id"]}
    for name in fields:
        raw = row[name]
        decoded[name] = None if raw is None else json.loads(raw)
    return decoded


def insert(table: str, fields: list[str], payload: dict) -> dict:
    usable = [name for name in fields if name in payload]
    columns = ", ".join(f'"{name}"' for name in usable)
    marks = ", ".join("?" for _ in usable)
    sql = f'INSERT INTO "{table}" ({columns}) VALUES ({marks})'
    with _connect(table, fields) as connection:
        cursor = connection.execute(sql, [_encode(payload[name]) for name in usable])
        new_id = int(cursor.lastrowid or 0)
    return get(table, fields, new_id) or {"id": new_id}


def list_all(table: str, fields: list[str]) -> list[dict]:
    with _connect(table, fields) as connection:
        rows = connection.execute(f'SELECT * FROM "{table}" ORDER BY id').fetchall()
    return [_decode_row(row, fields) for row in rows]


def get(table: str, fields: list[str], item_id: int) -> dict | None:
    with _connect(table, fields) as connection:
        row = connection.execute(
            f'SELECT * FROM "{table}" WHERE id = ?', (item_id,)
        ).fetchone()
    return None if row is None else _decode_row(row, fields)


def update(table: str, fields: list[str], item_id: int, payload: dict) -> dict | None:
    usable = [name for name in fields if name in payload]
    if usable:
        assignments = ", ".join(f'"{name}" = ?' for name in usable)
        with _connect(table, fields) as connection:
            connection.execute(
                f'UPDATE "{table}" SET {assignments} WHERE id = ?',
                [_encode(payload[name]) for name in usable] + [item_id],
            )
    return get(table, fields, item_id)


def delete(table: str, item_id: int) -> bool:
    with _connect(table, []) as connection:
        cursor = connection.execute(f'DELETE FROM "{table}" WHERE id = ?', (item_id,))
        return cursor.rowcount > 0
