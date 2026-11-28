"""槽位协议：题面、决策、默认值、错误。"""

import json

import pytest

from nlz.errors import NlzError
from nlz.slots import load_decisions, requests_for, requests_json, resolve

META = {
    "slots": {
        "路由": {
            "question": "前缀？",
            "default": "/tasks",
            "options": [
                {"letter": "A", "value": "/tasks", "label": "任务", "when": "任务"},
                {"letter": "B", "value": "/todos", "label": "待办", "when": "待办"},
            ],
        },
        "错误语言": {
            "question": "语言？",
            "options": [{"value": "zh"}, {"value": "en"}],
        },
    }
}


def test_requests_keep_order_and_letters():
    requests = requests_for(META)
    assert [request.name for request in requests] == ["路由", "错误语言"]
    assert [option.letter for option in requests[1].options] == ["A", "B"]


def test_default_used_when_no_decision():
    assert resolve(requests_for(META), {"错误语言": "zh"})["路由"] == "/tasks"


def test_letter_and_value_both_accepted():
    requests = requests_for(META)
    assert resolve(requests, {"路由": "B", "错误语言": "en"})["路由"] == "/todos"
    assert resolve(requests, {"路由": "/todos", "错误语言": "en"})["路由"] == "/todos"


def test_unknown_slot_rejected():
    with pytest.raises(NlzError) as caught:
        resolve(requests_for(META), {"不存在的槽": "x"})
    assert caught.value.code == "E_SLOT"


def test_value_outside_options_rejected():
    with pytest.raises(NlzError) as caught:
        resolve(requests_for(META), {"错误语言": "fr"})
    assert caught.value.code == "E_SLOT"
    assert "可选" in caught.value.message


def test_missing_default_and_decision_rejected():
    meta = {"slots": {"x": {"options": [{"value": "a"}]}}}
    with pytest.raises(NlzError) as caught:
        resolve(requests_for(meta), {})
    assert "既没有决策也没有默认值" in caught.value.message


def test_delegated_flag_in_json():
    payload = requests_json(requests_for(META), {"路由"})
    assert payload[0]["delegated"] is True
    assert payload[1]["delegated"] is False


def test_load_decisions(tmp_path):
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"路由": "B"}), encoding="utf-8")
    assert load_decisions(path) == {"路由": "B"}


def test_load_decisions_rejects_garbage(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(NlzError) as caught:
        load_decisions(path)
    assert caught.value.code == "E_SLOT"


def test_load_decisions_rejects_non_object(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(NlzError):
        load_decisions(path)
