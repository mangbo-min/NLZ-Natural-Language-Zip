"""{{包}}：HTTP 路由层（Flask Blueprint）。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

每个实体 5 条 CRUD 路由；规则在写入前由 models.validate_* 校验，返回规则状态码与消息。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from . import models, store

api = Blueprint("api", __name__)

{{#entities}}
NOT_FOUND_{{ident}} = "{{missing_message}}"


def _payload_{{ident}}() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@api.post("{{route}}")
def create_{{ident}}():
    body = _payload_{{ident}}()
    missing = [name for name in models.required_{{ident}}() if name not in body]
    if missing:
        return jsonify({"error": "missing required fields: " + ", ".join(missing)}), 422
    payload = {**models.defaults_{{ident}}(), **body}
    error = models.validate_{{ident}}(payload)
    if error is not None:
        return jsonify({"error": error[1]}), error[0]
    row = store.insert("{{table}}", models.{{ident}}_FIELDS, payload)
    return jsonify(row), 201


@api.get("{{route}}")
def list_{{ident}}():
    rows = store.list_all("{{table}}", models.{{ident}}_FIELDS)
    return jsonify(rows)


@api.get("{{route}}/<int:item_id>")
def get_{{ident}}(item_id: int):
    row = store.get("{{table}}", models.{{ident}}_FIELDS, item_id)
    if row is None:
        return jsonify({"error": NOT_FOUND_{{ident}}}), 404
    return jsonify(row)


@api.patch("{{route}}/<int:item_id>")
@api.put("{{route}}/<int:item_id>")
def update_{{ident}}(item_id: int):
    payload = _payload_{{ident}}()
    missing = [name for name in models.required_{{ident}}() if name not in payload]
    if missing:
        return jsonify({"error": "missing required fields: " + ", ".join(missing)}), 422
    error = models.validate_{{ident}}(payload)
    if error is not None:
        return jsonify({"error": error[1]}), error[0]
    row = store.update("{{table}}", models.{{ident}}_FIELDS, item_id, payload)
    if row is None:
        return jsonify({"error": NOT_FOUND_{{ident}}}), 404
    return jsonify(row)


@api.delete("{{route}}/<int:item_id>")
def delete_{{ident}}(item_id: int):
    if not store.delete("{{table}}", models.{{ident}}_FIELDS, item_id):
        return jsonify({"error": NOT_FOUND_{{ident}}}), 404
    return "", 204

{{/entities}}
