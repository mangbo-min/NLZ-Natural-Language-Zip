"""`nlz gui`：本地网页版工作台（零依赖，只绑 127.0.0.1）。

设计取舍：
- **模板在客户端**：GUI 不打包模板，只用本机 `templates.lock` 校验后的本地模板；
- **不做魔法**：所有按钮背后就是 CLI 的 check / slots / lock / build / audit / explain，
  输出原样回显，失败就是失败；
- **只写工作区**：文件读写与删除都限制在 `--dir` 指定的目录内，服务只监听回环地址。

实现用标准库 `http.server` + 内嵌 HTML（无 CDN、无构建步骤），所以 `pipx install` 之后
直接 `nlz gui` 就能用，不需要 Node/前端工具链。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .errors import NlzError
from .expand import read_meta, resolve
from .parse import parse
from .paths import templates_root
from .slots import requests_for, requests_json

ALLOWED = ("check", "slots", "lock", "build", "audit", "explain")
MAX_BODY = 2 * 1024 * 1024

HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NLZ 工作台</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 Consolas,"Cascadia Mono","Noto Sans Mono",monospace;
     background:#0b1220;color:#d7e3f2;display:grid;grid-template-columns:260px 1fr;height:100vh}
aside{border-right:1px solid #223349;padding:12px;overflow:auto}
main{display:grid;grid-template-rows:auto 1fr auto;min-width:0}
header{padding:10px 12px;border-bottom:1px solid #223349;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
h1{font-size:15px;margin:0 12px 0 0;color:#7ee787;font-weight:600}
button,select,input{background:#0f1a29;color:#d7e3f2;border:1px solid #2a3b52;border-radius:6px;padding:5px 10px;font:inherit;cursor:pointer}
button:hover{border-color:#7ee787}
button.primary{border-color:#7ee787;color:#7ee787}
button.danger{border-color:#f85149;color:#f85149}
input[type=text]{min-width:180px;cursor:text}
#files{list-style:none;margin:0;padding:0}
#files li{padding:5px 6px;border-radius:5px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#files li:hover,#files li.on{background:#13243a}
.editors{display:grid;grid-template-columns:1fr 1fr;gap:0;min-height:0}
.pane{display:flex;flex-direction:column;min-width:0;border-right:1px solid #223349}
.pane:last-child{border-right:0}
.pane h2{font-size:12px;margin:0;padding:6px 10px;color:#8b9db3;border-bottom:1px solid #223349}
textarea{flex:1;resize:none;border:0;outline:0;background:#0a111b;color:#d7e3f2;
         padding:10px;font:13px/1.55 Consolas,"Cascadia Mono",monospace;white-space:pre;overflow:auto}
#out{height:34vh;border-top:1px solid #223349;background:#070d16;padding:8px 12px;overflow:auto;
     white-space:pre-wrap;font-size:12.5px}
.ok{color:#7ee787}.err{color:#f85149}.dim{color:#8b9db3}
#status{margin-left:auto;color:#8b9db3}
#slots-panel{position:fixed;inset:8vh 12vw;background:#0d1726;border:1px solid #2a3b52;border-radius:10px;
  display:none;flex-direction:column;box-shadow:0 30px 80px rgba(0,0,0,.5);z-index:9}
#slots-panel.on{display:flex}
#slots-panel h2{margin:0;padding:10px 14px;border-bottom:1px solid #223349;font-size:13px;color:#7ee787}
#slots-body{padding:12px 14px;overflow:auto;flex:1}
.slot{border:1px solid #223349;border-radius:8px;padding:10px;margin-bottom:10px}
.slot .q{color:#cfe3f7;margin-bottom:6px}
.slot label{display:block;padding:3px 0;cursor:pointer;color:#b8c7d9}
.slot textarea{width:100%;height:90px;resize:vertical;background:#0a111b;color:#d7e3f2;border:1px solid #2a3b52;
  border-radius:6px;padding:6px;font:13px Consolas,monospace}
#slots-actions{padding:10px 14px;border-top:1px solid #223349;display:flex;gap:8px;justify-content:flex-end}
</style></head><body>
<aside>
  <h1>NLZ 工作台</h1>
  <div class="dim" id="ws"></div>
  <hr style="border-color:#223349">
  <div class="dim">工作区文件</div>
  <ul id="files"></ul>
  <hr style="border-color:#223349">
  <button onclick="newSpec()">＋ 新说明书</button>
</aside>
<main>
  <header>
    <button class="primary" onclick="run('check')">check</button>
    <button onclick="openSlots()">槽位面板</button>
    <button onclick="run('lock')">lock</button>
    <input type="text" id="outdir" value="out" title="build 输出目录（必须不存在）">
    <button class="primary" onclick="run('build')">build</button>
    <button onclick="run('audit')">audit</button>
    <input type="text" id="explain" placeholder="src/routes.py:19" value="src/routes.py:1">
    <button onclick="run('explain')">explain</button>
    <button class="danger" onclick="cleanOut()">删除输出目录</button>
    <span id="status"></span>
  </header>
  <div class="editors">
    <section class="pane"><h2>说明书 <span id="spec-name" class="dim"></span></h2>
      <textarea id="spec" spellcheck="false"></textarea></section>
    <section class="pane"><h2>决策 decisions.json <span id="dec-name" class="dim"></span></h2>
      <textarea id="decisions" spellcheck="false"></textarea></section>
  </div>
  <div id="out">就绪。选一个说明书，或点「＋ 新说明书」。</div>
</main>
<div id="slots-panel" role="dialog" aria-label="槽位面板">
  <h2>槽位面板 <span class="dim" id="slots-name"></span></h2>
  <div id="slots-body"></div>
  <div id="slots-actions">
    <button onclick="closeSlots()">取消</button>
    <button class="primary" onclick="writeDecisions()">写入决策文件</button>
  </div>
</div>
<script>
const $ = (id) => document.getElementById(id);
let current = null; // {spec: path, decisions: path|null}
let workspace = "";

function setStatus(text, cls) {
  const el = $("status");
  el.textContent = text || "";
  el.className = cls || "dim";
}
function log(text, cls) {
  const el = $("out");
  const line = document.createElement("div");
  if (cls) line.className = cls;
  line.textContent = text;
  el.appendChild(line);
  el.scrollTop = el.scrollHeight;
}
function clearLog() { $("out").textContent = ""; }

async function api(path, options) {
  const res = await fetch(path, options);
  const text = await res.text();
  let data; try { data = JSON.parse(text); } catch { data = {error: text}; }
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function refresh() {
  const data = await api("/api/files");
  workspace = data.workspace;
  $("ws").textContent = workspace;
  const list = $("files"); list.textContent = "";
  for (const item of data.files) {
    const li = document.createElement("li");
    li.textContent = item;
    li.title = item;
    if (current && current.spec === item) li.className = "on";
    li.onclick = () => openSpec(item);
    list.appendChild(li);
  }
  if (!current && data.files.length) openSpec(data.files[0]).catch(() => {});
}

async function openSpec(path) {
  const data = await api("/api/file?path=" + encodeURIComponent(path));
  current = {spec: path, decisions: data.decisions || null};
  $("spec").value = data.text;
  $("decisions").value = data.decisions_text || "";
  $("spec-name").textContent = path;
  $("dec-name").textContent = data.decisions || "";
  clearLog();
  log("打开 " + path, "dim");
}

async function saveFile(path, text) {
  if (!path) throw new Error("没有文件名");
  await api("/api/file", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({path, text})});
}

async function save() {
  if (!current) throw new Error("先选一个说明书");
  await saveFile(current.spec, $("spec").value);
  const dec = $("decisions").value;
  if (dec.trim()) {
    const decPath = current.decisions || (current.spec.replace(/\\.nlz$/, "") + ".decisions.json");
    await saveFile(decPath, dec);
    current.decisions = decPath;
    $("dec-name").textContent = decPath;
  }
  log("已保存 " + current.spec, "ok");
}

async function run(command) {
  if (!current && command !== "lock") { log("先选一个说明书", "err"); return; }
  try {
    setStatus("运行中…", "dim");
    if (command !== "explain") await save();
    const payload = {command};
    if (current) { payload.spec = current.spec; payload.decisions = current.decisions; }
    if (command === "build") payload.out = $("outdir").value.trim() || "out";
    if (command === "explain") {
      payload.target = $("explain").value.trim();
      payload.out = $("outdir").value.trim() || "out";
    }
    clearLog();
    log("$ " + command, "dim");
    const data = await api("/api/run", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)});
    if (data.stdout) log(data.stdout.replace(/\\n$/, ""));
    if (data.stderr) log(data.stderr, "err");
    setStatus(data.code === 0 ? "ok" : "退出码 " + data.code, data.code === 0 ? "ok" : "err");
    if (data.code === 0) log("[exit 0]", "ok");
  } catch (error) {
    setStatus("失败", "err");
    log(String(error.message || error), "err");
  }
}

async function cleanOut() {
  const out = $("outdir").value.trim() || "out";
  if (!confirm("删除工作区内的 " + out + " ？")) return;
  try {
    await api("/api/rm", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({path: out})});
    log("已删除 " + out, "ok");
  } catch (error) { log(String(error.message || error), "err"); }
}

function newSpec() {
  const name = prompt("说明书文件名（例如 demo.nlz）", "demo.nlz");
  if (!name) return;
  saveFile(name, "# 新建说明书\\n包 demo\\n栈 py/fastapi/sqlite\\n实体 任务: id:int, title:str\\n路由 任务 = /tasks\\n测试 POST /tasks 带 title=\\"a\\" 期望 201\\n测试 GET /tasks 期望 200\\n")
    .then(() => refresh()).then(() => openSpec(name))
    .catch((error) => log(String(error.message || error), "err"));
}

let slotsData = null;

async function openSlots() {
  if (!current) { log("先选一个说明书", "err"); return; }
  try {
    const data = await api("/api/slots?spec=" + encodeURIComponent(current.spec));
    slotsData = data.requests || [];
    const body = $("slots-body"); body.textContent = "";
    $("slots-name").textContent = current.spec;
    if (!slotsData.length) { body.textContent = "这份说明书没有声明槽位。"; }
    for (const request of slotsData) {
      const box = document.createElement("div"); box.className = "slot";
      const q = document.createElement("div"); q.className = "q";
      q.textContent = request.slot + "：" + (request.question || "");
      box.appendChild(q);
      if (request.type === "fragment") {
        const area = document.createElement("textarea");
        area.dataset.slot = request.slot; area.dataset.kind = "fragment";
        area.placeholder = "函数体，最多 " + (request.max_lines || 4) + " 行";
        area.value = request.fallback || "";
        box.appendChild(area);
      } else {
        for (const option of request.options || []) {
          const label = document.createElement("label");
          const radio = document.createElement("input");
          radio.type = "radio"; radio.name = "slot-" + request.slot; radio.value = option.value;
          radio.dataset.slot = request.slot; radio.dataset.kind = "choice";
          if (option.value === request.default) radio.checked = true;
          label.appendChild(radio);
          label.appendChild(document.createTextNode(" " + option.letter + "  " + (option.label || option.value) + "  " + option.value));
          box.appendChild(label);
        }
      }
      body.appendChild(box);
    }
    $("slots-panel").classList.add("on");
  } catch (error) { log(String(error.message || error), "err"); }
}

function closeSlots() { $("slots-panel").classList.remove("on"); }

async function writeDecisions() {
  if (!current) return;
  const decisions = {};
  for (const input of document.querySelectorAll("#slots-body [data-slot]")) {
    if (input.dataset.kind === "choice" && input.checked) decisions[input.dataset.slot] = input.value;
    if (input.dataset.kind === "fragment" && input.value.trim()) decisions[input.dataset.slot] = input.value;
  }
  const path = current.decisions || current.spec.replace(/\\.nlz$/, ".decisions.json");
  try {
    await saveFile(path, JSON.stringify(decisions, null, 2));
    current.decisions = path;
    $("dec-name").textContent = path;
    $("decisions").value = JSON.stringify(decisions, null, 2);
    closeSlots();
    log("已写入决策 " + path, "ok");
  } catch (error) { log(String(error.message || error), "err"); }
}

refresh().catch((error) => log(String(error.message || error), "err"));
</script></body></html>
"""


