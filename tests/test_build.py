"""build：唯一写入口。门禁不过就什么都不留，这是唯一能兑现的硬保证。"""

import hashlib
import json
import shutil

import pytest

from nlz.errors import NlzError
from nlz.lock import write_lock
from nlz.parse import parse
from nlz.write import build


def _lock(tmp_path, templates_root):
    write_lock(templates_root, tmp_path / "templates.lock")


def test_build_produces_runnable_product(todo_spec, templates_root, tmp_path):
    _lock(tmp_path, templates_root)
    target = build(todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    assert (target / "src" / "main.py").is_file()
    assert (target / "tests" / "test_api.py").is_file()
    assert (target / "map.json").is_file()
    assert "def create_" in (target / "src" / "routes.py").read_text(encoding="utf-8")
    assert not list(target.rglob("__pycache__"))


def test_build_refuses_existing_target(todo_spec, templates_root, tmp_path):
    _lock(tmp_path, templates_root)
    (tmp_path / "out").mkdir()
    with pytest.raises(NlzError) as caught:
        build(todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    assert caught.value.code == "E_WRITE"


def test_build_refuses_escape(todo_spec, templates_root, tmp_path):
    _lock(tmp_path, templates_root)
    with pytest.raises(NlzError) as caught:
        build(todo_spec, "../escape", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    assert caught.value.code == "E_WRITE"


def test_build_requires_locked_templates(todo_spec, templates_root, tmp_path):
    with pytest.raises(NlzError) as caught:
        build(todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    assert caught.value.code == "E_LOCK"


def test_build_requires_decisions_for_delegated_slot(todo_spec, templates_root, tmp_path):
    _lock(tmp_path, templates_root)
    with pytest.raises(NlzError) as caught:
        build(todo_spec, "out", tmp_path, templates_root=templates_root)
    assert caught.value.code == "E_SLOT"


def test_gate_failure_leaves_nothing_behind(todo_spec, templates_root, tmp_path):
    broken_root = tmp_path / "templates"
    shutil.copytree(templates_root, broken_root)
    template = broken_root / "py-fastapi" / "routes.py.tpl"
    template.write_text(
        template.read_text(encoding="utf-8").replace(
            "def create_{{ident}}(body: models.{{ident}}In) -> dict:",
            "def create_{{ident}}(body: models.{{ident}}In -> dict:"
        ),
        encoding="utf-8",
    )
    write_lock(broken_root, tmp_path / "templates.lock")
    with pytest.raises(NlzError) as caught:
        build(
            todo_spec,
            "out",
            tmp_path,
            templates_root=broken_root,
            decisions={"路由": "/todos"},
        )
    assert caught.value.code == "E_GATE"
    assert "[compile]" in caught.value.message
    assert not (tmp_path / "out").exists()
    assert not list(tmp_path.glob(".nlz-*")), "临时目录必须被删掉"


def test_two_builds_are_byte_identical(todo_spec, templates_root, tmp_path):
    _lock(tmp_path, templates_root)
    first = build(todo_spec, "a", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    second = build(todo_spec, "b", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    for path in sorted(first.rglob("*")):
        if path.is_dir():
            continue
        other = second / path.relative_to(first)
        assert path.read_bytes() == other.read_bytes(), path.relative_to(first)


def test_second_stack_is_rejected_with_clear_message(templates_root, tmp_path):
    spec = parse("包 t\n栈 rust/axum/api\n实体 a: x:str\n", "s.nlz")
    _lock(tmp_path, templates_root)
    with pytest.raises(NlzError) as caught:
        build(spec, "out", tmp_path, templates_root=templates_root)
    assert "不认识的栈" in caught.value.message


def test_products_carry_template_lock_watermark(todo_spec, templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(
        todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"}
    )
    lock_id = hashlib.sha256((tmp_path / "templates.lock").read_bytes()).hexdigest()[:12]
    for name in ("src/main.py", "src/models.py", "src/routes.py", "src/db.py", "tests/test_api.py"):
        text = (target / name).read_text(encoding="utf-8")
        assert f"模板锁 {lock_id}" in text, name
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["template_lock"] == lock_id
