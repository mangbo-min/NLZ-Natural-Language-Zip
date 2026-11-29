"""expand：渲染、确定性、占位符错误、槽位冲突。"""

import json

import pytest

from nlz.errors import NlzError
from nlz.expand import expand, read_meta, render_text, resolve
from nlz.parse import parse

META = {"slots": {"路由": {"default": "/tasks", "options": ["/tasks", "/todos"]}}}


def test_expand_produces_all_outputs(todo_spec, templates_root):
    expanded = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    assert set(expanded.files) == {
        "src/main.py",
        "src/models.py",
        "src/routes.py",
        "src/db.py",
        "src/__init__.py",
        "tests/test_api.py",
        "pyproject.toml",
        "manifest.json",
    }
    for relative, rendered in expanded.files.items():
        assert "{{" not in rendered.text, f"{relative} 还有没替换的占位符"
        assert rendered.text.endswith("\n")


def test_manifest_is_json(todo_spec, templates_root):
    expanded = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    manifest = json.loads(expanded.files["manifest.json"].text)
    assert manifest["package"] == "todo"
    assert manifest["route"] == "/todos"


def test_render_is_deterministic(todo_spec, templates_root):
    first = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    second = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    for relative in first.files:
        assert first.files[relative].text == second.files[relative].text


def test_unknown_placeholder_is_error(todo_spec, templates_root):
    expanded = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    with pytest.raises(NlzError) as caught:
        render_text("{{没有这个槽}}\n", "x.tpl", expanded.context)
    assert caught.value.code == "E_SLOT"


def test_unknown_block_is_error(todo_spec, templates_root):
    expanded = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    with pytest.raises(NlzError) as caught:
        render_text("{{#nope}}x{{/nope}}\n", "x.tpl", expanded.context)
    assert caught.value.code == "E_SLOT"


def test_block_token_not_declared_is_error(todo_spec, templates_root):
    expanded = expand(todo_spec, templates_root / "py-fastapi", {"路由": "/todos"})
    with pytest.raises(NlzError) as caught:
        render_text("{{#fields}}{{when}}{{/fields}}\n", "x.tpl", expanded.context)
    assert caught.value.code == "E_SLOT"


def test_resolve_rejects_unknown_stack(templates_root):
    with pytest.raises(NlzError) as caught:
        resolve("rust/axum/sqlite", templates_root)
    assert "不认识的栈" in caught.value.message


def test_delegated_slot_requires_decision(todo_spec, templates_root):
    with pytest.raises(NlzError) as caught:
        expand(todo_spec, templates_root / "py-fastapi")
    assert "需要 filler" in caught.value.message


def test_pinned_slot_conflicting_with_decision(templates_root):
    spec = parse(
        "包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = /tasks\n测试 GET /tasks 期望 200\n",
        "s.nlz",
    )
    with pytest.raises(NlzError) as caught:
        expand(spec, templates_root / "py-fastapi", {"路由": "/todos"})
    assert "冲突" in caught.value.message


def test_unknown_slot_name_in_spec(templates_root):
    spec = parse("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 没有这个 = 值\n槽 路由 = /tasks\n", "s.nlz")
    with pytest.raises(NlzError) as caught:
        expand(spec, templates_root / "py-fastapi")
    assert "模板不认识" in caught.value.message


def test_read_meta_missing(templates_root, tmp_path):
    with pytest.raises(NlzError):
        read_meta(tmp_path)


def test_rule_message_backslash_is_escaped_for_code(templates_root):
    # 规则消息是自由文本：单独的 `\` 原样拼进去会让 `raise HTTPException(400, "\")`
    # 变成语法错。合法说明书不该因为消息里有个反斜杠就编译不过。
    spec = parse(
        '包 t\n栈 py/fastapi/sqlite\n实体 任务: title:str\n路由 任务 = /todos\n'
        '规则 任务.title为空 -> 400 "C:\\temp\\"\n'
        '测试 POST /todos 带 title="a" 期望 201\n测试 POST /todos 带 title="" 期望 400\n',
        "bs.nlz",
    )
    expanded = expand(spec, templates_root / "py-fastapi")
    routes = expanded.files["src/routes.py"].text
    assert '"C:\\\\temp\\\\"' in routes
    compile(routes, "routes.py", "exec")  # 生成代码必须能编译
