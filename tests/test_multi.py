"""多实体：一个包多个资源。路由必须显式，规则/测试按实体归属，产物是单应用多路由。"""

import json

import pytest

from nlz.errors import NlzError, ParseError
from nlz.expand import expand, read_meta, resolve
from nlz.lock import write_lock
from nlz.mapfile import explain
from nlz.parse import parse
from nlz.write import build

ROOT_META = None


def _meta(templates_root):
    return read_meta(templates_root / "py-fastapi")


SHOP = """包 shop
栈 py/fastapi/sqlite
实体 商品: id:int, name:str, price:int=0
实体 订单: id:int, note:str
路由 商品 = /products
路由 订单 = /orders
规则 商品.name为空 -> 400 "商品名不能为空"
规则 订单.note为空 -> 400 "备注不能为空"
测试 商品 POST /products 带 name="" 期望 400
测试 商品 GET /products 期望 200
测试 订单 POST /orders 带 note="" 期望 400
测试 订单 GET /orders 期望 200
"""


def _spec():
    return parse(SHOP, "shop.nlz")


def test_parse_multi_entities_and_routes():
    spec = _spec()
    assert [entity.name for entity in spec.entities] == ["商品", "订单"]
    assert spec.routes == {"商品": "/products", "订单": "/orders"}
    assert spec.route_lines["订单"] == 6


def test_rules_and_tests_are_scoped():
    spec = _spec()
    assert [rule.entity for rule in spec.rules] == ["商品", "订单"]
    assert [case.entity for case in spec.tests] == ["商品", "商品", "订单", "订单"]


def test_multi_requires_entity_qualifier_on_rules():
    bad = SHOP.replace('规则 订单.note为空 -> 400 "备注不能为空"', '规则 note为空 -> 400 "备注不能为空"')
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "必须带实体名" in caught.value.message


def test_multi_requires_entity_qualifier_on_tests():
    bad = SHOP.replace("测试 订单 GET /orders 期望 200", "测试 GET /orders 期望 200")
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "必须带实体名" in caught.value.message


def test_multi_requires_route_for_every_entity():
    bad = SHOP.replace("路由 订单 = /orders\n", "")
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "没有写路由" in caught.value.message


def test_duplicate_route_rejected():
    bad = SHOP.replace("路由 订单 = /orders", "路由 订单 = /products")
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "同时使用" in caught.value.message


def test_rule_field_must_belong_to_its_entity():
    bad = SHOP.replace('规则 订单.note为空', "规则 订单.price为空")
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "不存在的字段" in caught.value.message


def test_reconcile_is_per_entity():
    bad = SHOP.replace('测试 商品 POST /products 带 name="" 期望 400\n', "")
    with pytest.raises(ParseError) as caught:
        parse(bad, "s.nlz")
    assert "实体 '商品'" in caught.value.message


def test_expand_builds_two_entity_contexts(templates_root):
    context = expand(_spec(), templates_root / "py-fastapi").context
    assert [item["ident"] for item in context["entities"]] == ["商品", "订单"]
    assert [item["route"] for item in context["entities"]] == ["/products", "/orders"]
    assert context["entities"][1]["tests"][0]["func"] == "test_订单_1"


def test_slot_route_is_refused_for_multi(templates_root):
    bad = SHOP.replace("路由 订单 = /orders", "路由 订单 = /orders\n槽 路由 = /items")
    with pytest.raises(NlzError) as caught:
        expand(parse(bad, "s.nlz"), templates_root / "py-fastapi")
    assert "不要用 槽 路由" in caught.value.message


def test_fragment_slot_refused_for_multi(templates_root):
    bad = SHOP.replace("路由 订单 = /orders", "路由 订单 = /orders\n槽 校验片段 = ?")
    with pytest.raises(NlzError) as caught:
        expand(parse(bad, "s.nlz"), templates_root / "py-fastapi")
    assert "多实体暂不支持片段槽" in caught.value.message


def test_build_multi_produces_two_resources(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(_spec(), "out", tmp_path, templates_root=templates_root)
    models = (target / "src" / "models.py").read_text(encoding="utf-8")
    routes = (target / "src" / "routes.py").read_text(encoding="utf-8")
    assert "class 商品In" in models
    assert "class 订单In" in models
    assert 'post("/products"' in routes
    assert 'post("/orders"' in routes
    tests = (target / "tests" / "test_api.py").read_text(encoding="utf-8")
    assert "def test_商品_1" in tests
    assert "def test_订单_1" in tests


def test_multi_map_points_to_second_entity(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(_spec(), "out", tmp_path, templates_root=templates_root)
    lines = (target / "src" / "models.py").read_text(encoding="utf-8").split("\n")
    number = next(i for i, line in enumerate(lines, 1) if "class 订单In" in line)
    result = explain(target, str(target / "src" / "models.py"), number)
    assert result.nlz == _spec().entities[1].line
    assert "实体 订单" in result.nlz_text


def test_multi_build_is_deterministic(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    first = build(_spec(), "a", tmp_path, templates_root=templates_root)
    second = build(_spec(), "b", tmp_path, templates_root=templates_root)
    for path in sorted(first.rglob("*")):
        if path.is_dir():
            continue
        assert path.read_bytes() == (second / path.relative_to(first)).read_bytes()
