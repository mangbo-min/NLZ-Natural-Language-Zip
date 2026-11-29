#!/usr/bin/env python3
"""片段 filler：任务包 → 特调模型 → AST 投影 → 引擎校验 → decisions.json。

闭环里的位置：

    python -m nlz tasks <spec>  --(JSON)-->  本脚本 + ollama(nlz-frag:v1)
        --> decisions.json  --(nlz build --decisions)--> 产物 + 三道门禁

只做一件事：把「required 里 type=fragment 的槽」问出来。choice 槽不碰（那是
fill_with_model.py 的活），所以本脚本写出的 decisions 只含片段槽；调用方需要时
可以把 choice 决策与本文件的输出合并后再 `nlz build`。

调 ollama 的三条硬约定（与 Modelfile 一致）：
- **不传 system 消息**：nlz-frag:v1 的契约和 few-shot 烘在 Modelfile 的 SYSTEM 里，
  请求里再传 system 会覆盖它；这里 messages 只有一条 user。
- `think=false`：thinking 模型不显式关会只剩 reasoning、content 为空。
- `temperature=0`、`num_predict=240`：与 Modelfile 的 PARAMETER 一致，greedy、不重试。

校验用引擎真实现 `nlz.expand.validate_fragment`（不是本脚本另写一套）：
限行 / 禁结构 / 查符号都由引擎裁决；不通过就 E_SLOT 退出，**不写文件、不重试**。

输入说明：`nlz tasks` 的任务包目前 evidence 只带 包/栈/实体/规则/槽位，**不含测试行**；
而片段的行为语义往往写在 `测试 ... 期望 400` 里。因此本脚本额外支持 `--spec <文件>`
把说明书全文（尤其测试行）作为行为上下文写进题面。没有 --spec 也能跑，但只能按
questions 里的追问写，能不能过门禁不保证。

用法：
    python -m nlz tasks examples/fragment.nlz > .tmp/tasks.json
    python scripts/fill_fragment.py .tmp/tasks.json --spec examples/fragment.nlz \\
        -o .tmp/decisions.json [--url http://127.0.0.1:11434] [--model nlz-frag:v1]
    python -m nlz build examples/fragment.nlz -o .tmp/out --decisions .tmp/decisions.json
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from nlz.errors import NlzError  # noqa: E402
from nlz.expand import validate_fragment  # noqa: E402
from nlz.parse import ParseError, parse as parse_spec  # noqa: E402
from nlz.slots import SlotRequest  # noqa: E402
from frag_probe import constrained_extract  # noqa: E402  （task-4 的围栏剥离 + AST 投影）

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "nlz-frag:v1"
DEFAULT_TIMEOUT = 120.0
NUM_PREDICT = 240
BANNED_STRUCTS = "import / from / def / class / lambda / try / global / nonlocal / 双下划线名字"
CLIP = 300


class FillerError(Exception):
    """带机器可读 code 的错误：E_INPUT / E_MODEL / E_SLOT / E_WRITE。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


def _clip(text: str, limit: int = CLIP) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


# --------------------------------------------------------------------------- #
# 输入：nlz tasks 的任务包
# --------------------------------------------------------------------------- #


def load_tasks(path: str) -> dict:
    source = Path(path)
    try:
        raw = sys.stdin.read() if path == "-" else source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FillerError("E_INPUT", f"读不到任务包：{source}") from None
    except OSError as error:
        raise FillerError("E_INPUT", f"读不了任务包：{source}（{error}）") from None
    try:
        package = json.loads(raw)
    except json.JSONDecodeError as error:
        raise FillerError("E_INPUT", f"任务包不是合法 JSON：{source}（{error}）") from None
    if not isinstance(package, dict):
        raise FillerError("E_INPUT", f"任务包顶层必须是对象：{source}")
    schema = package.get("schema")
    if not isinstance(schema, dict):
        raise FillerError("E_INPUT", f"任务包缺少 schema 对象：{source}")
    if not isinstance(schema.get("properties"), dict):
        raise FillerError("E_INPUT", f"任务包的 schema.properties 必须是对象：{source}")
    if not isinstance(schema.get("required"), list):
        raise FillerError("E_INPUT", f"任务包的 schema.required 必须是数组：{source}")
    return package


