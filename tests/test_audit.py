"""audit：事实校验 —— map.json 和磁盘上的产物对不对得上。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nlz.audit import audit
from nlz.errors import NlzError
from nlz.lock import write_lock
from nlz.parse import parse
from nlz.write import build

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}


@pytest.fixture()
def built(todo_spec, templates_root, tmp_path):
    write_lock(templates_root, tmp_path / "templates.lock")
    return build(
        todo_spec, "out", tmp_path, templates_root=templates_root, decisions={"路由": "/todos"}
    )


def test_clean_product_passes_and_is_fully_traced(built):
    result = audit(built)
    assert result.ok
    assert result.files >= 6
    assert result.lines > 200
    assert result.mapped == result.lines
    assert result.coverage == 1.0
    assert result.fixed == 0


def test_edited_product_is_caught(built):
    path = built / "src" / "main.py"
    path.write_text(path.read_text(encoding="utf-8") + "# 手改\n", encoding="utf-8", newline="\n")
    result = audit(built)
    assert not result.ok
    assert any("实际" in problem and "行" in problem for problem in result.problems)


def test_missing_spec_line_is_caught(built):
    path = built / "map.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    victim = next(iter(data["nlz_lines"]))
    del data["nlz_lines"][victim]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    result = audit(built)
    assert not result.ok
    assert any("没有这行原文" in problem for problem in result.problems)


def test_extra_file_in_product_is_caught(built):
    (built / "src" / "extra.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    result = audit(built)
    assert not result.ok
    assert any("来源不明" in problem for problem in result.problems)


def test_missing_map_is_error(tmp_path):
    with pytest.raises(NlzError) as caught:
        audit(tmp_path)
    assert caught.value.code == "E_MAP"


def test_sample_spot_check_does_not_trip_on_clean(built):
    result = audit(built, sample=20)
    assert result.ok


def test_cli_audit_ok(built, tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "nlz", "audit", "--out", str(built), "--json"],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["coverage"] == 1.0


def test_cli_audit_fails_on_tamper(built):
    path = built / "src" / "main.py"
    path.write_text(path.read_text(encoding="utf-8") + "x = 1\n", encoding="utf-8", newline="\n")
    result = subprocess.run(
        [sys.executable, "-m", "nlz", "audit", "--out", str(built)],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "FAIL" in result.stdout
