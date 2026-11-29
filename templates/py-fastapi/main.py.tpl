"""{{包}}：应用入口。由 NLZ 说明书展开生成，不要手改。

这里只做装配：挂标题、把每个实体的 router 挂上来；实现在 models/routes/db 三个模块里。
"""

from __future__ import annotations

from fastapi import FastAPI

from . import routes

app = FastAPI(title="{{包}}")

{{#entities}}
app.include_router(routes.router_{{ident}})
{{/entities}}
