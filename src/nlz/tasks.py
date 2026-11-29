"""输入编译器：说明书 + 模板 → 结构化任务包；决策先过 Schema，再放行展开。

这是「请求侧」的第一段：把散装题面收成一个可被程序/模型消费的任务包
{task_type, schema, evidence, constraints, expected_format}，
并把「缺什么、该问谁」说清楚（拒绝或追问），而不是等 expand 才炸。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .errors import NlzError
from .expand import read_meta, resolve
from .parse import Field, Spec
from .slots import SlotRequest, requests_for, resolve as resolve_decisions

TASK_TYPE = "nlz.build"
FRAGMENT_METHODS = ("POST", "PATCH", "PUT")
_MISSING = object()


# --------------------------------------------------------------------------- #
# 片段条件归纳：规则 + 测试 → 一行「拒绝条件」hint
#
# 归纳只从「2xx 放过用例 vs 4xx 拒绝用例」的差异字段出发；规则已经覆盖的 4xx
# 不算片段的职责。谓词覆盖：空值、字符串长度、数值区间、等值/枚举、布尔互斥，
# 多字段用 and 合取。归纳不出来返回 None，由调用方写「无法从用例归纳」。
# --------------------------------------------------------------------------- #


def _numeric(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _default_value(field: Field):
    """实体默认值 → Python 值；没默认值返回 _MISSING。

    parse 已经把默认值按类型解析成 bool/int/float/str，这里只做形状兜底
    （手工构造 Spec 的测试可能塞原始字符串）。
    """
    if field.default is None:
        return _MISSING
    value = field.default
    if field.type == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() == "true"
    if field.type == "int":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        try:
            return int(str(value))
        except ValueError:
            return _MISSING
    if field.type == "float":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        try:
            return float(str(value))
        except ValueError:
            return _MISSING
    return value


def _value(case, field: Field, defaults: dict):
    if field.name in case.body:
        return case.body[field.name]
    return defaults.get(field.name, _MISSING)


def _payload(case, defaults: dict) -> dict:
    return {**defaults, **case.body}


def _rule_covers(rule, case) -> bool:
    """规则「field 为空 -> status」是否已经兜住这条用例。"""
    if rule.status != case.status or rule.field not in case.body:
        return False
    value = case.body[rule.field]
    return isinstance(value, str) and not value.strip()


def _fragment_cases(spec: Spec) -> tuple[list, list]:
    reject, accept = [], []
    for case in spec.tests:
        if case.method not in FRAGMENT_METHODS:
            continue
        if case.status == 400:
            if any(_rule_covers(rule, case) for rule in spec.rules):
                continue
            reject.append(case)
        elif 200 <= case.status < 300:
            accept.append(case)
    return reject, accept


def _literal(value) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _get_expr(field: Field, defaults: dict) -> str:
    key = json.dumps(field.name, ensure_ascii=False)
    default = defaults.get(field.name, _MISSING)
    if default is _MISSING:
        return f"payload.get({key})"
    return f"payload.get({key}, {_literal(default)})"


def _string_expr(field: Field) -> str:
    key = json.dumps(field.name, ensure_ascii=False)
    return f'str(payload.get({key}) or "")'


def _field_predicates(
    field: Field, rejects: list, accepts: list, defaults: dict
) -> list[tuple[str, Callable[[dict], bool]]]:
    """一个字段上「对所有拒绝用例为真」的候选谓词：(表达式, 判定函数)。"""
    reject_values = [_value(case, field, defaults) for case in rejects]
    if any(value is _MISSING for value in reject_values):
        return []
    accept_values = [_value(case, field, defaults) for case in accepts]
    if any(value is _MISSING for value in accept_values):
        return []
    predicates: list[tuple[str, Callable[[dict], bool]]] = []
    name = field.name

    if field.type == "str":
        # 1) 空值：拒绝用例全空、放过用例全非空
        if all(isinstance(value, str) and not value.strip() for value in reject_values) and all(
            isinstance(value, str) and value.strip() for value in accept_values
        ):
            predicates.append(
                (
                    f"not {_string_expr(field)}.strip()",
                    lambda payload, n=name: not str(payload.get(n) or "").strip(),
                )
            )
            return predicates
        # 2) 等值/枚举：拒绝值与放过值不相交，且都是短字符串（避免把长标题当字面量）
        reject_set = set(reject_values)
        accept_set = set(accept_values)
        if (
            all(isinstance(value, str) for value in reject_values + accept_values)
            and reject_set.isdisjoint(accept_set)
            and 2 <= len(accept_set) <= 4
            and 1 <= len(reject_set) <= 4
            and max(len(value) for value in reject_set | accept_set) <= 12
        ):
            allowed = ", ".join(_literal(value) for value in sorted(accept_set))
            allowed_values = tuple(sorted(accept_set))
            predicates.append(
                (
                    f"payload.get({json.dumps(name, ensure_ascii=False)}) not in ({allowed})",
                    lambda payload, n=name, values=allowed_values: payload.get(n) not in values,
                )
            )
            return predicates
        # 3) 字符串长度上下界
        reject_lengths = [len(value) for value in reject_values]
        accept_lengths = [len(value) for value in accept_values]
        if min(reject_lengths) > max(accept_lengths):
            bound = max(accept_lengths)
            predicates.append(
                (
                    f"len({_string_expr(field)}) > {bound}",
                    lambda payload, n=name, b=bound: len(str(payload.get(n) or "")) > b,
                )
            )
        elif max(reject_lengths) < min(accept_lengths):
            bound = min(accept_lengths)
            predicates.append(
                (
                    f"len({_string_expr(field)}) < {bound}",
                    lambda payload, n=name, b=bound: len(str(payload.get(n) or "")) < b,
                )
            )
    elif field.type in ("int", "float"):
        if not all(_numeric(value) for value in reject_values + accept_values):
            return []
        low = min(accept_values)
        high = max(accept_values)
        getter = _get_expr(field, defaults)
        below = [value for value in reject_values if value < low]
        above = [value for value in reject_values if value > high]
        if below and not above:
            bound = max(below)
            predicates.append(
                (
                    f"{getter} <= {bound:g}",
                    lambda payload, n=name, b=bound: _numeric(payload.get(n)) and payload[n] <= b,
                )
            )
        elif above and not below:
            bound = min(above)
            predicates.append(
                (
                    f"{getter} >= {bound:g}",
                    lambda payload, n=name, b=bound: _numeric(payload.get(n)) and payload[n] >= b,
                )
            )
        elif below and above and len(below) + len(above) == len(reject_values):
            low_reject = max(below)
            high_reject = min(above)
            predicates.append(
                (
                    f"{getter} <= {low_reject:g} or {getter} >= {high_reject:g}",
                    lambda payload, n=name, a=low_reject, b=high_reject: _numeric(payload.get(n))
                    and (payload[n] <= a or payload[n] >= b),
                )
            )
    elif field.type == "bool":
        if all(value is True for value in reject_values):
            predicates.append(
                (
                    f"{_get_expr(field, defaults)} is True",
                    lambda payload, n=name: payload.get(n) is True,
                )
            )
        if all(value is False for value in reject_values):
            predicates.append(
                (
                    f"{_get_expr(field, defaults)} is False",
                    lambda payload, n=name: payload.get(n) is False,
                )
            )
    return predicates


def infer_fragment_hint(spec: Spec) -> str | None:
    """从规则 + 测试归纳片段的拒绝条件；归纳不出来返回 None（不硬凑）。"""
    if not spec.entities:
        return None
    reject, accept = _fragment_cases(spec)
    if not reject or not accept:
        return None
    entity = spec.entities[0]
    defaults = {}
    for field in entity.fields:
        value = _default_value(field)
        if value is not _MISSING:
            defaults[field.name] = value
    reject_payloads = [_payload(case, defaults) for case in reject]
    accept_payloads = [_payload(case, defaults) for case in accept]
    candidates: list[tuple[str, Callable[[dict], bool], str]] = []
    for field in entity.fields:
        for expression, predicate in _field_predicates(field, reject, accept, defaults):
            if all(predicate(payload) for payload in reject_payloads):
                candidates.append((expression, predicate, field.name))
    if not candidates:
        return None
    # 合取不能命中任何放过用例；命中就丢掉最能命中放过用例的那条。
    while candidates and any(
        all(predicate(payload) for _, predicate, _ in candidates) for payload in accept_payloads
    ):
        def hits(item: tuple) -> int:
            _, predicate, _ = item
            return sum(1 for payload in accept_payloads if predicate(payload))

        candidates.sort(key=hits, reverse=True)
        candidates.pop(0)
    if not candidates:
        return None
    parts = [expression for expression, _, _ in candidates]
    if len(parts) == 1:
        return parts[0]
    return " and ".join(f"({part})" for part in parts)


def _slot_schema(request: SlotRequest, hint: str | None = None) -> dict:
    if request.type == "fragment":
        return {
            "type": "string",
            "max_lines": request.max_lines,
            "allowed": list(request.allowed),
            "fallback": request.fallback,
            "hint": hint,
        }
    return {"type": "string", "enum": [option.value for option in request.options]}


def _evidence(spec: Spec) -> list[dict]:
    """绑定知识/证据：说明书里支撑这次构建的原句，带行号。"""
    lines = [spec.package_line, spec.stack_line]
    if spec.entities:
        lines.append(spec.entities[0].line)
    lines.extend(rule.line for rule in spec.rules)
    lines.extend(spec.slot_lines.values())
    # 片段的行为语义常常只在「测试」语句里（期望 400 的用例），必须一起绑进证据
    lines.extend(case.line for case in spec.tests)
    unique = sorted(set(lines))
    return [{"line": number, "text": spec.lines.get(number, "")} for number in unique]


def _questions(spec: Spec, requests: tuple[SlotRequest, ...], hint: str | None = None) -> dict:
    """缺字段时给「追问」，而不是只报错。"""
    by_name = {request.name: request for request in requests}
    questions = {}
    for name, value in spec.slots.items():
        if value is not None:
            continue
        request = by_name.get(name)
        if request is None:
            continue
        if request.type == "fragment":
            hint_text = hint if hint else "无法从用例归纳"
            questions[name] = (
                f"{request.question}（写一段函数体，最多 {request.max_lines} 行；"
                f"允许的名字：{', '.join(request.allowed)}；条件提示：{hint_text}）"
            )
        else:
            options = "；".join(f"{o.letter}={o.value}" for o in request.options)
            questions[name] = f"{request.question}（可选：{options}）"
    return questions


def task_package(spec: Spec, meta: dict) -> dict:
    requests = requests_for(meta)
    hint = infer_fragment_hint(spec)
    properties = {
        request.name: _slot_schema(request, hint if request.type == "fragment" else None)
        for request in requests
    }
    required = []
    for request in requests:
        delegated = request.name in spec.slots and spec.slots[request.name] is None
        if request.type == "fragment":
            must = delegated or request.fallback is None
        else:
            must = delegated or request.default is None
        if must:
            required.append(request.name)
    return {
        "task_type": TASK_TYPE,
        "package": spec.package,
        "stack": spec.stack,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": sorted(required),
            "additionalProperties": False,
        },
        "evidence": _evidence(spec),
        "constraints": {
            "fragment_max_lines": {
                request.name: request.max_lines
                for request in requests
                if request.type == "fragment" and request.max_lines is not None
            },
            "decisions_must_be_strings": True,
        },
        "expected_format": {"kind": "json-object", "encoding": "utf-8"},
        "questions": _questions(spec, requests, hint),
    }


def check_decisions(spec: Spec, meta: dict, decisions: dict) -> dict:
    """Schema 放行：多出来的键、类型不对、值不在选项、该给的没给，都报 E_SLOT（带追问）。"""
    requests = requests_for(meta)
    by_name = {request.name: request for request in requests}
    problems: list[str] = []
    for name, value in decisions.items():
        request = by_name.get(name)
        if request is None:
            problems.append(f"多出来的槽位 {name!r}（模板没声明；模板有：{', '.join(by_name)}）")
            continue
        if not isinstance(value, str):
            problems.append(f"槽位 {name!r} 的值必须是字符串，拿到 {type(value).__name__}")
            continue
        if request.type == "fragment":
            if not value.strip():
                problems.append(f"片段槽 {name!r} 的决策是空的")
            continue
        if value in {option.letter for option in request.options}:
            continue
        if value not in {option.value for option in request.options}:
            problems.append(
                "槽位 %r 的值 %r 不在选项里（可选：%s）"
                % (name, value, ", ".join(option.value for option in request.options))
            )
    for name, value in spec.slots.items():
        if value is None and name not in decisions:
            question = _questions(spec, requests, infer_fragment_hint(spec)).get(name, name)
            problems.append(f"缺决策 {name!r} —— 追问：{question}")
        elif value is not None and name in decisions and decisions[name] != value:
            problems.append(
                f"槽位 {name!r} 冲突：说明书写 {value!r}，决策给 {decisions[name]!r}"
            )
    if problems:
        raise NlzError(
            "E_SLOT",
            "决策没通过 Schema 校验（还没开始展开）：\n  " + "\n  ".join(problems),
        )
    merged = {name: value for name, value in spec.slots.items() if value is not None}
    merged.update(decisions)
    return resolve_decisions(requests, merged)


def package_from_file(template_dir: Path, spec: Spec) -> dict:
    return task_package(spec, read_meta(Path(template_dir)))


def resolve_for(spec: Spec, templates_root: Path) -> Path:
    return resolve(spec.stack, templates_root)
