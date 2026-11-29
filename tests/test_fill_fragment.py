"""fill_fragment：用本地假 ollama 验证取材、围栏剥离、引擎校验、只问 fragment 槽。

不依赖网络、不依赖真模型：每个用例在后台线程起一个只实现 /api/chat 的假服务器，
绑定 127.0.0.1:0 拿端口；filler 以子进程跑，断言退出码 / stderr / 写出的 decisions.json。
"""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "fill_fragment.py"

TASKS = {
    "task_type": "nlz.build",
    "package": "demo",
    "stack": "py/fastapi/sqlite",
    "schema": {
        "type": "object",
        "properties": {
            "路由": {"type": "string", "enum": ["/tasks", "/items"]},
            "校验片段": {
                "type": "string",
                "max_lines": 4,
                "allowed": ["payload", "str", "len", "HTTPException"],
                "fallback": "return None",
            },
        },
        "required": ["路由", "校验片段"],
        "additionalProperties": False,
    },
    "evidence": [
        {"line": 2, "text": "包 demo"},
        {"line": 3, "text": "实体 任务: title:str"},
        {"line": 6, "text": "槽 校验片段 = ?"},
    ],
    "questions": {
        "校验片段": "要不要再加一条额外校验？",
        "路由": "接口路由前缀用哪个？",
    },
    "constraints": {
        "fragment_max_lines": {"校验片段": 4},
        "decisions_must_be_strings": True,
    },
    "expected_format": {"kind": "json-object", "encoding": "utf-8"},
}

VALID = 'if payload.get("title") == "":\n    raise HTTPException(400, "标题不能为空")'
MARKDOWN = "```python\n" + VALID + "\n```"
GARBAGE = "我觉得应该检查标题是否为空。"
TOO_LONG = (
    'if payload.get("title") == "":\n'
    '    raise HTTPException(400, "标题不能为空")\n'
    'if payload.get("title") is None:\n'
    '    raise HTTPException(400, "标题不能为空")\n'
    'if payload.get("done") is True:\n'
    '    raise HTTPException(400, "已完成不能为空")'
)
IMPORT = "import os\n" + VALID
BAD_NAME = 'if isinstance(payload.get("title"), str):\n    raise HTTPException(400, "x")'

SPEC = """包 demo
栈 py/fastapi/sqlite
实体 任务: title:str
槽 路由 = /tasks
槽 错误语言 = zh
槽 校验片段 = ?
测试 POST /tasks 带 title="买菜" 期望 201
测试 POST /tasks 带 title="" 期望 400
"""


def run(args, timeout=60, stdin_text=None):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        input=stdin_text,
    )


class FakeOllama:
    """记录收到的请求；按预设回答（或指定状态码）响应 /api/chat。"""

    def __init__(self, replies=(), status=200):
        self.replies = list(replies)
        self.status = status
        self.requests = []
        self.lock = threading.Lock()

    def reply_body(self, payload):
        if self.status != 200:
            return json.dumps({"error": "fake failure"}, ensure_ascii=False).encode("utf-8")
        with self.lock:
            self.requests.append(payload)
            content = self.replies.pop(0) if self.replies else VALID
        return json.dumps(
            {
                "model": payload.get("model"),
                "message": {"role": "assistant", "content": content},
                "done": True,
            },
            ensure_ascii=False,
        ).encode("utf-8")


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8", "replace"))
            except json.JSONDecodeError:
                payload = {"_raw": raw.decode("utf-8", "replace")}
            if self.path != "/api/chat":
                self.send_response(404)
                body = b'{"error":"not found"}'
            else:
                body = state.reply_body(payload)
                self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


@pytest.fixture()
def ollama():
    servers = []

    def start(replies=(), status=200):
        state = FakeOllama(replies=replies, status=status)
        server = QuietServer(("127.0.0.1", 0), make_handler(state))
        server.daemon_threads = True
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        servers.append((server, thread))
        return state, f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture()
