"""{{包}}：接口层。由 NLZ 说明书展开生成，不要手改 —— 改说明书再展开。"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import db

ROUTE = "{{路由}}"
NOT_FOUND = "{{消息_不存在}}"

app = FastAPI(title="{{包}}")


class {{实体}}In(BaseModel):
{{#fields}}    {{name}}: {{type}}{{default}}
{{/fields}}


class {{实体}}Out({{实体}}In):
    id: int


def _check(payload: dict) -> None:
{{#rules}}    if "{{field}}" in payload and {{expr}}:
        raise HTTPException({{status}}, "{{message}}")
{{/rules}}
    {{片段:校验片段}}


@app.post(ROUTE, status_code=201)
def create(body: {{实体}}In) -> dict:
    payload = body.model_dump()
    _check(payload)
    return db.insert(payload)


@app.get(ROUTE)
def list_items() -> list[dict]:
    return db.list_all()


@app.get(ROUTE + "/{item_id}")
def get_item(item_id: int) -> dict:
    row = db.get(item_id)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return row


@app.patch(ROUTE + "/{item_id}")
def update_item(item_id: int, body: {{实体}}In) -> dict:
    payload = body.model_dump(exclude_unset=True)
    _check(payload)
    row = db.update(item_id, payload)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return row


@app.delete(ROUTE + "/{item_id}", status_code=204)
def delete_item(item_id: int) -> None:
    if not db.delete(item_id):
        raise HTTPException(404, NOT_FOUND)
