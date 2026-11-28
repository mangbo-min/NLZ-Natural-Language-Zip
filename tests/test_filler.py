"""filler：用本地假 ollama（http.server）验证取字母、报错、只问委托槽位。

不依赖网络、不依赖真模型：每个用例在后台线程起一个只实现 /api/chat 的假服务器，
绑定 127.0.0.1:0 拿端口；filler 以子进程跑，断言退出码 / stderr / 写出的 decisions.json。
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "fill_with_model.py"
SLOTS = {
    "package": "todo",
    "stack": "py/fastapi/sqlite",
    "source": "examples/todo.nlz",
    "requests": [
        {
            "slot": "路由",
            "question": "接口路由前缀用哪个？",
            "delegated": True,
            "default": "/tasks",
            "options": [
                {
                    "letter": "A",
                    "value": "/tasks",
                    "label": "任务（/tasks）",
                    "when": "实体是任务/待办",
                },
                {
                    "letter": "B",
                    "value": "/todos",
                    "label": "待办（/todos）",
                    "when": "偏口语的待办清单",
                },
            ],
        },
        {
            "slot": "错误语言",
            "question": "错误消息用哪种语言？",
            "delegated": False,
            "default": "zh",
            "options": [
                {"letter": "A", "value": "zh", "label": "中文", "when": ""},
                {"letter": "B", "value": "en", "label": "英文", "when": ""},
            ],
        },
    ],
}


def run(args, timeout=60):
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
    )


class FakeOllama:
    """记录收到的请求；按预设回答（或指定状态码/延迟）响应 /api/chat。"""

    def __init__(self, replies=(), status=200, delay=0.0):
        self.replies = list(replies)
        self.status = status
        self.delay = delay
        self.requests = []
        self.lock = threading.Lock()

    def take_request(self, payload):
        with self.lock:
            self.requests.append(payload)
            return self.replies.pop(0) if self.replies else "A"

    def reply_body(self, payload):
        if self.status != 200:
            return json.dumps(
                {"error": f"model {payload.get('model')!r} not found"}, ensure_ascii=False
            ).encode("utf-8")
        return json.dumps(
            {
                "model": payload.get("model"),
                "message": {"role": "assistant", "content": self.take_request(payload)},
                "done": True,
            },
            ensure_ascii=False,
        ).encode("utf-8")


class QuietServer(ThreadingHTTPServer):
    """超时用例里客户端先断，处理线程会撞 BrokenPipe；静音，别让 traceback 混进测试输出。"""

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
                if state.delay:
                    time.sleep(state.delay)
                body = state.reply_body(payload)
                self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # 静音，测试输出干净
            pass

    return Handler


@pytest.fixture()
def ollama():
    servers = []

    def start(replies=(), status=200, delay=0.0):
        state = FakeOllama(replies=replies, status=status, delay=delay)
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
def slots_file(tmp_path):
    path = tmp_path / "slots.json"
    path.write_text(json.dumps(SLOTS, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_single_letter_maps_to_value(slots_file, ollama, tmp_path):
    state, url = ollama(replies=["B"])
    out = tmp_path / "decisions.json"
    result = run([str(slots_file), "-o", str(out), "--url", url, "--model", "fake-0.8b"])
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {"路由": "/todos"}
    assert "路由 → B → /todos" in result.stdout
    # delegated=false 的「错误语言」不提问、不写决策
    assert len(state.requests) == 1
    assert "错误语言" not in out.read_text(encoding="utf-8")


def test_think_false_and_prompt_shape(slots_file, ollama, tmp_path):
    state, url = ollama(replies=["A"])
    result = run([str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 0, result.stderr
    assert len(state.requests) == 1
    payload = state.requests[0]
    assert payload["stream"] is False
    assert payload["think"] is False, "think=false 必须显式传，否则 thinking 模型 content 为空"
    assert payload["options"]["temperature"] == 0
    assert [message["role"] for message in payload["messages"]] == ["user"], "不传 system"
    prompt = payload["messages"][0]["content"]
    assert "接口路由前缀用哪个？" in prompt
    assert "A. 值=/tasks" in prompt and "B. 值=/todos" in prompt
    assert "说明=待办（/todos）" in prompt
    assert "适用=偏口语的待办清单" in prompt
    assert "只回一个字母" in prompt
    assert "错误语言" not in prompt


def test_stdout_summary_and_file_shape(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["B"])
    out = tmp_path / "decisions.json"
    result = run([str(slots_file), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    text = out.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert text == '{\n  "路由": "/todos"\n}\n'
    assert "ok: 已写入" in result.stdout


def test_chinese_value_written_without_ascii_escape(tmp_path, ollama):
    payload = {
        "package": "demo",
        "stack": "py/fastapi/sqlite",
        "source": "demo.nlz",
        "requests": [
            {
                "slot": "语言",
                "question": "用哪种语言？",
                "delegated": True,
                "default": None,
                "options": [
                    {"letter": "A", "value": "中文", "label": "中文", "when": ""},
                    {"letter": "B", "value": "英文", "label": "英文", "when": ""},
                ],
            }
        ],
    }
    slots = tmp_path / "slots.json"
    slots.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    _, url = ollama(replies=["A"])
    out = tmp_path / "decisions.json"
    result = run([str(slots), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    assert out.read_text(encoding="utf-8") == '{\n  "语言": "中文"\n}\n'


def test_out_of_range_letter_fails(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["Z"])
    out = tmp_path / "decisions.json"
    result = run([str(slots_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "Z" in result.stderr and "可选字母" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists(), "失败不落盘"


def test_garbage_answer_fails(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["我觉得选 B 吧"])
    out = tmp_path / "decisions.json"
    result = run([str(slots_file), "-o", str(out), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "我觉得选 B 吧" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists()


def test_lowercase_answer_fails(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["b"])
    result = run([str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr


def test_empty_answer_fails_with_think_hint(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["   "])
    result = run([str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 1
    assert "E_SLOT" in result.stderr
    assert "think=false" in result.stderr


def test_http_error_reported(slots_file, ollama, tmp_path):
    _, url = ollama(replies=[], status=500)
    result = run([str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 1
    assert "E_MODEL" in result.stderr
    assert "HTTP 500" in result.stderr
    assert "Traceback" not in result.stderr


def test_unreachable_url_fails_readably(slots_file, tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    result = run([str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url])
    assert result.returncode == 1
    assert "E_MODEL" in result.stderr
    assert "连不上 ollama" in result.stderr and url in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "d.json").exists()


def test_timeout_reported(slots_file, ollama, tmp_path):
    _, url = ollama(replies=["A"], delay=3.0)
    result = run(
        [str(slots_file), "-o", str(tmp_path / "d.json"), "--url", url, "--timeout", "0.5"]
    )
    assert result.returncode == 1
    assert "E_MODEL" in result.stderr
    assert "超时" in result.stderr
    assert "Traceback" not in result.stderr


def test_no_delegated_slots_makes_no_request(tmp_path, ollama):
    payload = {
        "package": "todo",
        "stack": "py/fastapi/sqlite",
        "source": "examples/todo.nlz",
        "requests": [SLOTS["requests"][1]],
    }
    slots = tmp_path / "slots.json"
    slots.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    state, url = ollama(replies=["A"])
    out = tmp_path / "decisions.json"
    result = run([str(slots), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    assert state.requests == []
    assert out.read_text(encoding="utf-8") == "{}\n"


def test_real_slots_json_from_cli(ollama, tmp_path):
    """契约测试：直接吃 `python -m nlz slots examples/todo.nlz` 的真实产物。"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT / "src")}
    produced = subprocess.run(
        [sys.executable, "-m", "nlz", "slots", str(ROOT / "examples" / "todo.nlz")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert produced.returncode == 0, produced.stderr
    assert json.loads(produced.stdout)["package"] == "todo"
    slots = tmp_path / "slots.json"
    slots.write_text(produced.stdout, encoding="utf-8")
    state, url = ollama(replies=["B"])
    out = tmp_path / "decisions.json"
    result = run([str(slots), "-o", str(out), "--url", url])
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == {"路由": "/todos"}
    assert len(state.requests) == 1  # 只有「路由」被委托
