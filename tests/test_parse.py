"""parse：六条语句、行号、注释、坏样例。行号错了，源映射就全错。"""

import pytest

from nlz.errors import ParseError
from nlz.parse import parse

GOOD = """包 todo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
规则 title为空 -> 400 "标题不能为空"
测试 POST /tasks 带 title="" 期望 400
"""


def test_good_spec_fields():
    spec = parse(GOOD, "good.nlz")
    assert spec.package == "todo" and spec.package_line == 1
    assert spec.stack == "py/fastapi/sqlite" and spec.stack_line == 2
    assert spec.entities[0].name == "任务"
    assert [field.name for field in spec.entities[0].fields] == ["id", "title", "done"]
    assert spec.entities[0].fields[2].default is False
    assert spec.rules[0].status == 400
    assert spec.tests[0].body == {"title": ""}


def test_line_numbers_are_one_based_and_kept():
    spec = parse(GOOD, "good.nlz")
    assert spec.lines[1] == "包 todo"
    assert spec.lines[4].startswith("规则 ")
    assert spec.rules[0].line == 4
    assert spec.tests[0].line == 5


def test_comment_inside_quotes_is_kept():
    spec = parse('包 t\n栈 py/fastapi/sqlite\n实体 任务: title:str="a#b"\n', "c.nlz")
    assert spec.entities[0].fields[0].default == "a#b"


def test_comment_outside_quotes_is_stripped():
    spec = parse('包 t  # 名字\n栈 py/fastapi/sqlite\n', "c.nlz")
    assert spec.package == "t"


def test_blank_and_comment_lines_are_ignored():
    spec = parse("\n# 说明\n包 t\n\n栈 py/fastapi/sqlite\n", "c.nlz")
    assert spec.package_line == 3


def test_chinese_identifiers_are_allowed():
    spec = parse("包 待办\n栈 py/fastapi/sqlite\n实体 事项: 标题:str\n", "c.nlz")
    assert spec.entities[0].fields[0].name == "标题"


@pytest.mark.parametrize(
    "text,line,needle",
    [
        ("包 t\n栈 py/fastapi/sqlite\n实体 任务 title\n", 3, "缺少冒号"),
        ("包 t\n接口 x\n", 2, "未知语句"),
        ("栈 py/fastapi/sqlite\n", 1, "缺少 包"),
        ("包 t\n", 1, "缺少 栈"),
        ("包 t\n栈 py/fastapi/sqlite\n包 u\n", 3, "只能写一次"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:int\n实体 b: y:int\n", 3, "必须给每个实体写路由"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:decimal\n", 3, "只认 int/str/bool/float"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:int\n规则 y为空 -> 400 \"m\"\n测试 POST /a 带 x=1 期望 400\n", 4, "不存在的字段"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:int\n规则 x为空 -> 400 \"m\"\n测试 POST /a 带 x=1 期望 400\n", 4, "只支持 str"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n规则 x为空 -> 400 \"m\"\n", 4, "没有对应的测试"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n测试 POST /a 带 x=1 期望 200\n", 4, "与字段类型"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n测试 FETCH /a 期望 200\n", 4, "测试 写法"),
        ("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n规则 x为空 -> 200 \"m\"\n", 4, "规则 只支持"),
    ],
)
def test_bad_samples_report_line(text, line, needle):
    with pytest.raises(ParseError) as caught:
        parse(text, "bad.nlz")
    assert caught.value.line == line
    assert needle in caught.value.message


def test_rule_needs_matching_test_with_same_status():
    text = '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n规则 x为空 -> 400 "m"\n测试 POST /a 带 x="" 期望 422\n'
    with pytest.raises(ParseError) as caught:
        parse(text, "bad.nlz")
    assert caught.value.line == 4
    assert "没有对应的测试" in caught.value.message


def test_delegated_slot_is_none():
    spec = parse("包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = ?\n", "s.nlz")
    assert spec.slots == {"路由": None}
    assert spec.slot_lines == {"路由": 4}


def test_entity_with_only_id_is_rejected_at_its_line():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: id:int\n"
    with pytest.raises(ParseError) as caught:
        parse(text, "only-id.nlz")
    assert caught.value.line == 3
    assert "id 以外" in caught.value.message


def test_2xx_post_must_carry_required_fields():
    # email 没有默认值，请求体不写就是 422——2xx 用例永远过不了，必须在说明书这层拒。
    text = (
        "包 t\n栈 py/fastapi/sqlite\n实体 用户: name:str, email:str\n"
        '测试 POST /users 带 name="a" 期望 201\n'
    )
    with pytest.raises(ParseError) as caught:
        parse(text, "missing-required.nlz")
    assert caught.value.line == 4
    assert "缺必填字段 email" in caught.value.message


def test_4xx_post_may_omit_required_fields():
    # 4xx 用例本来就可能是「故意缺字段测 422」，不能拦。
    text = (
        "包 t\n栈 py/fastapi/sqlite\n实体 用户: name:str, email:str\n"
        '测试 POST /users 带 name="a" 期望 422\n'
    )
    spec = parse(text, "ok.nlz")
    assert spec.tests[0].status == 422


def test_patch_2xx_also_needs_required_fields():
    text = (
        "包 t\n栈 py/fastapi/sqlite\n实体 用户: name:str, email:str\n"
        '测试 PATCH /users/1 带 name="a" 期望 200\n'
    )
    with pytest.raises(ParseError) as caught:
        parse(text, "patch.nlz")
    assert "缺必填字段 email" in caught.value.message


def test_utf8_bom_is_not_a_statement():
    text = "\ufeff" + GOOD
    spec = parse(text, "bom.nlz")
    assert spec.package == "todo"
    assert spec.lines[1].startswith("包 todo")


def test_route_with_quote_is_rejected_at_its_line():
    text = '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n路由 a = /x"\n测试 GET /x 期望 200\n'
    with pytest.raises(ParseError) as caught:
        parse(text, "quote.nlz")
    assert caught.value.line == 4
    assert "不能含双引号" in caught.value.message


def test_test_path_with_backslash_is_rejected_at_its_line():
    text = '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n路由 a = /x\n测试 GET /x\\y 期望 200\n'
    with pytest.raises(ParseError) as caught:
        parse(text, "backslash.nlz")
    assert caught.value.line == 5
    assert "不能含双引号、反斜杠" in caught.value.message
