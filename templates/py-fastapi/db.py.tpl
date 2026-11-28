"""{{包}}：sqlite 存储层。由 NLZ 说明书展开生成，不要手改。"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

TABLE = "{{表名}}"
FIELDS = {{字段名列表}}


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(os.environ.get("NLZ_DB", "nlz.db"))
    connection.row_factory = sqlite3.Row
    _ensure(connection)
    return connection


def _ensure(connection: sqlite3.Connection) -> None:
    columns = "".join(f', "{name}" TEXT' for name in FIELDS)
    connection.execute(
        f'CREATE TABLE IF NOT EXISTS "{TABLE}" (id INTEGER PRIMARY KEY AUTOINCREMENT{columns})'
    )
    connection.commit()


def _encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _decode_row(row: sqlite3.Row) -> dict:
    decoded = {"id": row["id"]}
    for name in FIELDS:
        raw = row[name]
        decoded[name] = None if raw is None else json.loads(raw)
    return decoded


def insert(payload: dict) -> dict:
    usable = [name for name in FIELDS if name in payload]
    columns = ", ".join(f'"{name}"' for name in usable)
    marks = ", ".join("?" for _ in usable)
    sql = f'INSERT INTO "{TABLE}" ({columns}) VALUES ({marks})'
    with _connect() as connection:
        cursor = connection.execute(sql, [_encode(payload[name]) for name in usable])
        new_id = int(cursor.lastrowid or 0)
    return get(new_id) or {"id": new_id}


def list_all() -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(f'SELECT * FROM "{TABLE}" ORDER BY id').fetchall()
    return [_decode_row(row) for row in rows]


def get(item_id: int) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            f'SELECT * FROM "{TABLE}" WHERE id = ?', (item_id,)
        ).fetchone()
    return None if row is None else _decode_row(row)


def update(item_id: int, payload: dict) -> dict | None:
    usable = [name for name in FIELDS if name in payload]
    if usable:
        assignments = ", ".join(f'"{name}" = ?' for name in usable)
        with _connect() as connection:
            connection.execute(
                f'UPDATE "{TABLE}" SET {assignments} WHERE id = ?',
                [_encode(payload[name]) for name in usable] + [item_id],
            )
    return get(item_id)


def delete(item_id: int) -> bool:
    with _connect() as connection:
        cursor = connection.execute(f'DELETE FROM "{TABLE}" WHERE id = ?', (item_id,))
        return cursor.rowcount > 0
