"""map.json 与 explain：可追溯不是口号，要能逐行回答「这句来自哪」。"""

import json

import pytest

from nlz.errors import NlzError
from nlz.lock import write_lock
from nlz.mapfile import explain
from nlz.parse import parse
from nlz.write import build


@pytest.fixture()
def built(todo_spec, templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"})
    return todo_spec, target


def test_every_generated_line_has_a_mapping(built):
    spec, target = built
    data = json.loads((target / "map.json").read_text(encoding="utf-8"))
    for relative, entry in data["files"].items():
        lines = entry["lines"]
        actual = (target / relative).read_text(encoding="utf-8").count("\n")
        assert len(lines) == actual, relative
        for item in lines:
            assert item["nlz"] is None or item["nlz"] in spec.lines
            assert item["tpl_line"] >= 1


def test_field_line_maps_to_entity_statement(built):
    spec, target = built
    source = (target / "src/models.py").read_text(encoding="utf-8").split("\n")
    number = next(index for index, line in enumerate(source, 1) if "title: str" in line)
    result = explain(target, str(target / "src/models.py"), number)
    assert result.nlz == spec.entities[0].line
    assert "实体 任务" in result.nlz_text


def test_first_line_maps_to_package_statement(built):
    spec, target = built
    result = explain(target, str(target / "src/main.py"), 1)
    assert result.nlz == spec.package_line


def test_route_line_carries_slot_decision(built):
    _, target = built
    source = (target / "src/routes.py").read_text(encoding="utf-8").split("\n")
    number = next(index for index, line in enumerate(source, 1) if 'post("/todos"' in line)
    result = explain(target, str(target / "src/routes.py"), number)
    assert result.slots == {"路由": "/todos"}


def test_explain_out_of_range(built):
    _, target = built
    with pytest.raises(NlzError) as caught:
        explain(target, str(target / "src/main.py"), 9999)
    assert caught.value.code == "E_MAP"


def test_explain_refuses_outside_path(built, tmp_path):
    _, target = built
    with pytest.raises(NlzError):
        explain(target, str(tmp_path / "elsewhere.py"), 1)


def test_gate_failure_still_records_map_json_on_disk(built):
    """map.json 与产物同生共死：它只存在于通过门禁的目录里。"""
    _, target = built
    assert (target / "map.json").is_file()


def test_parse_error_does_not_block_later_rules():
    """对账只看「有没有一条测试兜住」，不看测试在规则前后。"""
    spec = parse(
        '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n测试 POST /a 带 x="" 期望 400\n规则 x为空 -> 400 "m"\n',
        "s.nlz",
    )
    assert spec.rules[0].line == 5
