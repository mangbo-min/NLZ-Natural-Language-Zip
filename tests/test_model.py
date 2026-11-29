"""模型客户端里不依赖网络的部分：围栏剥离、字母解析、题面。"""

import pytest

from nlz.errors import NlzError
from nlz.model import fragment_prompt, letter_prompt, parse_letter, strip_fences
from nlz.slots import Option, SlotRequest


def _choice():
    return SlotRequest(
        name="路由",
        question="接口前缀？",
        options=(
            Option("A", "/tasks", "任务", "任务实体"),
            Option("B", "/todos", "待办", "待办清单"),
        ),
        default="/tasks",
    )


def _fragment():
    return SlotRequest(
        name="校验片段",
        question="title 为空就拒绝",
        options=(),
        default=None,
        type="fragment",
        max_lines=4,
        allowed=("payload", "str", "len", "HTTPException"),
    )


def test_strip_fences_removes_markdown():
    text = '```python\nif x:\n    raise HTTPException(400, "no")\n```'
    assert strip_fences(text) == 'if x:\n    raise HTTPException(400, "no")'


def test_strip_fences_keeps_plain_code():
    assert strip_fences('\nif x:\n    pass\n\n') == "if x:\n    pass"


def test_letter_prompt_lists_options():
    prompt = letter_prompt(_choice())
    assert "A. 值=/tasks" in prompt
    assert "B. 值=/todos" in prompt
    assert "只回一个字母" in prompt


def test_parse_letter_maps_to_value():
    assert parse_letter("B", _choice()) == "/todos"


def test_parse_letter_tolerates_trailing_text():
    assert parse_letter(" B。", _choice()) == "/todos"


@pytest.mark.parametrize("answer", ["", "Z", "我觉得选 B"])
def test_parse_letter_rejects_noise(answer):
    with pytest.raises(NlzError) as caught:
        parse_letter(answer, _choice())
    assert caught.value.code == "E_SLOT"


def test_fragment_prompt_contains_constraints():
    prompt = fragment_prompt(_fragment())
    assert "最多 4 个非空行" in prompt
    assert "payload, str, len, HTTPException" in prompt
    assert "raise HTTPException(400" in prompt


def test_fragment_prompt_includes_behavior_cases():
    prompt = fragment_prompt(_fragment(), context="  测试 POST /x 带 title=\"\" 期望 400")
    assert "行为用例" in prompt
    assert "期望 400" in prompt