def _workspace_root(path: str) -> Path:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"工作区不存在：{root}")
    return root


def _safe_path(root: Path, relative: str) -> Path:
    if not relative or relative.startswith("/") or "\\" in relative or ".." in Path(relative).parts:
        raise ValueError(f"路径不合法：{relative!r}")
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"路径不在工作区内：{relative!r}")
    return target


def _package_parent() -> str:
    # 源码运行时让子进程能 import 仓库里的 nlz（安装态则指向 site-packages）
    return str(Path(__file__).resolve().parents[1])


def _run_nlz(root: Path, command: str, spec: str | None, decisions: str | None, out: str | None, target: str | None) -> dict:
    if command not in ALLOWED:
        raise ValueError(f"命令不允许：{command}")
    args = [sys.executable, "-m", "nlz", command]
    if command in ("check", "slots", "build"):
        if not spec:
            raise ValueError("缺少说明书")
        args.append(spec)
        if command == "build":
            args += ["-o", out or "out"]
        if decisions and command == "build":
            args += ["--decisions", decisions]
    elif command == "audit":
        args += ["--out", out or "out"]
    elif command == "explain":
        if not target or ":" not in target:
            raise ValueError("explain 需要 <文件>:<行>")
        args.append(target)
        args += ["--out", out or "out"]
    env = dict(os.environ)
    base = env.get("PYTHONPATH")
    env["PYTHONPATH"] = _package_parent() + (os.pathsep + base if base else "")
    try:
        done = subprocess.run(
            args, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=env
        )
    except subprocess.TimeoutExpired:
        return {"code": 1, "stdout": "", "stderr": f"{command} 超时（300s）"}
    return {"code": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


class Handler(BaseHTTPRequestHandler):
    workspace: Path

    def log_message(self, *_args) -> None:  # 安静
        pass

    def _send(self, status: int, body: bytes, ctype: str = "text/plain; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("请求体太大")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/files":
            files = []
            for path in sorted(self.workspace.rglob("*.nlz")):
                rel = path.relative_to(self.workspace)
                if any(part in (".tmp", "out", "__pycache__") for part in rel.parts):
                    continue
                files.append(rel.as_posix())
            self._json(200, {"workspace": str(self.workspace), "files": files[:200]})
            return
        if parsed.path == "/api/slots":
            rel = (parse_qs(parsed.query).get("spec") or [""])[0]
            try:
                path = _safe_path(self.workspace, rel)
                spec = parse(path.read_text(encoding="utf-8-sig"), rel)
                meta = read_meta(resolve(spec.stack, templates_root()))
                delegated = {name for name, value in spec.slots.items() if value is None}
                payload = {"requests": requests_json(requests_for(meta), delegated)}
            except (ValueError, OSError, NlzError) as error:
                self._json(400, {"error": str(error)})
                return
            self._json(200, payload)
            return
        if parsed.path == "/api/file":
            rel = (parse_qs(parsed.query).get("path") or [""])[0]
            try:
                path = _safe_path(self.workspace, rel)
            except ValueError as error:
                self._json(400, {"error": str(error)})
                return
            if not path.is_file():
                self._json(404, {"error": f"没有这个文件：{rel}"})
                return
            decisions = rel[: -len(".nlz")] + ".decisions.json"
            decisions_path = _safe_path(self.workspace, decisions)
            payload = {"text": path.read_text(encoding="utf-8", errors="replace")}
            if decisions_path.is_file():
                payload["decisions"] = decisions
                payload["decisions_text"] = decisions_path.read_text(encoding="utf-8", errors="replace")
            self._json(200, payload)
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            payload = self._body()
        except (ValueError, json.JSONDecodeError) as error:
            self._json(400, {"error": f"请求体不合法：{error}"})
            return
        if parsed.path == "/api/slots":
            rel = (parse_qs(parsed.query).get("spec") or [""])[0]
            try:
                path = _safe_path(self.workspace, rel)
                spec = parse(path.read_text(encoding="utf-8-sig"), rel)
                meta = read_meta(resolve(spec.stack, templates_root()))
                delegated = {name for name, value in spec.slots.items() if value is None}
                payload = {"requests": requests_json(requests_for(meta), delegated)}
            except (ValueError, OSError, NlzError) as error:
                self._json(400, {"error": str(error)})
                return
            self._json(200, payload)
            return
        if parsed.path == "/api/file":
            try:
                path = _safe_path(self.workspace, payload.get("path", ""))
            except ValueError as error:
                self._json(400, {"error": str(error)})
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(payload.get("text", ""), encoding="utf-8", newline="\n")
            self._json(200, {"ok": True, "path": str(path.relative_to(self.workspace))})
            return
        if parsed.path == "/api/rm":
            try:
                path = _safe_path(self.workspace, payload.get("path", ""))
            except ValueError as error:
                self._json(400, {"error": str(error)})
                return
            if path == self.workspace:
                self._json(400, {"error": "不能删工作区本身"})
                return
            if path.is_dir():
                shutil.rmtree(path)
            elif path.is_file():
                path.unlink()
            self._json(200, {"ok": True})
            return
        if parsed.path == "/api/run":
            try:
                result = _run_nlz(
                    self.workspace,
                    payload.get("command", ""),
                    payload.get("spec"),
                    payload.get("decisions"),
                    payload.get("out"),
                    payload.get("target"),
                )
            except ValueError as error:
                self._json(400, {"error": str(error)})
                return
            self._json(200, result)
            return
        self._json(404, {"error": "not found"})


def create_server(workspace: Path, port: int = 0) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"workspace": workspace})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    return server


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="nlz gui", description="本地网页工作台（只监听 127.0.0.1）")
    parser.add_argument("--dir", default=".", help="工作区目录（默认当前目录）")
    parser.add_argument("--port", type=int, default=0, help="端口（0 = 随机空闲端口）")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)

    workspace = _workspace_root(args.dir)
    server = create_server(workspace, args.port)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"NLZ 工作台：{url}")
    print(f"工作区：{workspace}")
    print("只监听 127.0.0.1；Ctrl-C 退出。")
    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
