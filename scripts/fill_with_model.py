#!/usr/bin/env python3
"""小模型 filler：让模型在题面里只回一个选项字母，再翻成值写进 decisions.json。

管线里的位置：

    说明书 --(python -m nlz slots)--> slots.json --(本脚本 + ollama)--> decisions.json --(nlz build)--> 产物

模型的全部工作就是「读题面、回一个大写字母」。它不写代码、不写 JSON、不猜默认值：
回答不规范（空、小写、越界、夹带解释）一律按 E_SLOT 报错退出，绝不替它选一个。

只处理 delegated=true 的槽位；delegated=false 的槽位（说明书里钉死、或模板有默认值）
既不提问也不写进 decisions —— 那部分不该由模型经手。

用法：
    python scripts/fill_with_model.py slots.json -o decisions.json \
        [--url http://127.0.0.1:11434] [--model qwen3.5-wsp:0.8b] [--timeout 30]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3.5-wsp:0.8b"
DEFAULT_TIMEOUT = 30.0
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
CLIP = 300


class FillerError(Exception):
    """带机器可读 code 的错误：E_INPUT（输入文件）/ E_SLOT（回答）/ E_MODEL（ollama）/ E_WRITE（写盘）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


def _clip(text: str, limit: int = CLIP) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def load_slots(path: str | Path) -> dict:
    """读 `nlz slots` 的产物，只做形状校验。"""
    source = Path(path)
    try:
        raw = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FillerError("E_INPUT", f"读不到 slots 文件：{source}") from None
    except OSError as error:
        raise FillerError("E_INPUT", f"读不了 slots 文件：{source}（{error}）") from None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise FillerError("E_INPUT", f"slots 文件不是合法 JSON：{source}（{error}）") from None
    if not isinstance(payload, dict):
        raise FillerError("E_INPUT", f"slots 文件顶层必须是对象：{source}")
    if not isinstance(payload.get("requests"), list):
        raise FillerError("E_INPUT", f"slots 文件缺少 requests 数组：{source}")
    return payload


def normalized_requests(payload: dict) -> list[dict]:
    """挑出 delegated=true 的槽位；其余（钉死 / 有默认值）不提问、不写决策。"""
    picked: list[dict] = []
    for index, request in enumerate(payload["requests"]):
        if not isinstance(request, dict):
            raise FillerError("E_INPUT", f"第 {index + 1} 个槽位题面不是对象")
        if request.get("delegated") is not True:
            continue
        slot = request.get("slot")
        if not isinstance(slot, str) or not slot.strip():
            raise FillerError("E_INPUT", f"第 {index + 1} 个槽位没有 slot 名字")
        raw_options = request.get("options")
        if not isinstance(raw_options, list) or not raw_options:
            raise FillerError("E_INPUT", f"槽位 {slot!r} 没有选项")
        options = []
        seen: set[str] = set()
        for option in raw_options:
            if not isinstance(option, dict):
                raise FillerError("E_INPUT", f"槽位 {slot!r} 的选项不是对象")
            letter = str(option.get("letter") or "").strip()
            value = str(option.get("value") or "")
            if not letter:
                raise FillerError("E_INPUT", f"槽位 {slot!r} 有选项没有 letter")
            if not value:
                raise FillerError("E_INPUT", f"槽位 {slot!r} 的选项 {letter} 没有 value")
            if letter in seen:
                raise FillerError("E_INPUT", f"槽位 {slot!r} 的字母 {letter} 重复")
            seen.add(letter)
            options.append(
                {
                    "letter": letter,
                    "value": value,
                    "label": str(option.get("label") or value),
                    "when": str(option.get("when") or ""),
                }
            )
        picked.append(
            {
                "slot": slot,
                "question": str(request.get("question") or slot),
                "options": options,
            }
        )
    return picked


def build_prompt(request: dict) -> str:
    """题面：问题 + 逐行选项（字母 + 值 + label + when）+ 「只回一个字母」。"""
    lines = [f"问题：{request['question']}", "选项："]
    for option in request["options"]:
        parts = [f"{option['letter']}. 值={option['value']}"]
        if option["label"] and option["label"] != option["value"]:
            parts.append(f"说明={option['label']}")
        if option["when"]:
            parts.append(f"适用={option['when']}")
        lines.append("  " + "  ".join(parts))
    lines.append("")
    lines.append("只回一个字母（从上面的字母里选一个），不要解释，不要输出别的内容。")
    return "\n".join(lines)


