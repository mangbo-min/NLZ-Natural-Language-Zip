"""片段槽：限行、禁结构、查符号；语义对错交给门禁；每行都能追回说明书。"""

import json

import pytest

from nlz.errors import NlzError
from nlz.expand import expand, requests_for
from nlz.expand import render_text
from nlz.lock import write_lock
from nlz.mapfile import explain
from nlz.parse import parse
from nlz.slots import requests_json
from nlz.write import build

SPEC = """包 todo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
槽 路由 = /tasks
槽 校验片段 = ?
测试 POST /tasks 带 title="买菜" 期望 201
测试 GET /tasks 期望 200
"""

GOOD = {"校验片段": 'payload.setdefault("done", False)'}


def _spec(extra: str = ""):
    return parse(SPEC + extra, "f.nlz")


@pytest.fixture(autouse=True)
def _locked_templates(tmp_path, templates_root):
    """每个用例都先有一份当前模板的锁：build 的第一步就是校验锁。"""
    write_lock(templates_root, tmp_path / "templates.lock")


def _template_dir(templates_root):
    return templates_root / "py-fastapi"


def test_fragment_is_rendered_with_indent(todo_spec, templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(_spec(), "out", tmp_path, templates_root=templates_root, decisions=GOOD)
    source = (target / "src" / "routes.py").read_text(encoding="utf-8")
    assert '    payload.setdefault("done", False)' in source


def test_fragment_lines_map_back_to_the_slot_line(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(_spec(), "out", tmp_path, templates_root=templates_root, decisions=GOOD)
    source = (target / "src" / "routes.py").read_text(encoding="utf-8").split("\n")
    number = next(i for i, line in enumerate(source, 1) if "setdefault" in line)
    result = explain(target, str(target / "src" / "routes.py"), number)
    assert result.nlz == 5
    assert "槽 校验片段" in result.nlz_text
    assert result.slots["校验片段"].startswith("片段 1 行 sha256:")


def test_fallback_used_when_slot_not_declared(templates_root, tmp_path):
    spec = parse(
        '包 todo\n栈 py/fastapi/sqlite\n实体 任务: id:int, title:str\n测试 GET /tasks 期望 200\n',
        "f.nlz",
    )
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(spec, "out", tmp_path, templates_root=templates_root)
    assert "    return None" in (target / "src" / "routes.py").read_text(encoding="utf-8")


def test_fragment_must_be_delegated_not_pinned(templates_root):
    spec = parse(SPEC.replace("槽 校验片段 = ?", "槽 校验片段 = return None"), "f.nlz")
    with pytest.raises(NlzError) as caught:
        expand(spec, _template_dir(templates_root))
    assert "不能钉死" in caught.value.message


def test_max_lines_enforced(templates_root, tmp_path):
    long_body = "\n".join(['payload.get("done")'] * 5)
    with pytest.raises(NlzError) as caught:
        build(
            _spec(),
            "out",
            tmp_path,
            templates_root=templates_root,
            decisions={"校验片段": long_body},
        )
    assert "超过上限 4 行" in caught.value.message


@pytest.mark.parametrize(
    "body,needle",
    [
        ('import os\nos.system("echo hi")', "不允许 Import"),
        ('def helper():\n    return 1', "不允许 FunctionDef"),
        ("f = lambda: 1", "不允许 Lambda"),
        ('raise HTTPException(400, str(os.name))', "允许表以外"),
        ("if payload.get(:", "不是合法的 Python 函数体"),
        ("payload.__class__", "__class__"),
    ],
)
def test_bad_fragments_are_rejected_before_gate(body, needle, templates_root, tmp_path):
    with pytest.raises(NlzError) as caught:
        build(
            _spec(),
            "out",
            tmp_path,
            templates_root=templates_root,
            decisions={"校验片段": body},
        )
    assert caught.value.code == "E_SLOT"
    assert needle in caught.value.message
    assert not (tmp_path / "out").exists()


def test_wrong_semantics_is_caught_by_gate_and_nothing_lands(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    with pytest.raises(NlzError) as caught:
        build(
            _spec(),
            "out",
            tmp_path,
            templates_root=templates_root,
            decisions={"校验片段": 'raise HTTPException(400, "总是不行")'},
        )
    assert caught.value.code == "E_GATE"
    assert "[test]" in caught.value.message
    assert not (tmp_path / "out").exists()
    assert not list(tmp_path.glob(".nlz-*"))


def test_placeholder_must_be_alone_on_its_line(templates_root):
    spec = _spec()
    context = expand(spec, _template_dir(templates_root), GOOD).context
    with pytest.raises(NlzError) as caught:
        render_text("x {{片段:校验片段}}\n", "t.tpl", context)
    assert "必须独占一行" in caught.value.message


def test_slots_json_describes_fragment(todo_spec, templates_root):
    payload = requests_json(requests_for({"slots": {"校验片段": {
        "type": "fragment",
        "question": "q",
        "max_lines": 4,
        "allowed": ["payload"],
        "fallback": "return None",
    }}}), {"校验片段"})
    item = payload[0]
    assert item["type"] == "fragment"
    assert item["max_lines"] == 4
    assert item["allowed"] == ["payload"]
    assert item["fallback"] == "return None"
    assert item["delegated"] is True
    assert "options" not in item


def test_fragment_cannot_call_format(templates_root):
    """format 的 {} 字段能穿透 Attribute/Name 白名单，必须直接禁掉。"""
    from nlz.expand import validate_fragment
    from nlz.slots import SlotRequest

    request = SlotRequest(
        "校验片段",
        "额外校验",
        (),
        None,
        "fragment",
        "return None",
        4,
        ("payload", "str", "len", "HTTPException"),
    )
    with pytest.raises(NlzError) as caught:
        validate_fragment('raise HTTPException(400, "{0.__class__}".format(payload))', request, 7)
    assert "format" in str(caught.value)
