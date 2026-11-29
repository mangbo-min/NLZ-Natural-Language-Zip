"""最小模型客户端：只做两件事 —— 回一个选项字母、写一段函数体。

引擎不导入 scripts/，所以这里实现最薄的一层（urllib + JSON），
`fill_with_model.py` / `fill_fragment.py` 仍是独立工具，逻辑以本模块为准。
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from .errors import NlzError
from .slots import SlotRequest

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_CHOICE_MODEL = "qwen3.5-wsp:0.8b"
DEFAULT_FRAGMENT_MODEL = "nlz-frag:v1"

_FENCE = re.compile(r"^\s*```[A-Za-z0-9_-]*\s*$")


def _post(url: str, payload: dict, timeout: float) -> dict:
    endpoint = url.rstrip("/") + "/api/chat"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace")[:200]
        except OSError:
            pass
        raise NlzError("E_SLOT", f"模型返回 HTTP {error.code}：{detail or error.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise NlzError("E_SLOT", f"连不上模型（{endpoint}）：{error}") from None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise NlzError("E_SLOT", f"模型返回的不是 JSON：{raw[:200]}") from None
    if data.get("error"):
        raise NlzError("E_SLOT", f"模型报错：{data['error']}")
    content = (data.get("message") or {}).get("content")
    if not isinstance(content, str):
        raise NlzError("E_SLOT", "模型响应里没有 message.content（think 没关？）")
    return {"content": content}


def _chat(url: str, model: str, prompt: str, timeout: float, num_predict: int) -> str:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,  # thinking 模型不传这个，content 只剩 reasoning
        "options": {"temperature": 0, "num_predict": num_predict},
    }
    return _post(url, payload, timeout)["content"]


def strip_fences(text: str) -> str:
    """去掉 markdown 代码围栏与首尾空行；模型常不听话地包一层。"""
    rows = [row for row in text.replace("\r\n", "\n").split("\n") if not _FENCE.match(row)]
    while rows and not rows[0].strip():
        rows.pop(0)
    while rows and not rows[-1].strip():
        rows.pop()
    return "\n".join(rows)


def letter_prompt(request: SlotRequest) -> str:
    lines = [f"问题：{request.question}", "选项："]
    for option in request.options:
        parts = [f"{option.letter}. 值={option.value}"]
        if option.label and option.label != option.value:
            parts.append(f"说明={option.label}")
        if option.when:
            parts.append(f"适用={option.when}")
        lines.append("  " + "  ".join(parts))
    lines += ["", "只回一个字母（从上面的字母里选一个），不要解释。"]
    return "\n".join(lines)


def parse_letter(answer: str, request: SlotRequest) -> str:
    raw = answer.strip()
    if not raw:
        raise NlzError("E_SLOT", f"槽位 {request.name!r}：模型回答为空")
    letters = {option.letter: option.value for option in request.options}
    first = raw[0].upper()
    if first not in letters:
        raise NlzError(
            "E_SLOT",
            f"槽位 {request.name!r}：模型回答 {raw[:40]!r} 的首字符不在选项里"
            f"（可选：{', '.join(sorted(letters))}）",
        )
    return letters[first]


def ask_letter(
    request: SlotRequest,
    url: str = DEFAULT_URL,
    model: str = DEFAULT_CHOICE_MODEL,
    timeout: float = 30,
) -> str:
    return parse_letter(_chat(url, model, letter_prompt(request), timeout, 8), request)


def fragment_prompt(request: SlotRequest, context: str = "", hint: str | None = None) -> str:
    allowed = ", ".join(request.allowed) or "payload"
    lines = [
        f"需求：{request.question}",
        "",
    ]
    if context.strip():
        lines += ["行为用例（合法请求必须放过，违规请求必须拒绝）：", context.strip(), ""]
    if hint:
        lines += [
            f"条件提示（从规则/测试归纳的拒绝条件；条件为 true 时 raise）：{hint}",
            "条件为 true 时直接 raise；不要写成 if not(...) 的反面条件。",
            "",
        ]
    lines += [
        "约束：",
        f"1. 只能出现这些名字：{allowed}；可以写字面量、比较、布尔运算。",
        "2. 禁止 import/from/def/class/lambda/try/global/nonlocal/双下划线名字。",
        f"3. 最多 {request.max_lines or 4} 个非空行，缩进 4 个空格。",
        '4. 违反需求时 raise HTTPException(400, "消息")；合法请求必须放过。',
        "",
        "只输出函数体代码行，不要 markdown 代码块，不要解释。",
    ]
    return "\n".join(lines)


def ask_fragment(
    request: SlotRequest,
    url: str = DEFAULT_URL,
    model: str = DEFAULT_FRAGMENT_MODEL,
    timeout: float = 60,
    context: str = "",
    hint: str | None = None,
) -> str:
    prompt = fragment_prompt(request, context, hint)
    return strip_fences(_chat(url, model, prompt, timeout, 240))
