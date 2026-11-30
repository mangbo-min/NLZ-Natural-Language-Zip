"""{{包}}：sqlite3 存储层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

只依赖标准库 sqlite3；库文件路径取自环境变量 NLZ_DB（默认当前目录 nlz.db）。
多实体共用这一层：表名与字段列表由路由层传进来。
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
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
    with closing(_connect(table, fields)) as connection:
        if usable:
            columns = ", ".join(f'"{name}"' for name in usable)
            marks = ", ".join("?" for _ in usable)
            cursor = connection.execute(
                f'INSERT INTO "{table}" ({columns}) VALUES ({marks})',
                [_encode(payload[name]) for name in usable],
            )
        else:
            cursor = connection.execute(f'INSERT INTO "{table}" DEFAULT VALUES')
        connection.commit()
        new_id = int(cursor.lastrowid or 0)
    return get(table, fields, new_id) or {"id": new_id}


def list_all(table: str, fields: list[str]) -> list[dict]:
    with closing(_connect(table, fields)) as connection:
        rows = connection.execute(f'SELECT * FROM "{table}" ORDER BY id').fetchall()
    return [_decode_row(row, fields) for row in rows]


def get(table: str, fields: list[str], item_id: int) -> dict | None:
    with closing(_connect(table, fields)) as connection:
        row = connection.execute(
            f'SELECT * FROM "{table}" WHERE id = ?', (item_id,)
        ).fetchone()
    return None if row is None else _decode_row(row, fields)


def update(table: str, fields: list[str], item_id: int, payload: dict) -> dict | None:
    usable = [name for name in fields if name in payload]
    if usable:
        assignments = ", ".join(f'"{name}" = ?' for name in usable)
        with closing(_connect(table, fields)) as connection:
            connection.execute(
                f'UPDATE "{table}" SET {assignments} WHERE id = ?',
                [_encode(payload[name]) for name in usable] + [item_id],
            )
            connection.commit()
    return get(table, fields, item_id)


def delete(table: str, fields: list[str], item_id: int) -> bool:
    with closing(_connect(table, fields)) as connection:
        cursor = connection.execute(f'DELETE FROM "{table}" WHERE id = ?', (item_id,))
        connection.commit()
        return cursor.rowcount > 0
