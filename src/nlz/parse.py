"""parse()：说明书文本 → Spec。六条语句：包 / 栈 / 实体 / 槽 / 规则 / 测试。

行号一律 1-based 并保留进 Spec —— 源映射（map.json）靠它回答
「这行生成代码来自说明书哪一行」。没有行号的 Spec 是不可追溯的。

语言准入：一条语句只有同时满足「能解析、能生成、能报错且有测试」才算语言的一部分。
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass

from .errors import ParseError

FIELD_TYPES = ("int", "str", "bool", "float")
METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")

# 用 chr() 定义引号/反斜杠，避免在源码里和转义打架。
QUOTE = chr(34)
BACKSLASH = chr(92)

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
FIELD_TYPE = re.compile(r"^(?:int|str|bool|float)$")
SLOT_NAME = re.compile(r"^[^\s=]+$")


def _is_identifier(name: str) -> bool:
    """Python 标识符（允许中文，因为生成的是 Python 标识符）；关键字不行。"""
    return bool(name) and name.isidentifier() and not keyword.iskeyword(name)
# 规则只认「字段为空 -> 4xx "消息"」这一种条件；别的写法直接报错，不假装支持。
RULE = re.compile(
    r'^(?P<field>\S+?)为空\s*->\s*(?P<status>4\d\d)\s*"(?P<message>[^"]*)"$'
)
CASE = re.compile(
    r"^(?P<method>GET|POST|PATCH|PUT|DELETE)\s+(?P<path>/\S*)"
    r"(?:\s+带\s+(?P<body>.+?))?\s+期望\s+(?P<status>[245]\d\d)$"
)


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    default: str | None
    line: int


@dataclass(frozen=True)
class Entity:
    name: str
    fields: tuple[Field, ...]
    line: int


@dataclass(frozen=True)
class Rule:
    field: str
    status: int
    message: str
    line: int


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    body: dict
    status: int
    line: int


@dataclass(frozen=True)
class Spec:
    package: str
    package_line: int
    stack: str
    stack_line: int
    entities: tuple[Entity, ...]
    rules: tuple[Rule, ...]
    tests: tuple[Case, ...]
    slots: dict  # 名字 → 值 | None（None 表示 ? 委托）
    slot_lines: dict  # 名字 → 说明书写它的那一行
    source: str
    lines: dict  # 行号 → 原文，给 explain 用


def strip_comment(raw: str) -> str:
    """去掉引号外的 # 注释；引号里的 # 保留（消息和默认值里常有）。"""
    out: list[str] = []
    quoted = False
    escaped = False
    for char in raw:
        if escaped:
            out.append(char)
            escaped = False
            continue
        if quoted and char == BACKSLASH:
            out.append(char)
            escaped = True
            continue
        if char == QUOTE:
            quoted = not quoted
            out.append(char)
            continue
        if char == "#" and not quoted:
            break
        out.append(char)
    return "".join(out)


def _split_top(text: str, separator: str) -> list[str]:
    """按分隔符切分，但引号里的分隔符不切。"""
    pieces: list[str] = []
    buf: list[str] = []
    quoted = False
    for char in text:
        if char == '"':
            quoted = not quoted
            buf.append(char)
            continue
        if char == separator and not quoted:
            pieces.append("".join(buf))
            buf = []
            continue
        buf.append(char)
    pieces.append("".join(buf))
    return [piece.strip() for piece in pieces]


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _literal(value: str):
    """测试请求体里的值：引号→str，true/false→bool，数字→int/float。"""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


def _parse_entity(rest: str, line: int, source: str) -> Entity:
    if ":" not in rest:
        raise ParseError(line, "实体 缺少冒号，应写成 实体 名字: 字段:类型[, ...]", source)
    name, body = rest.split(":", 1)
    name = name.strip()
    if not _is_identifier(name):
        raise ParseError(line, f"实体名不合法：{name!r}（只用字母/数字/下划线，且不以数字开头）", source)
    fields: list[Field] = []
    for piece in _split_top(body, ","):
        if not piece:
            continue
        field_name, separated, rest_type = piece.partition(":")
        field_name = field_name.strip()
        if not separated:
            raise ParseError(line, f"字段 {field_name!r} 缺少类型，应写成 名字:类型", source)
        if not _is_identifier(field_name):
            raise ParseError(line, f"字段名不合法：{field_name!r}", source)
        default = None
        if "=" in rest_type:
            rest_type, _, raw_default = rest_type.partition("=")
            default = _unquote(raw_default)
        field_type = rest_type.strip()
        if not FIELD_TYPE.match(field_type):
            raise ParseError(
                line,
                f"字段 {field_name!r} 的类型只认 int/str/bool/float，拿到 {field_type!r}",
                source,
            )
        if any(existing.name == field_name for existing in fields):
            raise ParseError(line, f"字段 {field_name!r} 重复", source)
        fields.append(Field(field_name, field_type, default, line))
    if not fields:
        raise ParseError(line, "实体至少要有一个字段", source)
    return Entity(name, tuple(fields), line)


def _parse_case(rest: str, line: int, source: str) -> Case:
    match = CASE.match(rest)
    if not match:
        raise ParseError(
            line,
            '测试 写法：测试 POST /路径 带 字段=值 期望 201（"带" 可省；状态码 2xx/4xx/5xx）',
            source,
        )
    body: dict = {}
    raw_body = match.group("body")
    if raw_body:
        for piece in _split_top(raw_body, ","):
            if not piece:
                continue
            key, separated, value = piece.partition("=")
            key = key.strip()
            if not separated:
                raise ParseError(line, f"请求体要写成 字段=值，拿到 {piece!r}", source)
            if not _is_identifier(key):
                raise ParseError(line, f"请求体字段名不合法：{key!r}", source)
            if key in body:
                raise ParseError(line, f"请求体字段 {key!r} 重复", source)
            body[key] = _literal(value)
    return Case(match.group("method"), match.group("path"), body, int(match.group("status")), line)