def _is_fragment(prop: dict) -> bool:
    """fragment 槽的特征：带 max_lines / allowed / fallback；choice 槽带 enum。"""
    return any(key in prop for key in ("max_lines", "allowed", "fallback")) or prop.get(
        "type"
    ) == "fragment"


def fragment_slots(package: dict) -> list[dict]:
    """只取 required 里、且是 fragment 的槽位；choice 槽一律不发请求。"""
    schema = package["schema"]
    properties = schema["properties"]
    evidence = package.get("evidence") or []
    slots: list[dict] = []
    for name in schema["required"]:
        if not isinstance(name, str):
            raise FillerError("E_INPUT", "schema.required 里必须都是槽位名（字符串）")
        prop = properties.get(name)
        if not isinstance(prop, dict):
            raise FillerError("E_INPUT", f"required 里的槽位 {name!r} 在 properties 里没有声明")
        if not _is_fragment(prop):
            continue  # choice 槽不归本脚本管
        question = ""
        questions = package.get("questions") or {}
        if isinstance(questions, dict):
            question = str(questions.get(name) or "")
        if not question:
            question = str(prop.get("question") or name)
        # tasks 的 questions 里已经拼了「写一段函数体…；条件提示：…」，
        # 题面只需要原始追问；约束和 hint 由 build_prompt 单独排版。
        if "；条件提示：" in question:
            question = question[: question.index("；条件提示：")] + "）"
        if "（写一段函数体" in question:
            question = question[: question.index("（写一段函数体")]
        line = None
        for item in evidence:
            if isinstance(item, dict) and str(item.get("text", "")).startswith(f"槽 {name}"):
                line = item.get("line")
                break
        slots.append(
            {
                "name": name,
                "question": question,
                "prop": prop,
                "line": line,
                "evidence": evidence,
                "hint": prop.get("hint") if isinstance(prop.get("hint"), str) else None,
            }
        )
    return slots


def load_spec(path: str | None) -> str:
    if not path:
        return ""
    source = Path(path)
    try:
        return source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FillerError("E_INPUT", f"读不到 --spec 说明书：{source}") from None
    except OSError as error:
        raise FillerError("E_INPUT", f"读不了 --spec 说明书：{source}（{error}）") from None


# --------------------------------------------------------------------------- #
# 题面
# --------------------------------------------------------------------------- #


def behavior_for(spec_text: str) -> dict | None:
    """把说明书拆成「可用字段 / 片段要负责的 400 / 必须放过 / 规则已覆盖」。

    只解析、不改引擎：片段的行为语义在 `测试 ... 期望 400` 里，`nlz tasks` 的任务包
    目前不带测试行，所以 --spec 是补这块上下文的入口。
    """
    if not spec_text.strip():
        return None
    try:
        spec = parse_spec(spec_text, "<fill_fragment:spec>")
    except (ParseError, NlzError) as error:
        raise FillerError("E_INPUT", f"--spec 说明书解析失败：{error.message}") from None
    fields = []
    if spec.entities:
        for field in spec.entities[0].fields:
            default = f"={field.default}" if field.default is not None else ""
            fields.append(f"{field.name}:{field.type}{default}")
    covered: list[tuple] = []
    uncovered: list = []
    passing: list = []
    for case in spec.tests:
        rule = next(
            (
                rule
                for rule in spec.rules
                if rule.status == case.status
                and rule.field in case.body
                and case.body[rule.field] == ""
            ),
            None,
        )
        if rule is not None:
            covered.append((case, rule))
        elif case.status == 400 and case.method in ("POST", "PATCH", "PUT"):
            uncovered.append(case)
        elif 200 <= case.status < 300 and case.method in ("POST", "PATCH", "PUT"):
            passing.append(case)
    return {"fields": fields, "covered": covered, "uncovered": uncovered, "passing": passing}


def _case_text(case) -> str:
    body = json.dumps(case.body, ensure_ascii=False) if case.body else ""
    tail = f" 带 {body}" if body else ""
    return f"{case.method} {case.path}{tail} 期望 {case.status}"


