"""{{包}}：路由层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

每个实体一个 APIRouter；校验（规则 + 可选片段）与 CRUD 都在这里，模型在 models.py。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import db, models

{{#entities}}

router_{{ident}} = APIRouter()
NOT_FOUND_{{ident}} = "{{missing_message}}"


def _check_{{ident}}(payload: dict) -> None:
{{#rules}}    if "{{field}}" in payload and {{expr}}:
        raise HTTPException({{status}}, "{{message}}")
{{/rules}}
    {{片段:校验片段}}


@router_{{ident}}.post("{{route}}", status_code=201)
def create_{{ident}}(body: models.{{ident}}In) -> dict:
    payload = body.model_dump()
    _check_{{ident}}(payload)
    return db.insert("{{table}}", models.{{ident}}_FIELDS, payload)


@router_{{ident}}.get("{{route}}")
def list_{{ident}}() -> list[dict]:
    return db.list_all("{{table}}", models.{{ident}}_FIELDS)


@router_{{ident}}.get("{{route}}/{item_id}")
def get_{{ident}}(item_id: int) -> dict:
    row = db.get("{{table}}", models.{{ident}}_FIELDS, item_id)
    if row is None:
        raise HTTPException(404, NOT_FOUND_{{ident}})
    return row


@router_{{ident}}.patch("{{route}}/{item_id}")
@router_{{ident}}.put("{{route}}/{item_id}")
def update_{{ident}}(item_id: int, body: models.{{ident}}In) -> dict:
    payload = body.model_dump(exclude_unset=True)
    _check_{{ident}}(payload)
    row = db.update("{{table}}", models.{{ident}}_FIELDS, item_id, payload)
    if row is None:
        raise HTTPException(404, NOT_FOUND_{{ident}})
    return row


@router_{{ident}}.delete("{{route}}/{item_id}", status_code=204)
def delete_{{ident}}(item_id: int) -> None:
    if not db.delete("{{table}}", item_id):
        raise HTTPException(404, NOT_FOUND_{{ident}})
{{/entities}}
