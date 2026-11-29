"""槽位协议：SlotRequest（题面）→ decisions（决策）→ 值。

两种槽位：
- choice：答案必须落在选项里（写死值 / 人填 / 小模型回字母）
- fragment：答案是一段受限 Python 函数体（片段槽），由门禁裁决对错

说明书里 `槽 路由 = ?` 的意思是「我不决定，但你必须有人决定」：
没人给决策就报 E_SLOT，绝不悄悄用默认值 —— 否则「交给了模型」会变成「其实没人管」。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from .errors import NlzError


@dataclass(frozen=True)
class Option:
    letter: str
    value: str
    label: str
    when: str


@dataclass(frozen=True)
class SlotRequest:
    name: str
    question: str
    options: tuple[Option, ...]
    default: str | None
    type: str = "choice"  # choice | fragment
    fallback: str | None = None  # 片段槽没被委托时用的默认函数体
    max_lines: int | None = None
    allowed: tuple[str, ...] = dc_field(default_factory=tuple)


def requests_for(meta: dict) -> tuple[SlotRequest, ...]:
    """模板 meta.json → 槽位题面（按声明顺序，稳定）。"""
    requests: list[SlotRequest] = []
    for name, conf in (meta.get("slots") or {}).items():
        if not isinstance(conf, dict):
            raise NlzError("E_SLOT", f"模板里槽位 {name!r} 的声明必须是对象")
        kind = str(conf.get("type") or "choice")
        if kind not in ("choice", "fragment"):
            raise NlzError("E_SLOT", f"槽位 {name!r} 的 type 只认 choice/fragment，拿到 {kind!r}")
        question = str(conf.get("question") or name)
        if kind == "fragment":
            max_lines = conf.get("max_lines")
            if max_lines is not None and (not isinstance(max_lines, int) or max_lines < 1):
                raise NlzError("E_SLOT", f"片段槽 {name!r} 的 max_lines 必须是正整数")
            allowed = conf.get("allowed") or []
            if not isinstance(allowed, list) or not all(isinstance(item, str) for item in allowed):
                raise NlzError("E_SLOT", f"片段槽 {name!r} 的 allowed 必须是字符串数组")
            requests.append(
                SlotRequest(
                    name=name,
                    question=question,
                    options=(),
                    default=None,
                    type="fragment",
                    fallback=conf.get("fallback"),
                    max_lines=max_lines,
                    allowed=tuple(allowed),
                )
            )
            continue

        options = []
        for index, raw in enumerate(conf.get("options") or []):
            if isinstance(raw, str):
                raw = {"value": raw, "label": raw}
            value = str(raw.get("value", ""))
            if not value:
                raise NlzError("E_SLOT", f"槽位 {name!r} 第 {index + 1} 个选项没有 value")
            options.append(
                Option(
                    letter=str(raw.get("letter") or chr(ord("A") + index)),
                    value=value,
                    label=str(raw.get("label") or value),
                    when=str(raw.get("when") or ""),
                )
            )
        if not options:
            raise NlzError("E_SLOT", f"槽位 {name!r} 没有选项")
        requests.append(
            SlotRequest(
                name=name,
                question=question,
                options=tuple(options),
                default=conf.get("default"),
            )
        )
    return tuple(requests)


def requests_json(requests: tuple[SlotRequest, ...], delegated: set[str] | None = None) -> list[dict]:
    """给 `nlz slots` 与 filler 的题面。"""
    delegated = delegated or set()
    out = []
    for request in requests:
        item = {
            "slot": request.name,
            "question": request.question,
            "type": request.type,
            "delegated": request.name in delegated,
        }
        if request.type == "fragment":
            item.update(
                {
                    "fallback": request.fallback,
                    "max_lines": request.max_lines,
                    "allowed": list(request.allowed),
                }
            )
        else:
            item.update(
                {
                    "default": request.default,
                    "options": [
                        {
                            "letter": option.letter,
                            "value": option.value,
                            "label": option.label,
                            "when": option.when,
                        }
                        for option in request.options
                    ],
                }
            )
        out.append(item)
    return out


def load_decisions(path: str | Path) -> dict:
    """决策文件：{"槽位": "值"}；choice 槽的值也可以写选项字母，fragment 槽的值是函数体。"""
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NlzError("E_SLOT", f"读不到决策文件：{source}") from None
    except UnicodeDecodeError:
        raise NlzError("E_SLOT", f"决策文件不是 UTF-8 文本：{source}") from None
    except IsADirectoryError:
        raise NlzError("E_SLOT", f"决策路径是目录，不是文件：{source}") from None
    except PermissionError:
        raise NlzError("E_SLOT", f"没有权限读决策文件：{source}") from None
    except json.JSONDecodeError as error:
        raise NlzError("E_SLOT", f"决策文件不是合法 JSON：{source}（{error}）") from None
    if not isinstance(data, dict):
        raise NlzError("E_SLOT", f"决策文件顶层必须是对象：{source}")
    decisions = {}
    for name, value in data.items():
        if not isinstance(value, str):
            raise NlzError("E_SLOT", f"决策 {name!r} 的值必须是字符串，拿到 {value!r}")
        decisions[str(name)] = value
    return decisions


def resolve(requests: tuple[SlotRequest, ...], decisions: dict) -> dict:
    """决策 → 每个槽位一个值。未知槽位、值不在选项内、该给没给，都报 E_SLOT。"""
    by_name = {request.name: request for request in requests}
    for name in decisions:
        if name not in by_name:
            raise NlzError(
                "E_SLOT",
                f"决策里的槽位 {name!r} 模板不认识（模板有：{', '.join(by_name) or '无'}）",
            )
    chosen: dict = {}
    for request in requests:
        raw = decisions.get(request.name)
        if request.type == "fragment":
            if raw is not None:
                if not raw.strip():
                    raise NlzError("E_SLOT", f"片段槽 {request.name!r} 的决策是空的")
                chosen[request.name] = raw
            elif request.fallback is not None:
                chosen[request.name] = request.fallback
            else:
                raise NlzError(
                    "E_SLOT",
                    f"片段槽 {request.name!r} 既没有决策也没有 fallback（需要 filler 给一段函数体）",
                )
            continue
        if raw is not None:
            letter = raw.strip()
            by_letter = {option.letter: option for option in request.options}
            if letter in by_letter:
                chosen[request.name] = by_letter[letter].value
                continue
            if letter in {option.value for option in request.options}:
                chosen[request.name] = letter
                continue
            raise NlzError(
                "E_SLOT",
                "槽位 %r 的值 %r 不在选项里（可选：%s）"
                % (request.name, raw, ", ".join(o.value for o in request.options)),
            )
        if request.default is not None:
            chosen[request.name] = request.default
            continue
        raise NlzError(
            "E_SLOT",
            f"槽位 {request.name!r} 既没有决策也没有默认值（需要 filler 给一个值）",
        )
    return chosen
