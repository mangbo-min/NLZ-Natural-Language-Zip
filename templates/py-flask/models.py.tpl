"""{{包}}：模型层（字段元数据 + 规则校验）。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

每个实体一份字段列表与类型表；规则校验在写入前执行，返回 (状态码, 消息) 或 None。
"""

from __future__ import annotations

{{#entities}}
{{ident}}_FIELDS = {{fields_list}}
{{ident}}_TYPES = {
{{#fields}}    "{{name}}": {{type}},
{{/fields}}}


def defaults_{{ident}}() -> dict:
    # 没有默认值的字段：values["name"] 是合法的空表达式；有默认值的字段：values["name"] = <默认值>。
    values = dict.fromkeys({{ident}}_FIELDS, None)
{{#fields}}    values["{{name}}"]{{default}}
{{/fields}}
    return values


def required_{{ident}}() -> frozenset[str]:
    # 没有默认值的字段（defaults 里是 None）就是必填；False/0/"" 都是显式默认值。
    return frozenset(name for name, value in defaults_{{ident}}().items() if value is None)


def validate_{{ident}}(payload: dict) -> tuple[int, str] | None:
{{#rules}}    if "{{field}}" in payload and {{expr}}:
        return {{status}}, "{{message}}"
{{/rules}}
    return None

{{/entities}}
