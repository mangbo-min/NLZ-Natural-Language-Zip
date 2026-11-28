"""测试骨架：把 src 放进 import 路径，并给所有测试共用两个 fixture。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TEMPLATES = ROOT / "templates"
EXAMPLES = ROOT / "examples"


@pytest.fixture()
def templates_root():
    return TEMPLATES


@pytest.fixture()
def examples_dir():
    return EXAMPLES


@pytest.fixture()
def todo_spec():
    from nlz.parse import parse

    return parse((EXAMPLES / "todo.nlz").read_text(encoding="utf-8"), "examples/todo.nlz")
