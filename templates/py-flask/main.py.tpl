"""{{包}}：应用入口。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。

create_app() 只做装配；路由在 routes.py，存储层在 store.py，模型与规则在 models.py。
"""

from __future__ import annotations

from flask import Flask

from . import routes


def create_app() -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.register_blueprint(routes.api)
    return app


app = create_app()
