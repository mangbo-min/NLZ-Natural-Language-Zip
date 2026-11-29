"""{{包}}：数据模型层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

每个实体一个入参模型 + 一个出参模型；`_FIELDS` 是该实体可写的列（id 由模板固定为自增主键）。
"""

from __future__ import annotations

from pydantic import BaseModel

{{#entities}}
{{ident}}_FIELDS = {{fields_list}}


class {{ident}}In(BaseModel):
{{#fields}}    {{name}}: {{type}}{{default}}
{{/fields}}


class {{ident}}Out({{ident}}In):
    id: int

{{/entities}}
