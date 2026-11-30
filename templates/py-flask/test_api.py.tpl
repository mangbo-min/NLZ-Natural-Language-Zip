"""接口验收用例：由 NLZ 的 测试 语句逐条生成（模板锁 {{模板锁}}），一条语句一个用例。"""

from __future__ import annotations

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NLZ_DB", str(tmp_path / "nlz.db"))
    from app.main import app

    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client

{{#entities}}
{{#tests}}
def {{func}}(client):
    response = client.{{call}}("{{path}}"{{kwargs}})
    assert response.status_code == {{status}}, response.get_data(as_text=True)

{{/tests}}
{{/entities}}
