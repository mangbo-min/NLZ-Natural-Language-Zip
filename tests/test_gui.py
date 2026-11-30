"""nlz gui：本地工作台的 HTTP 接口（文件读写、check/build/audit/explain、路径边界）。"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from nlz.gui import create_server
from nlz.lock import write_lock

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"

SPEC = """包 demo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str
路由 任务 = /tasks
规则 任务.title为空 -> 400 "标题不能为空"
测试 POST /tasks 带 title="" 期望 400
测试 POST /tasks 带 title="a" 期望 201
测试 GET /tasks 期望 200
"""


@pytest.fixture()
def gui(tmp_path, templates_root):
    write_lock(templates_root, tmp_path / "templates.lock")
    (tmp_path / "todo.nlz").write_text(SPEC, encoding="utf-8")
    (tmp_path / "todo.decisions.json").write_text("{}", encoding="utf-8")
    server = create_server(tmp_path, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"http://{host}:{port}", tmp_path
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _get(base: str, path: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(base + path, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _post(base: str, path: str, payload: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def test_index_and_files(gui):
    base, _ = gui
    status, body = _get(base, "/")
    assert status == 200 and "NLZ 工作台" in body.decode("utf-8")
    status, body = _get(base, "/api/files")
    data = json.loads(body.decode("utf-8"))
    assert status == 200
    assert "todo.nlz" in data["files"]


def test_read_and_write_file(gui):
    base, workdir = gui
    status, body = _get(base, "/api/file?path=todo.nlz")
    assert status == 200
    assert "任务" in json.loads(body.decode("utf-8"))["text"]

    status, payload = _post(base, "/api/file", {"path": "new.nlz", "text": SPEC})
    assert status == 200
    assert (workdir / "new.nlz").read_text(encoding="utf-8") == SPEC

    status, payload = _post(base, "/api/file", {"path": "../escape.nlz", "text": "x"})
    assert status == 400


def test_run_check_build_audit_explain(gui):
    base, workdir = gui
    status, data = _post(base, "/api/run", {"command": "check", "spec": "todo.nlz"})
    assert status == 200 and data["code"] == 0
    assert "实体=1" in data["stdout"]

    status, data = _post(
        base,
        "/api/run",
        {"command": "build", "spec": "todo.nlz", "decisions": "todo.decisions.json", "out": "out"},
    )
    assert data["code"] == 0, data
    assert (workdir / "out" / "src" / "routes.py").is_file()

    status, data = _post(base, "/api/run", {"command": "audit", "out": "out"})
    assert data["code"] == 0
    assert "100.0%" in data["stdout"]

    status, data = _post(base, "/api/run", {"command": "explain", "target": "src/routes.py:1", "out": "out"})
    assert data["code"] == 0
    assert "包 demo" in data["stdout"] or "包" in data["stdout"]

    status, data = _post(base, "/api/run", {"command": "rm -rf", "spec": "todo.nlz"})
    assert status == 400


def test_slots_endpoint(gui):
    base, _ = gui
    status, body = _get(base, "/api/slots?spec=todo.nlz")
    assert status == 200
    data = json.loads(body.decode("utf-8"))
    slots = {item["slot"]: item for item in data["requests"]}
    assert "路由" in slots
    assert slots["路由"]["type"] == "choice"
    assert slots["路由"]["options"]


def test_rm_output_directory(gui):
    base, workdir = gui
    (workdir / "junk").mkdir()
    (workdir / "junk" / "x.txt").write_text("x", encoding="utf-8")
    status, _ = _post(base, "/api/rm", {"path": "junk"})
    assert status == 200
    assert not (workdir / "junk").exists()
    status, _ = _post(base, "/api/rm", {"path": "../.."})
    assert status == 400