def _check_against_entity(spec: Spec) -> None:
    if not spec.entities:
        if spec.rules or spec.tests:
            line = (spec.rules[0].line if spec.rules else spec.tests[0].line)
            raise ParseError(line, "没有 实体 就不能写 规则/测试", spec.source)
        return
    entity = spec.entities[0]
    fields = {field.name: field for field in entity.fields}
    for rule in spec.rules:
        field = fields.get(rule.field)
        if field is None:
            raise ParseError(
                rule.line,
                f"规则引用了不存在的字段 {rule.field!r}（实体有：{', '.join(fields)}）",
                spec.source,
            )
        if field.type != "str":
            raise ParseError(
                rule.line, f"规则只支持 str 字段的「为空」判断，{rule.field!r} 是 {field.type}", spec.source
            )
    for case in spec.tests:
        for key, value in case.body.items():
            field = fields.get(key)
            if field is None:
                raise ParseError(
                    case.line,
                    f"测试引用了不存在的字段 {key!r}（实体有：{', '.join(fields)}）",
                    spec.source,
                )
            if not _type_matches(field.type, value):
                raise ParseError(
                    case.line,
                    f"测试里 {key}={value!r} 与字段类型 {field.type} 不符",
                    spec.source,
                )


def _type_matches(field_type: str, value) -> bool:
    if field_type == "str":
        return isinstance(value, str)
    if field_type == "bool":
        return isinstance(value, bool)
    if field_type == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def _reconcile(spec: Spec) -> None:
    """规则只写校验，测试只写用例；一条规则必须有一条测试兜住，否则报错。

    同一件事写两处必然漂移；对账是自动发现漂移，比靠人记得同步可靠。
    """
    for rule in spec.rules:
        covered = any(
            case.status == rule.status and rule.field in case.body for case in spec.tests
        )
        if not covered:
            raise ParseError(
                rule.line,
                f'规则「{rule.field}为空 -> {rule.status}」没有对应的测试。'
                f'补一条：测试 POST <路径> 带 {rule.field}="" 期望 {rule.status}',
                spec.source,
            )


def parse(text: str, source: str = "<text>") -> Spec:
    """说明书文本 → Spec。任何语法/语义问题都报 行号，不静默忽略。"""
    package: str | None = None
    package_line = 0
    stack: str | None = None
    stack_line = 0
    entities: list[Entity] = []
    rules: list[Rule] = []
    tests: list[Case] = []
    slots: dict = {}
    slot_lines: dict = {}
    lines: dict = {}

    for number, raw in enumerate(text.splitlines(), start=1):
        lines[number] = raw
        content = strip_comment(raw).strip()
        if not content:
            continue
        head, _, rest = content.partition(" ")
        head = head.strip()
        rest = rest.strip()

        if head == "包":
            if package is not None:
                raise ParseError(number, "包 只能写一次", source)
            if not rest or " " in rest:
                raise ParseError(number, "包 后面只能跟一个名字", source)
            if not _is_identifier(rest):
                raise ParseError(number, f"包名不合法：{rest!r}", source)
            package, package_line = rest, number
        elif head == "栈":
            if stack is not None:
                raise ParseError(number, "栈 只能写一次", source)
            if not rest or " " in rest:
                raise ParseError(number, "栈 后面只能跟一个 lang/framework/db 形式的名字", source)
            if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+", rest):
                raise ParseError(
                    number, f"栈 要写成 lang/framework[/db]，拿到 {rest!r}", source
                )
            stack, stack_line = rest, number
        elif head == "实体":
            if entities:
                raise ParseError(number, "只支持一个实体（多实体未实现）", source)
            entities.append(_parse_entity(rest, number, source))
        elif head == "槽":
            name, separated, value = rest.partition("=")
            name = name.strip()
            if not separated or not name:
                raise ParseError(number, "槽 写法：槽 名字 = 值，或 槽 名字 = ?", source)
            if not SLOT_NAME.match(name):
                raise ParseError(number, f"槽位名不合法：{name!r}", source)
            if name in slots:
                raise ParseError(number, f"槽位 {name!r} 重复", source)
            raw_value = value.strip()
            if not raw_value:
                raise ParseError(number, "槽 的值不能为空（要交给 filler 就写 ?）", source)
            slots[name] = None if raw_value == "?" else _unquote(raw_value)
            slot_lines[name] = number
        elif head == "规则":
            match = RULE.match(rest)
            if not match:
                raise ParseError(
                    number,
                    '规则 只支持：规则 <字段>为空 -> 4xx "消息"（别的条件形式未实现）',
                    source,
                )
            rules.append(
                Rule(
                    match.group("field"),
                    int(match.group("status")),
                    match.group("message"),
                    number,
                )
            )
        elif head == "测试":
            tests.append(_parse_case(rest, number, source))
        else:
            raise ParseError(
                number, f"未知语句 {head!r}（只认 包/栈/实体/槽/规则/测试）", source
            )

    if package is None:
        raise ParseError(1, "缺少 包 语句", source)
    if stack is None:
        raise ParseError(1, "缺少 栈 语句", source)

    spec = Spec(
        package=package,
        package_line=package_line,
        stack=stack,
        stack_line=stack_line,
        entities=tuple(entities),
        rules=tuple(rules),
        tests=tuple(tests),
        slots=slots,
        slot_lines=slot_lines,
        source=source,
        lines=lines,
    )
    _check_against_entity(spec)
    _reconcile(spec)
    return spec
