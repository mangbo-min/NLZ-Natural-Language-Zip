"""输入编译器：任务包结构、Schema 放行、缺失追问。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nlz.errors import NlzError
from nlz.expand import read_meta
from nlz.parse import parse
from nlz.tasks import check_decisions, task_package

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
META = read_meta(ROOT / "templates" / "py-fastapi")
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}


def _spec(text: str):
    return parse(text, "t.nlz")


def test_package_shape(todo_spec):
    package = task_package(todo_spec, META)
    assert package["task_type"] == "nlz.build"
    assert package["schema"]["additionalProperties"] is False
    assert package["schema"]["required"] == ["路由"]
    assert "/todos" in package["schema"]["properties"]["路由"]["enum"]


def test_fragment_slot_schema(todo_spec):
    char = task_package(todo_spec, META)["schema"]["properties"]["校验片段"]
    assert char["max_lines"] == 4
    assert char["allowed"] == ["payload", "str", "len", "HTTPException"]
    assert char["fallback"] == "return None"


def test_fragment_hint_in_schema_and_question():
    spec = parse(
        (EXAMPLES / "fragment.nlz").read_text(encoding="utf-8"), "examples/fragment.nlz"
    )
    package = task_package(spec, META)
    hint = package["schema"]["properties"]["校验片段"]["hint"]
    assert isinstance(hint, str)
    assert "len(" in hint and "done" in hint
    assert hint in package["questions"]["校验片段"]


def test_fragment_hint_none_is_explicit():
    spec = _spec(
        "包 t\n栈 py/fastapi/sqlite\n实体 a: title:str\n槽 路由 = /tasks\n槽 校验片段 = ?\n"
        '测试 POST /tasks 带 title="x" 期望 201\n测试 GET /tasks 期望 200\n'
    )
    package = task_package(spec, META)
    assert package["schema"]["properties"]["校验片段"]["hint"] is None
    assert "无法从用例归纳" in package["questions"]["校验片段"]


def test_evidence_carries_line_numbers(todo_spec):
    package = task_package(todo_spec, META)
    lines = {item["line"]: item["text"] for item in package["evidence"]}
    assert lines[2].startswith("包 todo")
    assert any("实体 任务" in text for text in lines.values())
    assert any("槽 路由" in text for text in lines.values())
    assert any(text.startswith("测试 ") for text in lines.values())


def test_questions_explain_what_to_ask(todo_spec):
    questions = task_package(todo_spec, META)["questions"]
    assert "路由" in questions
    assert "可选" in questions["路由"]


def test_check_ok_fills_defaults(todo_spec):
    resolved = check_decisions(todo_spec, META, {"路由": "/todos"})
    assert resolved["路由"] == "/todos"
    assert resolved["错误语言"] == "zh"
    assert resolved["校验片段"] == "return None"


def test_check_rejects_missing_decision(todo_spec):
    with pytest.raises(NlzError) as caught:
        check_decisions(todo_spec, META, {})
    assert caught.value.code == "E_SLOT"
    assert "追问" in caught.value.message
    assert "路由" in caught.value.message


def test_check_rejects_unknown_slot(todo_spec):
    with pytest.raises(NlzError) as caught:
        check_decisions(todo_spec, META, {"路由": "/tasks", "颜色": "red"})
    assert "多出来的槽位" in caught.value.message


def test_check_rejects_value_outside_enum(todo_spec):
    with pytest.raises(NlzError) as caught:
        check_decisions(todo_spec, META, {"路由": "/books"})
    assert "不在选项里" in caught.value.message


def test_check_rejects_non_string():
    spec = _spec('包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = /tasks\n测试 GET /tasks 期望 200\n')
    with pytest.raises(NlzError) as caught:
        check_decisions(spec, META, {"路由": 1})
    assert "必须是字符串" in caught.value.message


def test_check_rejects_conflict_with_pinned_value():
    spec = _spec(
        '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = /tasks\n'
        '槽 错误语言 = zh\n测试 GET /tasks 期望 200\n'
    )
    with pytest.raises(NlzError) as caught:
        check_decisions(spec, META, {"错误语言": "en"})
    assert "冲突" in caught.value.message


def test_cli_tasks_emits_json():
    result = subprocess.run(
        [sys.executable, "-m", "nlz", "tasks", str(EXAMPLES / "todo.nlz")],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["package"] == "todo"
    assert payload["schema"]["required"] == ["路由"]


def test_cli_tasks_with_decisions_validates():
    good = subprocess.run(
        [
            sys.executable, "-m", "nlz", "tasks", str(EXAMPLES / "todo.nlz"),
            "--decisions", str(EXAMPLES / "decisions.json"),
        ],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert good.returncode == 0, good.stderr
    assert json.loads(good.stdout)["decisions_valid"] is True

    bad = subprocess.run(
        [
            sys.executable, "-m", "nlz", "tasks", str(EXAMPLES / "todo.nlz"),
            "--decisions", str(EXAMPLES / "fragment.decisions.json"),
        ],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert bad.returncode == 1
    assert "E_SLOT" in bad.stderr
