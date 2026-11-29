"""显式宏引用：`用 crud-fa@1` 必须和模板声明一致；manifest 记下来。"""

import json
import shutil

import pytest

from nlz.errors import NlzError, ParseError
from nlz.expand import expand
from nlz.lock import write_lock
from nlz.parse import parse
from nlz.write import build

BASE = """包 t
栈 py/fastapi/sqlite
实体 任务: id:int, title:str
测试 GET /tasks 期望 200
"""


def _spec(text=BASE):
    return parse(text, "m.nlz")


def test_parse_macro_reference():
    spec = _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 crud-fa@1\n"))
    assert spec.macro == "crud-fa"
    assert spec.macro_version == 1
    assert spec.macro_line == 3


@pytest.mark.parametrize(
    "line,needle",
    [
        ("用 crud-fa\n", "用 的写法"),
        ("用 crud-fa@x\n", "用 的写法"),
        ("用 @1\n", "用 的写法"),
    ],
)
def test_bad_macro_syntax(line, needle):
    with pytest.raises(ParseError) as caught:
        _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n" + line))
    assert needle in caught.value.message


def test_duplicate_macro_rejected():
    with pytest.raises(ParseError) as caught:
        _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 a@1\n用 b@2\n"))
    assert "只能写一次" in caught.value.message


def test_manifest_records_explicit_macro(templates_root, tmp_path):
    spec = _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 crud-fa@1\n"))
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(spec, "out", tmp_path, templates_root=templates_root)
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["macro"] == {"name": "crud-fa", "version": 1, "explicit": True}


def test_manifest_records_implicit_macro(templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    target = build(_spec(), "out", tmp_path, templates_root=templates_root)
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["macro"]["name"] == "crud-fa"
    assert manifest["macro"]["version"] == 1
    assert manifest["macro"]["explicit"] is False


def test_wrong_version_is_macro_error(templates_root):
    spec = _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 crud-fa@2\n"))
    with pytest.raises(NlzError) as caught:
        expand(spec, templates_root / "py-fastapi")
    assert caught.value.code == "E_MACRO"
    assert "宏不匹配" in caught.value.message


def test_wrong_name_is_macro_error(templates_root):
    spec = _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 other@1\n"))
    with pytest.raises(NlzError) as caught:
        expand(spec, templates_root / "py-fastapi")
    assert "宏不匹配" in caught.value.message


def test_macro_declared_by_template_but_template_lacks_it(tmp_path, templates_root):
    copy = tmp_path / "templates"
    shutil.copytree(templates_root, copy)
    meta_path = copy / "py-fastapi" / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.pop("macro")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    spec = _spec(BASE.replace("栈 py/fastapi/sqlite\n", "栈 py/fastapi/sqlite\n用 crud-fa@1\n"))
    with pytest.raises(NlzError) as caught:
        expand(spec, copy / "py-fastapi")
    assert caught.value.code == "E_MACRO"
    assert "没有声明宏" in caught.value.message
