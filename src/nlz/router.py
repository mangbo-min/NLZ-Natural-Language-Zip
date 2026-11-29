"""决策路由器：写死 > 决策文件 > 小模型 > 追问。

每个来源是一段可调用对象（`(缺失的 SlotRequest 列表) -> {槽位: 值}`），
失败就记一笔、交给下一个来源；全都填不上就抛 E_SLOT 并把「该问什么」写清楚。
**不重试**：0007 实测报错回灌 2 轮仍 0/9，重试只是把错误拖长。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from .errors import NlzError
from .expand import validate_fragment
from .parse import Spec
from .slots import SlotRequest, requests_for, resolve as resolve_decisions

Source = Callable[[list[SlotRequest]], dict]


@dataclass(frozen=True)
class Attempt:
    source: str
    filled: dict
    problems: tuple

    def line(self) -> str:
        if self.problems:
            return f"[{self.source}] 填了 {len(self.filled)} 个，问题：{'; '.join(self.problems)}"
        return f"[{self.source}] 填了 {len(self.filled)} 个"


def _question(request: SlotRequest) -> str:
    if request.type == "fragment":
        allowed = ", ".join(request.allowed) or "payload"
        if "写函数体" in request.question:
            return f"{request.question}（允许：{allowed}）"
        return f"{request.question}（写函数体，最多 {request.max_lines} 行；允许：{allowed}）"
    options = "；".join(f"{option.letter}={option.value}" for option in request.options)
    return f"{request.question}（可选：{options}）"


def _accept(request: SlotRequest, value, line: int) -> str:
    if not isinstance(value, str):
        raise NlzError("E_SLOT", f"槽位 {request.name!r} 的值必须是字符串，拿到 {type(value).__name__}")
    if request.type == "fragment":
        return validate_fragment(value, request, line)
    letters = {option.letter: option.value for option in request.options}
    if value in letters:
        return letters[value]
    if value in {option.value for option in request.options}:
        return value
    raise NlzError(
        "E_SLOT",
        "槽位 %r 的值 %r 不在选项里（可选：%s）"
        % (request.name, value, ", ".join(o.value for o in request.options)),
    )


def route(
    spec: Spec,
    meta: dict,
    decisions: dict | None = None,
    sources: Iterable[tuple[str, Source]] | None = None,
) -> tuple[dict, tuple[Attempt, ...]]:
    """返回 (最终决策, 每个来源的尝试记录)。填不满就 E_SLOT，含追问文本。"""
    requests = requests_for(meta)
    by_name = {request.name: request for request in requests}

    merged: dict = {}
    for name, value in (decisions or {}).items():
        merged[name] = value
    for name, value in spec.slots.items():
        if value is None:
            continue
        if name in merged and merged[name] != value:
            raise NlzError(
                "E_SLOT",
                f"槽位 {name!r} 冲突：说明书写 {value!r}，决策给 {merged[name]!r}",
            )
        merged[name] = value

    # 说明书里写死的槽位已经有人决定了，只有 ? 才是路由要填的
    delegated = [name for name, value in spec.slots.items() if value is None]

    attempts: list[Attempt] = []
    for label, source in sources or []:
        missing = [by_name[name] for name in delegated if name not in merged and name in by_name]
        if not missing:
            break
        try:
            produced = source(missing) or {}
        except NlzError as error:
            attempts.append(Attempt(label, {}, (str(error),)))
            continue
        filled: dict = {}
        problems: list[str] = []
        for request in missing:
            if request.name not in produced:
                continue
            try:
                filled[request.name] = _accept(
                    request, produced[request.name], spec.slot_lines.get(request.name, 0)
                )
            except NlzError as error:
                problems.append(f"{request.name}: {error.message}")
        merged.update(filled)
        attempts.append(Attempt(label, filled, tuple(problems)))

    unknown = sorted(set(merged) - set(by_name))
    if unknown:
        raise NlzError(
            "E_SLOT",
            f"决策里的槽位 {', '.join(unknown)} 模板不认识（模板有：{', '.join(by_name) or '无'}）",
        )

    still_missing = [by_name[name] for name in delegated if name not in merged]
    if still_missing:
        lines = ["没有决策来源能填满这些槽位（还没开始展开）："]
        for request in still_missing:
            lines.append(f"  {request.name} —— 追问：{_question(request)}")
        if attempts:
            lines.append("  各来源的尝试：")
            lines.extend("    " + attempt.line() for attempt in attempts)
        lines.append(
            "  可以：写进 decisions 文件（--decisions）、换一个 --choice-model / --fragment-model，"
            "或在说明书里用「槽 名字 = 值」写死。"
        )
        raise NlzError("E_SLOT", "\n".join(lines))

    chosen = resolve_decisions(requests, merged)
    return chosen, tuple(attempts)
