"""片段条件归纳：每种谓词 + 归纳不出返回 None。

断言语义（把 hint 当表达式在样例 payload 上求值），不做文本比对。
"""

from pathlib import Path

from nlz.parse import parse
from nlz.tasks import infer_fragment_hint

ROOT = Path(__file__).resolve().parents[1]


def _infer(text: str):
    return infer_fragment_hint(parse(text, "t.nlz"))


def _eval(hint: str, payload: dict) -> bool:
    return bool(eval(hint, {"__builtins__": {}}, {"payload": payload, "len": len, "str": str}))


def _spec(entity: str, tests: list[str], rules: list[str] | None = None) -> str:
    lines = ["包 t", "栈 py/fastapi/sqlite", f"实体 {entity}", "槽 路由 = /tasks", "槽 校验片段 = ?"]
    lines.extend(rules or [])
    lines.extend(tests)
    return "\n".join(lines) + "\n"


def test_empty_string_predicate():
    hint = _infer(
        _spec(
            "a: title:str",
            [
                '测试 POST /tasks 带 title="x" 期望 201',
                '测试 POST /tasks 带 title="" 期望 400',
                "测试 GET /tasks 期望 200",
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"title": ""}) is True
    assert _eval(hint, {"title": "   "}) is True
    assert _eval(hint, {"title": "x"}) is False


def test_rule_covered_empty_is_not_fragment_business():
    hint = _infer(
        _spec(
            "a: title:str",
            [
                '测试 POST /tasks 带 title="x" 期望 201',
                '测试 POST /tasks 带 title="" 期望 400',
                "测试 GET /tasks 期望 200",
            ],
            rules=['规则 title为空 -> 400 "标题不能为空"'],
        )
    )
    assert hint is None, "规则已覆盖的空值 400 不该被归纳成片段条件"


def test_string_length_upper_bound():
    hint = _infer(
        _spec(
            "a: title:str",
            [
                '测试 POST /tasks 带 title="1234567890" 期望 201',
                '测试 POST /tasks 带 title="12345678901" 期望 400',
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"title": "12345678901"}) is True
    assert _eval(hint, {"title": "1234567890"}) is False


def test_string_length_lower_bound():
    hint = _infer(
        _spec(
            "a: title:str",
            [
                '测试 POST /tasks 带 title="abcdefghij" 期望 201',
                '测试 POST /tasks 带 title="abc" 期望 400',
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"title": "abc"}) is True
    assert _eval(hint, {"title": "abcdefghij"}) is False


def test_numeric_lower_bound():
    hint = _infer(
        _spec(
            "a: n:int",
            ["测试 POST /tasks 带 n=5 期望 201", "测试 POST /tasks 带 n=0 期望 400"],
        )
    )
    assert hint is not None
    assert _eval(hint, {"n": 0}) is True
    assert _eval(hint, {"n": 5}) is False


def test_numeric_upper_bound():
    hint = _infer(
        _spec(
            "a: n:int",
            ["测试 POST /tasks 带 n=5 期望 201", "测试 POST /tasks 带 n=100 期望 400"],
        )
    )
    assert hint is not None
    assert _eval(hint, {"n": 100}) is True
    assert _eval(hint, {"n": 5}) is False


def test_numeric_range_both_sides():
    hint = _infer(
        _spec(
            "a: n:int",
            [
                "测试 POST /tasks 带 n=5 期望 201",
                "测试 POST /tasks 带 n=0 期望 400",
                "测试 POST /tasks 带 n=100 期望 400",
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"n": 0}) is True
    assert _eval(hint, {"n": 100}) is True
    assert _eval(hint, {"n": 5}) is False


def test_enum_predicate():
    hint = _infer(
        _spec(
            "a: status:str",
            [
                '测试 POST /tasks 带 status="open" 期望 201',
                '测试 POST /tasks 带 status="done" 期望 201',
                '测试 POST /tasks 带 status="unknown" 期望 400',
                '测试 POST /tasks 带 status="flying" 期望 400',
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"status": "unknown"}) is True
    assert _eval(hint, {"status": "flying"}) is True
    assert _eval(hint, {"status": "open"}) is False
    assert _eval(hint, {"status": "done"}) is False


def test_bool_mutex_predicate():
    hint = _infer(
        _spec(
            "a: done:bool=false, archived:bool=false",
            [
                '测试 POST /tasks 带 done=true, archived=false 期望 201',
                '测试 POST /tasks 带 done=false, archived=false 期望 201',
                '测试 POST /tasks 带 done=true, archived=true 期望 400',
            ],
        )
    )
    assert hint is not None
    assert _eval(hint, {"done": True, "archived": True}) is True
    assert _eval(hint, {"done": True, "archived": False}) is False
    assert _eval(hint, {"done": False, "archived": False}) is False


def test_conjunction_from_example():
    spec = parse((ROOT / "examples" / "fragment.nlz").read_text(encoding="utf-8"), "examples/fragment.nlz")
    hint = infer_fragment_hint(spec)
    assert hint is not None
    reject = {"title": "这是一个特别特别长的标题", "done": True}
    accept = {"title": "买菜", "done": False}
    assert _eval(hint, reject) is True
    assert _eval(hint, accept) is False


def test_uninferable_returns_none():
    hint = _infer(
        _spec(
            "a: n:int",
            ["测试 POST /tasks 带 n=1 期望 201", "测试 POST /tasks 带 n=1 期望 400"],
        )
    )
    assert hint is None, "同 body 的 2xx/4xx 无法区分，不能硬凑"


def test_too_many_fields_missing_returns_none():
    # y / z 都有默认值，所以 x=1 的 201 用例是合法可过的；两个样本的字段集合不同，
    # 推不出「字段数」这类条件，只能是 None。
    hint = _infer(
        _spec(
            'a: x:int, y:str="d", z:str="e"',
            ["测试 POST /tasks 带 x=1 期望 201", '测试 POST /tasks 带 x=1, y="a" 期望 400'],
        )
    )
    assert hint is None


def test_hint_reaches_fragment_prompt():
    from nlz.model import fragment_prompt
    from nlz.slots import SlotRequest

    request = SlotRequest(
        "校验片段",
        "要不要再加一条额外校验？",
        (),
        None,
        "fragment",
        "return None",
        4,
        ("payload", "str", "len", "HTTPException"),
    )
    hint = 'len(str(payload.get("title") or "")) > 2'
    prompt = fragment_prompt(request, '测试 POST /x 带 title="xxx" 期望 400', hint=hint)
    assert "条件提示" in prompt
    assert hint in prompt
    assert "不要写成 if not" in prompt
