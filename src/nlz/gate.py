"""门禁：模板声明的命令逐条跑，第一条失败即停。

原则：门禁失败不落盘（write 负责删临时目录）；lint 只查会不会错，不查风格。
Windows 坑：meta.json 里写 "python" 时替换成当前解释器；"pytest" 换成 python -m pytest。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_GATES = (
    {"name": "compile", "command": ["python", "-m", "compileall", "-q", "."]},
)


@dataclass(frozen=True)
class GateResult:
    ok: bool
    layer: str
    summary: str
    detail: str = ""

    def text(self) -> str:
        if self.ok:
            return f"[{self.layer}] {self.summary}"
        return f"[{self.layer}] {self.summary}\n{self.detail}".rstrip()


def _materialize(command: list[str]) -> list[str]:
    argv = list(command)
    if not argv:
        raise ValueError("门禁命令为空")
    first = argv[0]
    if first in ("python", "python3"):
        argv[0] = sys.executable
    elif first == "pytest":
        argv = [sys.executable, "-m", "pytest"] + argv[1:]
    elif os.name == "nt":
        # npm 全局工具在 Windows 只有 .cmd 垫片；CreateProcess 不认 PATHEXT，
        # 直接传 "tsc" 会 WinError 2。这里解析成真实路径，模板就能一直写 "tsc"。
        resolved = shutil.which(first)
        if resolved is None:
            for suffix in (".cmd", ".bat"):
                resolved = shutil.which(first + suffix)
                if resolved:
                    break
        if resolved:
            argv[0] = resolved
    return argv


def _tail(text: str, limit: int = 40) -> str:
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip()]
    return "\n".join(lines[-limit:])


def gate(directory: Path, gates=None, timeout: int = 300) -> GateResult:
    """在 directory 里按顺序跑每条门禁命令；全部返回 0 才算通过。"""
    directory = Path(directory)
    # None = 模板没声明门禁 → 用默认 compileall；显式 [] = 零门禁（模板自己的选择）。
    specs = list(DEFAULT_GATES) if gates is None else list(gates)
    env = dict(os.environ)
    base = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(directory) + (os.pathsep + base if base else "")
    env["PYTHONDONTWRITEBYTECODE"] = env.get("PYTHONDONTWRITEBYTECODE", "")
    for spec in specs:
        name = str(spec.get("name") or "gate")
        command = spec.get("command")
        if not isinstance(command, list) or not command:
            return GateResult(False, name, f"{name} 层的 command 必须是非空数组", "")
        argv = _materialize([str(part) for part in command])
        try:
            completed = subprocess.run(
                argv,
                cwd=directory,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
            )
        except FileNotFoundError:
            return GateResult(False, name, f"{name} 层没跑起来：找不到命令 {argv[0]}", "")
        except OSError as error:
            return GateResult(False, name, f"{name} 层没跑起来：{error}", "")
        except subprocess.TimeoutExpired:
            return GateResult(False, name, f"{name} 层超时（{timeout}s）", "")
        if completed.returncode != 0:
            output = (completed.stdout or "") + (completed.stderr or "")
            return GateResult(
                False,
                name,
                f"{name} 层没通过（退出码 {completed.returncode}）",
                _tail(output),
            )
    return GateResult(True, "all", f"{len(specs)} 层门禁全部通过", "")