def ask(url: str, model: str, prompt: str, timeout: float) -> str:
    """POST ollama /api/chat，返回 message.content。传输/HTTP/模型问题一律 E_MODEL。"""
    endpoint = url.rstrip("/") + "/api/chat"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,  # 必须显式传：thinking 模型不传则 content 为空、只有 reasoning
        "options": {"temperature": 0},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace")
        except OSError:
            detail = ""
        hint = "（模型不存在？先 ollama pull）" if error.code == 404 else ""
        raise FillerError(
            "E_MODEL",
            f"ollama 返回 HTTP {error.code}：{_clip(detail) or error.reason}{hint}",
        ) from None
    except TimeoutError:
        raise FillerError("E_MODEL", f"ollama 超时（>{timeout:g} 秒）：{endpoint}") from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise FillerError("E_MODEL", f"ollama 超时（>{timeout:g} 秒）：{endpoint}") from None
        raise FillerError("E_MODEL", f"连不上 ollama（{endpoint}）：{error.reason}") from None
    except OSError as error:
        raise FillerError("E_MODEL", f"连不上 ollama（{endpoint}）：{error}") from None
    text = raw.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise FillerError("E_MODEL", f"ollama 返回的不是 JSON：{_clip(text)}") from None
    if not isinstance(data, dict):
        raise FillerError("E_MODEL", f"ollama 返回的 JSON 顶层不是对象：{_clip(text)}")
    if data.get("error"):
        raise FillerError("E_MODEL", f"ollama 报错：{data['error']}")
    message = data.get("message") or {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise FillerError(
            "E_MODEL",
            f"ollama 响应里没有 message.content：{_clip(json.dumps(data, ensure_ascii=False))}",
        )
    return content


def parse_letter(answer: str, request: dict) -> str:
    """strip 后取第一个字符：必须是大写字母，且在该槽位选项字母集合内。否则 E_SLOT。"""
    slot = request["slot"]
    letters = [option["letter"] for option in request["options"]]
    raw = answer.strip()
    if not raw:
        raise FillerError(
            "E_SLOT",
            f"槽位 {slot!r}：模型回答为空（原始回答 {answer!r}）。"
            "thinking 模型若没显式传 think=false，content 只剩 reasoning，会是空的。",
        )
    first = raw[0]
    if first not in LETTERS:
        raise FillerError(
            "E_SLOT",
            f"槽位 {slot!r}：模型回答的首字符 {first!r} 不是大写字母"
            f"（原始回答 {_clip(raw)!r}；可选字母：{', '.join(letters)}）",
        )
    if first not in letters:
        raise FillerError(
            "E_SLOT",
            f"槽位 {slot!r}：模型回答的字母 {first!r} 不在选项里"
            f"（原始回答 {_clip(raw)!r}；可选字母：{', '.join(letters)}）",
        )
    return first


def fill(requests: list[dict], url: str, model: str, timeout: float) -> dict:
    """逐个 delegated 槽位提问，返回 {"槽位": "值"}；任何一个失败都不写盘。"""
    decisions: dict[str, str] = {}
    for request in requests:
        prompt = build_prompt(request)
        answer = ask(url, model, prompt, timeout)
        letter = parse_letter(answer, request)
        value = next(
            option["value"] for option in request["options"] if option["letter"] == letter
        )
        decisions[request["slot"]] = value
        print(f"{request['slot']} → {letter} → {value}")
    return decisions


def write_decisions(path: str | Path, decisions: dict) -> None:
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(decisions, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        raise FillerError("E_WRITE", f"写不了决策文件：{target}（{error}）") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fill_with_model",
        description="让 ollama 小模型在槽位题面里只回一个字母，产出 decisions.json",
    )
    parser.add_argument("slots", help="python -m nlz slots <文件> 的输出（JSON）")
    parser.add_argument("-o", "--out", required=True, help="写出的 decisions.json")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"ollama 地址（默认 {DEFAULT_URL}）")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名（默认 {DEFAULT_MODEL}）")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help=f"单次请求超时秒数（默认 {DEFAULT_TIMEOUT:g}）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Windows 控制台默认 GBK，中文错误消息会乱码，这里统一成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        payload = load_slots(args.slots)
        requests = normalized_requests(payload)
        if not requests:
            print("ok: 没有委托槽位（delegated=false），决策为空")
        decisions = fill(requests, args.url, args.model, args.timeout)
        write_decisions(args.out, decisions)
        print(f"ok: 已写入 {args.out}（{len(decisions)} 个槽位）")
        return 0
    except FillerError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
