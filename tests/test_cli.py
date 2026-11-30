"""CLI：退出码、输出形态、错误走 stderr。"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
ENV = {
    **os.environ,
    "PYTHONPATH": str(ROOT / "src"),
    "PYTHONIOENCODING": "utf-8",
}


def run(args, cwd):
    return subprocess.run(
        [sys.executable, "-m", "nlz", *args],
        cwd=cwd,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_check_ok():
    result = run(["check", str(EXAMPLES / "todo.nlz")], ROOT)
    assert result.returncode == 0
    assert "ok:" in result.stdout
    assert "测试=6" in result.stdout


def test_check_bad_file_reports_line(tmp_path):
    bad = tmp_path / "bad.nlz"
    bad.write_text("包 t\n接口 x\n", encoding="utf-8")
    result = run(["check", str(bad)], ROOT)
    assert result.returncode == 1
    assert "unknown_stmt" not in result.stdout
    assert "未知语句" in result.stderr


def test_slots_prints_delegated_requests():
    result = run(["slots", str(EXAMPLES / "todo.nlz")], ROOT)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["package"] == "todo"
    assert payload["requests"][0]["delegated"] is True


def test_build_then_explain(tmp_path):
    assert run(["lock"], tmp_path).returncode == 0
    (tmp_path / "decisions.json").write_text(json.dumps({"路由": "/todos"}), encoding="utf-8")
    build = run(
        ["build", str(EXAMPLES / "todo.nlz"), "-o", "out", "--decisions", "decisions.json"],
        tmp_path,
    )
    assert build.returncode == 0, build.stderr
    explain = run(["explain", "src/main.py:1", "--out", "out"], tmp_path)
    assert explain.returncode == 0, explain.stderr
    assert "说明书第 2 行" in explain.stdout
    assert "包 todo" in explain.stdout


def test_explain_without_map_fails(tmp_path):
    result = run(["explain", "x.py:1", "--out", "."], tmp_path)
    assert result.returncode == 1
    assert "E_MAP" in result.stderr


def test_build_without_lock_fails(tmp_path):
    result = run(["build", str(EXAMPLES / "todo.nlz"), "-o", "out"], tmp_path)
    assert result.returncode == 1
    assert "E_LOCK" in result.stderr


def test_build_outside_cwd_refused(tmp_path):
    assert run(["lock"], tmp_path).returncode == 0
    (tmp_path / "decisions.json").write_text(json.dumps({"路由": "/todos"}), encoding="utf-8")
    result = run(
        ["build", str(EXAMPLES / "todo.nlz"), "-o", "../escape", "--decisions", "decisions.json"],
        tmp_path,
    )
    assert result.returncode == 1
    assert "E_WRITE" in result.stderr


def test_version_flag(tmp_path):
    result = run(["--version"], tmp_path)
    assert result.returncode == 0
    assert "nlz" in result.stdout and result.stdout.strip().split()[-1][0].isdigit()