def _numeric(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_MISSING = object()


def _get_expr(name: str, default: str = "0") -> str:
    key = json.dumps(name, ensure_ascii=False)
    return f'payload.get({key}, {default})'


def _value_predicates(name: str, ftype: str, reject_values: list, pass_values: list) -> list[tuple]:
    """单个字段上「对所有拒绝用例为真」的候选谓词：(Python 表达式, 判定函数)。"""
    predicates: list[tuple[str, object]] = []
    if ftype == "bool":
        if all(value is True for value in reject_values):
            predicates.append((f'{_get_expr(name)} is True', lambda value: value is True))
        if all(value is False for value in reject_values):
            predicates.append((f'{_get_expr(name)} is False', lambda value: value is False))
    elif ftype in ("int", "float"):
        if not all(_numeric(value) for value in reject_values):
            return []
        numbers = [value for value in pass_values if _numeric(value)]
        if not numbers:
            return []
        low, high = min(numbers), max(numbers)
        lower = _get_expr(name)
        if max(reject_values) < low:
            predicates.append(
                (
                    f"{lower} < {low:g}",
                    lambda value, bound=low: _numeric(value) and value < bound,
                )
            )
        elif min(reject_values) > high:
            predicates.append(
                (
                    f"{lower} > {high:g}",
                    lambda value, bound=high: _numeric(value) and value > bound,
                )
            )
        elif all(value < low or value > high for value in reject_values):
            predicates.append(
                (
                    f"{lower} < {low:g} or {lower} > {high:g}",
                    lambda value, a=low, b=high: _numeric(value) and (value < a or value > b),
                )
            )
    elif ftype == "str":
        if not all(isinstance(value, str) for value in reject_values):
            return []
        reject_lengths = [len(value) for value in reject_values]
        pass_lengths = [len(value) for value in pass_values if isinstance(value, str)]
        length = f'len(str({_get_expr(name, repr(""))} or ""))'
        if pass_lengths and min(reject_lengths) > max(pass_lengths):
            bound = max(pass_lengths)
            predicates.append(
                (
                    f"{length} > {bound}",
                    lambda value, b=bound: isinstance(value, str) and len(value) > b,
                )
            )
        elif pass_lengths and max(reject_lengths) < min(pass_lengths):
            bound = min(pass_lengths)
            predicates.append(
                (
                    f"{length} < {bound}",
                    lambda value, b=bound: isinstance(value, str) and len(value) < b,
                )
            )
        elif len(set(reject_values)) == 1 and all(
            value != reject_values[0] for value in pass_values if isinstance(value, str)
        ):
            literal = json.dumps(reject_values[0], ensure_ascii=False)
            predicates.append(
                (
                    f"{_get_expr(name, repr(''))} == {literal}",
                    lambda value, lit=reject_values[0]: value == lit,
                )
            )
    return predicates


def condition_hint(behavior: dict) -> str | None:
    """把「必须拒绝 / 必须放过」的用例推导成一条 Python 条件表达式。

    0.8B 实测不会自己做这个推导（会把字段值当字面量、或照抄 few-shot），
    所以输入编译器把用例归纳成条件提示，模型负责把它落成合法函数体。
    这是从用例数据推导的**最简充分条件**，只保证给定用例成立，不保证泛化。
    """
    types: dict[str, str] = {}
    for item in behavior["fields"]:
        name, _, rest = item.partition(":")
        types[name.strip()] = rest.split("=")[0].strip()
    rejects = behavior["uncovered"]
    passes = behavior["passing"]
    if not rejects:
        return None
    candidates: list[tuple[str, object, str]] = []
    for name, ftype in types.items():
        reject_values = [case.body.get(name, _MISSING) for case in rejects]
        if any(value is _MISSING for value in reject_values):
            continue
        pass_values = [case.body.get(name, _MISSING) for case in passes]
        for expression, predicate in _value_predicates(name, ftype, reject_values, pass_values):
            if all(predicate(value) for value in reject_values):
                candidates.append((expression, predicate, name))
    if not candidates:
        return None
    # 合取后的条件不能命中任何「必须放过」的用例；命中就丢掉最能命中放过用例的那条。
    while candidates and any(
        all(predicate(case.body.get(name, _MISSING)) for _, predicate, name in candidates)
        for case in passes
    ):
        def hits(item: tuple) -> int:
            _, predicate, name = item
            return sum(1 for case in passes if predicate(case.body.get(name, _MISSING)))

        candidates.sort(key=hits, reverse=True)
        candidates.pop(0)
    if not candidates:
        return None
    parts = [expression for expression, _, _ in candidates]
    if len(parts) == 1:
        return parts[0]
    return " and ".join(f"({part})" if " or " in part else part for part in parts)


def build_prompt(slot: dict, package: dict, spec_text: str) -> str:
    """题面：问题 + 约束 + 输入/期望行为 + 条件 hint。

    优先用 `nlz tasks` 任务包里归纳好的 `hint`（输入编译器的输出）；没有时退回
    `--spec` 现场归纳，两者都没有就只按追问写。0.8B 对长题面很敏感（容易照抄
    few-shot 的字段），所以只给字段白名单、拒绝/放过用例和一行条件。
    """
    prop = slot["prop"]
    max_lines = prop.get("max_lines")
    allowed = prop.get("allowed") or prop.get("allowed_names") or []
    allowed_text = ", ".join(str(item) for item in allowed) if allowed else "（未声明）"
    behavior = behavior_for(spec_text)
    package_hint = slot.get("hint")
    hint = package_hint or (condition_hint(behavior) if behavior is not None else None)
    evidence = slot.get("evidence") or []
    lines: list[str] = ["你在给 NLZ 的片段槽写一段 Python 函数体。"]
    if behavior is not None and behavior["fields"]:
        lines.append(
            "payload 的字段（只会有这些键，禁止使用其他字段）：" + ", ".join(behavior["fields"])
        )
    else:
        lines.append("payload 是 dict。")
    lines.extend(["", f"槽位：{slot['name']}", f"问题：{slot['question']}"])
    if behavior is not None:
        if behavior["uncovered"]:
            lines.append("")
            lines.append('必须拒绝（这些请求必须 raise HTTPException(400, "消息")）：')
            for case in behavior["uncovered"]:
                lines.append(
                    f"  - {case.method} {case.path} 带 "
                    f"{json.dumps(case.body, ensure_ascii=False)} 期望 400"
                )
        else:
            lines.append("必须拒绝：没有需要片段补充的 400；片段写 return None 即可。")
        if behavior["passing"]:
            lines.append("必须放过（这些请求不能 raise）：")
            for case in behavior["passing"]:
                lines.append(
                    f"  - {case.method} {case.path} 带 "
                    f"{json.dumps(case.body, ensure_ascii=False)} 期望 {case.status}"
                )
        if behavior["covered"]:
            rules = sorted({(rule.field, rule.status) for _, rule in behavior["covered"]})
            lines.append(
                "现有规则已负责："
                + "；".join(f"{field}为空 -> {status}" for field, status in rules)
                + "（不要重复实现）"
            )
    else:
        relevant = [
            item
            for item in evidence
            if isinstance(item, dict)
            and str(item.get("text", "")).strip().startswith(("实体", "规则", "测试"))
        ]
        if relevant:
            lines.append("")
            lines.append("证据（说明书里与本次构建相关的原文，含规则/测试行）：")
            for item in relevant:
                lines.append(f"  L{item.get('line')}: {item.get('text', '')}")
    lines.append("")
    if hint:
        lines.append(
            f'需求：当 {hint} 时拒绝请求：'
            'raise HTTPException(400, "请求不合法")；其他请求必须放过。'
        )
        lines.append("条件为 true 时 raise；不要写成 if not(...) 的反面条件。")
    elif behavior is not None:
        lines.append("对比拒绝用例和放过用例的字段值：条件只在拒绝用例的组合上成立。")
    else:
        lines.append("任务包没有携带条件提示；按问题描述写，不要猜额外的规则。")
    lines.extend(
        [
            "",
            "约束：",
            f"- 最多 {max_lines if max_lines is not None else '不限'} 个非空行，缩进用 4 个空格。",
            f"- 只允许这些名字：{allowed_text}；可以写字面量、比较、布尔运算。",
            f"- 禁止 {BANNED_STRUCTS}。",
            "- payload 一定是 dict；不要写 return；不要做类型检查。",
            "",
            "只输出函数体的代码行（4 空格缩进），不要输出 def 行、不要 markdown 代码块、不要解释。",
        ]
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# ollama
# --------------------------------------------------------------------------- #


def ask(url: str, model: str, prompt: str, timeout: float) -> str:
    """POST /api/chat。messages 只有一条 user，**不传 system**。"""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": NUM_PREDICT},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url.rstrip("/") + "/api/chat",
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
        hint = "（模型不存在？先 ollama create/pull）" if error.code == 404 else ""
        raise FillerError(
            "E_MODEL", f"ollama 返回 HTTP {error.code}：{_clip(detail) or error.reason}{hint}"
        ) from None
    except TimeoutError:
        raise FillerError("E_MODEL", f"ollama 超时（>{timeout:g} 秒）：{url}") from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise FillerError("E_MODEL", f"ollama 超时（>{timeout:g} 秒）：{url}") from None
        raise FillerError("E_MODEL", f"连不上 ollama（{url}）：{error.reason}") from None
    except OSError as error:
        raise FillerError("E_MODEL", f"连不上 ollama（{url}）：{error}") from None
    text = raw.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise FillerError("E_MODEL", f"ollama 返回的不是 JSON：{_clip(text)}") from None
    if not isinstance(data, dict) or data.get("error"):
        raise FillerError("E_MODEL", f"ollama 报错：{_clip(text)}")
    message = data.get("message") or {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise FillerError("E_MODEL", f"响应没有 message.content：{_clip(text)}")
    if not content.strip():
        raise FillerError(
            "E_MODEL",
            "模型回答为空（thinking 模型若没显式传 think=false，content 只剩 reasoning）。",
        )
    return content


# --------------------------------------------------------------------------- #
# 校验 + 写盘
# --------------------------------------------------------------------------- #


def slot_request(slot: dict) -> SlotRequest:
    prop = slot["prop"]
    allowed = prop.get("allowed") or []
    return SlotRequest(
        name=slot["name"],
        question=slot["question"],
        options=(),
        default=None,
        type="fragment",
        fallback=prop.get("fallback"),
        max_lines=prop.get("max_lines"),
        allowed=tuple(str(item) for item in allowed),
    )


def validate(slot: dict, fragment: str) -> str:
    """调用引擎真实现；E_SLOT 原样抛出（不重试、不猜）。"""
    request = slot_request(slot)
    try:
        return validate_fragment(fragment, request, slot.get("line") or 0)
    except NlzError as error:
        raise FillerError("E_SLOT", f"槽位 {slot['name']!r} 没通过引擎校验：{error.message}") from None


def write_decisions(path: str | Path, decisions: dict) -> None:
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(decisions, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except OSError as error:
        raise FillerError("E_WRITE", f"写不了决策文件：{target}（{error}）") from None


def fill(slots: list[dict], package: dict, spec_text: str, url: str, model: str, timeout: float) -> dict:
    """逐槽提问 + 投影 + 引擎校验；任何一个失败都不返回（调用方因此不会写盘）。"""
    decisions: dict[str, str] = {}
    for slot in slots:
        prompt = build_prompt(slot, package, spec_text)
        answer = ask(url, model, prompt, timeout)
        extraction = constrained_extract(answer)
        fragment = extraction["fragment"]
        body = validate(slot, fragment)
        decisions[slot["name"]] = body
        rows = len([line for line in body.split("\n") if line.strip()])
        print(f"{slot['name']} → {rows} 行 → 校验 ok（投影={extraction['mode']}）")
    return decisions


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fill_fragment",
        description="片段 filler：任务包 → nlz-frag:v1 → 引擎校验 → decisions.json",
    )
    parser.add_argument("tasks", help="python -m nlz tasks <文件> 的输出（JSON；- 表示 stdin）")
    parser.add_argument("-o", "--out", required=True, help="写出的 decisions.json")
    parser.add_argument("--spec", default=None, help="原说明书（补测试行作为行为上下文；建议提供）")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"ollama 地址（默认 {DEFAULT_URL}）")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名（默认 {DEFAULT_MODEL}）")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help=f"单次请求超时秒数（默认 {DEFAULT_TIMEOUT:g}）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        package = load_tasks(args.tasks)
        spec_text = load_spec(args.spec)
        slots = fragment_slots(package)
        if not slots:
            print("ok: required 里没有片段槽（choice 槽不归本脚本管），decisions 为空")
            write_decisions(args.out, {})
            print(f"ok: 已写入 {args.out}（0 个片段槽）")
            return 0
        decisions = fill(slots, package, spec_text, args.url, args.model, args.timeout)
        write_decisions(args.out, decisions)
        print(f"ok: 已写入 {args.out}（{len(decisions)} 个片段槽）")
        return 0
    except FillerError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
