"""加固回归：这些输入以前会静默出错、到门禁才炸，或者干脆崩成 traceback。"""

import json
import shutil
from pathlib import Path

import pytest

from nlz.audit import audit
from nlz.errors import NlzError
from nlz.expand import expand
from nlz.parse import parse
from nlz.write import build


# --------------------------------------------------------------------------- #
# 解析层：默认值只允许字面量（不能变成代码）
# --------------------------------------------------------------------------- #


def test_int_default_must_be_integer_literal():
    text = '包 t\n栈 py/fastapi/sqlite\n实体 a: n:int=__import__("os").system("x")\n'
    with pytest.raises(NlzError.__base__) as caught:  # ParseError
        parse(text, "inj.nlz")
    assert "默认值必须是整数" in str(caught.value)


def test_float_default_rejects_nan():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: n:float=nan\n"
    with pytest.raises(Exception) as caught:
        parse(text, "nan.nlz")
    assert "有限数" in str(caught.value)


def test_bool_default_only_true_false():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: b:bool=yes\n"
    with pytest.raises(Exception) as caught:
        parse(text, "bool.nlz")
    assert "true/false" in str(caught.value)


def test_underscore_field_is_rejected():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: _x:str\n"
    with pytest.raises(Exception) as caught:
        parse(text, "u.nlz")
    assert "下划线" in str(caught.value)


def test_pydantic_reserved_field_is_rejected():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: model_dump:str\n"
    with pytest.raises(Exception) as caught:
        parse(text, "r.nlz")
    assert "pydantic" in str(caught.value)


def test_multi_entity_missing_route_points_at_missing_entity_line():
    text = (
        "包 t\n栈 py/fastapi/sqlite\n实体 甲: x:str\n实体 乙: y:str\n路由 甲 = /a\n"
        "测试 甲 GET /a 期望 200\n测试 乙 GET /b 期望 200\n"
    )
    with pytest.raises(Exception) as caught:
        parse(text, "m.nlz")
    assert caught.value.line == 4


def test_slot_name_with_quote_is_rejected():
    text = '包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n槽 "a=b" = 1\n'
    with pytest.raises(Exception) as caught:
        parse(text, "s.nlz")
    assert "槽位名不合法" in str(caught.value)


def test_trailing_slash_route_is_rejected():
    text = "包 t\n栈 py/fastapi/sqlite\n实体 a: x:str\n路由 a = /x/\n测试 GET /x 期望 200\n"
    with pytest.raises(Exception) as caught:
        parse(text, "slash.nlz")
    assert "不以 / 结尾" in str(caught.value)


# --------------------------------------------------------------------------- #
# 展开层：表名冲突 / 输出路径 / 模板不消费的语句
# --------------------------------------------------------------------------- #


def _spec(text):
    return parse(text, "s.nlz")


def test_table_collision_is_rejected(templates_root):
    text = (
        "包 t\n栈 py/fastapi/sqlite\n实体 甲: x:str\n实体 乙: y:str\n"
        "路由 甲 = /a/b\n路由 乙 = /a_b\n测试 甲 GET /a/b 期望 200\n测试 乙 GET /a_b 期望 200\n"
    )
    with pytest.raises(NlzError) as caught:
        expand(_spec(text), templates_root / "py-fastapi")
    assert "同一张表" in str(caught.value)


def test_safe_output_rejects_drive_and_dot(templates_root):
    from nlz.expand import _safe_output

    meta = templates_root / "py-fastapi" / "meta.json"
    for bad in ("C:/x.py", "c:rel.py", ".", "./x.py", "a//b.py"):
        with pytest.raises(NlzError):
            _safe_output(bad, meta)


def test_ts_stack_rejects_entities_it_cannot_render(tmp_path, templates_root):
    from nlz.lock import write_lock

    write_lock(templates_root, tmp_path / "templates.lock")
    text = (
        "包 t\n栈 ts/canvas\n槽 board.w = 10\n槽 board.h = 20\n槽 起始等级 = 1\n"
        "槽 每行得分 = 100\n槽 等级行数 = 10\n槽 起始间隔 = 800\n槽 每级缩短 = 70\n槽 最低间隔 = 120\n"
        "实体 任务: title:str\n"
    )
    with pytest.raises(NlzError) as caught:
        build(_spec(text), "out", tmp_path, templates_root=templates_root)
    assert "不消费" in str(caught.value)


# --------------------------------------------------------------------------- #
# 审计：等行数篡改 / 换行符 / manifest 交叉校验
# --------------------------------------------------------------------------- #


@pytest.fixture()
def built(tmp_path, templates_root, monkeypatch):
    from nlz.lock import write_lock

    write_lock(templates_root, tmp_path / "templates.lock")
    text = (
        "包 todo\n栈 py/fastapi/sqlite\n实体 任务: id:int, title:str\n路由 任务 = /todos\n"
        '规则 任务.title为空 -> 400 "标题不能为空"\n'
        '测试 POST /todos 带 title="" 期望 400\n测试 POST /todos 带 title="a" 期望 201\n'
    )
    return build(_spec(text), "out", tmp_path, templates_root=templates_root)


def test_audit_catches_same_line_count_tamper(built):
    path = built / "src" / "routes.py"
    text = path.read_text(encoding="utf-8")
    tampered = text.replace("400", "422", 1)
    assert tampered != text
    path.write_text(tampered, encoding="utf-8", newline="\n")
    result = audit(built)
    assert not result.ok
    assert any("sha256" in problem for problem in result.problems)


def test_audit_catches_crlf_and_bom(built):
    path = built / "src" / "main.py"
    text = path.read_text(encoding="utf-8")
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert not audit(built).ok

def test_audit_catches_bom(built):
    path = built / "src" / "db.py"
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert not audit(built).ok


def test_audit_handles_non_utf8_cleanly(built):
    path = built / "src" / "__init__.py"
    path.write_bytes("中文".encode("gbk"))
    result = audit(built)
    assert not result.ok
    assert any("UTF-8" in problem for problem in result.problems)


def test_audit_catches_manifest_mismatch(built):
    manifest = built / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["files"] = [name for name in data["files"] if name != "src/db.py"]
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    result = audit(built)
    assert not result.ok
    assert any("manifest.json" in problem for problem in result.problems)


def test_audit_only_ignores_root_map_json(built):
    (built / "src" / "map.json").write_text("{}\n", encoding="utf-8")
    result = audit(built)
    assert not result.ok
    assert any("src/map.json" in problem for problem in result.problems)


# --------------------------------------------------------------------------- #
# 干净失败：不再抛 traceback
# --------------------------------------------------------------------------- #


def test_lock_detects_deleted_template(tmp_path, templates_root):
    from nlz.lock import verify, write_lock

    copy = tmp_path / "tpl"
    shutil.copytree(templates_root, copy)
    extra = copy / "py-fastapi" / "NOTE.md"
    extra.write_text("note\n", encoding="utf-8")
    data = write_lock(copy, tmp_path / "templates.lock")
    extra.unlink()
    with pytest.raises(NlzError) as caught:
        verify(copy / "py-fastapi", copy, data)
    assert "磁盘上没了" in str(caught.value)
