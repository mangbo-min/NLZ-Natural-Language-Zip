"""路由器：写死 > 决策文件 > 模型；失败降级不重试；填不满就追问。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nlz.errors import NlzError
from nlz.expand import read_meta
from nlz.parse import parse
from nlz.router import route

ROOT = Path(__file__).resolve().parents[1]
META = read_meta(ROOT / "templates" / "py-fastapi")
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}


def _fragment_spec():
    return parse(
        '包 t\n栈 py/fastapi/sqlite\n实体 a: title:str\n槽 路由 = /tasks\n'
        '槽 校验片段 = ?\n测试 POST /tasks 带 title="x" 期望 201\n测试 GET /tasks 期望 200\n',
        "t.nlz",
    )


def test_pinned_only_needs_no_source():
    spec = parse('包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = /tasks\n', "t.nlz")
    chosen, attempts = route(spec, META)
    assert chosen["路由"] == "/tasks"
    assert attempts == ()


def test_decisions_file_fills_delegated_slot(todo_spec):
    chosen, attempts = route(todo_spec, META, {"路由": "/todos"})
    assert chosen["路由"] == "/todos"
    assert attempts == ()


def test_model_source_called_only_for_missing(todo_spec):
    calls = []

    def source(missing):
        calls.append([request.name for request in missing])
        return {"路由": "B"}

    chosen, attempts = route(todo_spec, META, None, [("model", source)])
    assert calls == [["路由"]]
    assert chosen["路由"] == "/todos"
    assert attempts[0].source == "model"
    assert attempts[0].filled == {"路由": "/todos"}


def test_source_sees_only_undeclared_remaining(todo_spec):
    def source(missing):
        return {request.name: "/items" for request in missing}

    chosen, _ = route(todo_spec, META, {"路由": "/todos"}, [("model", source)])
    assert chosen["路由"] == "/todos"


def test_garbage_from_model_degrades_to_question(todo_spec):
    def source(missing):
        return {"路由": "/nope"}

    with pytest.raises(NlzError) as caught:
        route(todo_spec, META, None, [("model", source)])
    message = caught.value.message
    assert "追问" in message
    assert "路由" in message
    assert "可选" in message


def test_source_exception_is_recorded_and_degrades(todo_spec):
    def broken(missing):
        raise NlzError("E_SLOT", "模型连不上")

    with pytest.raises(NlzError) as caught:
        route(todo_spec, META, None, [("model", broken)])
    assert "追问" in caught.value.message


def test_second_source_fills_what_first_missed(todo_spec):
    def first(missing):
        return {}

    def second(missing):
        return {"路由": "C"}

    chosen, attempts = route(todo_spec, META, None, [("a", first), ("b", second)])
    assert chosen["路由"] == "/items"
    assert [attempt.source for attempt in attempts] == ["a", "b"]


def test_fragment_source_validated_by_engine():
    def source(missing):
        return {"校验片段": 'payload.setdefault("done", False)'}

    chosen, _ = route(_fragment_spec(), META, None, [("frag", source)])
    assert chosen["校验片段"] == 'payload.setdefault("done", False)'


def test_invalid_fragment_degrades_with_allowlist():
    def source(missing):
        return {"校验片段": "import os"}

    with pytest.raises(NlzError) as caught:
        route(_fragment_spec(), META, None, [("frag", source)])
    message = caught.value.message
    assert "允许" in message
    assert "校验片段" in message


def test_conflict_between_pinned_and_decision():
    spec = parse(
        '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 路由 = /tasks\n槽 错误语言 = zh\n', "t.nlz"
    )
    with pytest.raises(NlzError) as caught:
        route(spec, META, {"错误语言": "en"})
    assert "冲突" in caught.value.message


def test_unknown_decision_key_rejected(todo_spec):
    with pytest.raises(NlzError) as caught:
        route(todo_spec, META, {"路由": "/tasks", "颜色": "red"})
    assert "模板不认识" in caught.value.message


def test_cli_fill_with_decisions(tmp_path, examples_dir):
    out = tmp_path / "d.json"
    result = subprocess.run(
        [
            sys.executable, "-m", "nlz", "fill", str(examples_dir / "todo.nlz"),
            "-o", str(out), "--decisions", str(examples_dir / "decisions.json"),
        ],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["路由"] == "/todos"


def test_cli_fill_without_sources_asks_question(tmp_path, examples_dir):
    result = subprocess.run(
        [sys.executable, "-m", "nlz", "fill", str(examples_dir / "todo.nlz"), "-o", str(tmp_path / "x.json")],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "追问" in result.stderr
    assert not (tmp_path / "x.json").exists()