def tasks_file(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(TASKS, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_normal_writes_decisions(tasks_file, ollama, tmp_path):
    state, url = ollama(replies=[VALID])
    out = tmp_path / "decisions.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url, "--model", "fake-0.8b"])
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {"校验片段": VALID}
    assert "校验片段 → 2 行 → 校验 ok" in result.stdout
    assert out.read_text(encoding="utf-8").endswith("\n")
    assert len(state.requests) == 1


def test_request_shape_without_system(tasks_file, ollama, tmp_path):
    state, url = ollama(replies=[VALID])
    result = run([str(tasks_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 0, result.stderr
    payload = state.requests[0]
    assert "system" not in payload, "不传 system：Modelfile 的 SYSTEM/few-shot 才不会被覆盖"
    assert [message["role"] for message in payload["messages"]] == ["user"]
    assert all("system" not in message for message in payload["messages"])
    assert payload["think"] is False
    assert payload["stream"] is False
    assert payload["options"]["temperature"] == 0
    assert payload["options"]["num_predict"] == 240
    prompt = payload["messages"][0]["content"]
    assert "要不要再加一条额外校验？" in prompt
    assert "最多 4 个非空行" in prompt
    assert "payload, str, len, HTTPException" in prompt
    assert "只输出函数体的代码行" in prompt


def test_choice_slot_not_asked(tasks_file, ollama, tmp_path):
    state, url = ollama(replies=[VALID])
    result = run([str(tasks_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 0, result.stderr
    assert len(state.requests) == 1
    prompt = state.requests[0]["messages"][0]["content"]
    assert "接口路由前缀用哪个？" not in prompt
    assert "路由" not in prompt


def test_markdown_fence_stripped(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[MARKDOWN])
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {"校验片段": VALID}


def test_spec_behavior_goes_into_prompt(tasks_file, ollama, tmp_path):
    spec = tmp_path / "demo.nlz"
    spec.write_text(SPEC, encoding="utf-8")
    state, url = ollama(replies=[VALID])
    result = run([str(tasks_file), "-o", str(tmp_path / "d.json"), "--spec", str(spec), "--url", url])
    assert result.returncode == 0, result.stderr
    prompt = state.requests[0]["messages"][0]["content"]
    assert "必须拒绝" in prompt
    assert "必须放过" in prompt
    assert "买菜" in prompt
    assert "需求：当" in prompt


def test_garbage_answer_fails_without_file(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[GARBAGE])
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists(), "校验失败不落盘"


def test_too_many_lines_fails_without_file(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[TOO_LONG])
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "超过上限" in result.stderr
    assert not out.exists()


def test_forbidden_import_fails(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[IMPORT])
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "Import" in result.stderr or "不允许" in result.stderr
    assert not out.exists()


def test_disallowed_name_fails(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[BAD_NAME])
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "允许表以外的名字" in result.stderr
    assert not out.exists()


def test_only_choice_required_makes_no_request(ollama, tmp_path):
    tasks = json.loads(json.dumps(TASKS))
    tasks["schema"]["required"] = ["路由"]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")
    state, url = ollama(replies=[VALID])
    out = tmp_path / "d.json"
    result = run([str(path), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    assert state.requests == []
    assert json.loads(out.read_text(encoding="utf-8")) == {}


def test_stdin_input(tasks_file, ollama, tmp_path):
    _, url = ollama(replies=[VALID])
    out = tmp_path / "d.json"
    result = run(
        ["-", "-o", str(out), "--url", url],
        stdin_text=tasks_file.read_text(encoding="utf-8"),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {"校验片段": VALID}


def test_http_error_fails_without_file(tasks_file, ollama, tmp_path):
    _, url = ollama(status=500)
    out = tmp_path / "d.json"
    result = run([str(tasks_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_MODEL" in result.stderr
    assert not out.exists()
