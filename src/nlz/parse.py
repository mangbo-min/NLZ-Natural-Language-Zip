"""parse()：说明书文本 → Spec。七条语句：包 / 栈 / 实体 / 槽 / 路由 / 规则 / 测试。

多实体：一个包里可以有多个实体（多资源单应用）。此时：
- 每个实体必须有 `路由 <实体> = /路径`（没有就报错，不猜路径）；
- 规则/测试要带实体限定：`规则 任务.title为空 …` / `测试 任务 POST /tasks …`。
单实体保持旧写法（不带限定），完全向后兼容。

行号一律 1-based 并保留进 Spec —— 源映射（map.json）靠它回答
「这行生成代码来自说明书哪一行」。

语言准入：一条语句只有同时满足「能解析、能生成、能报错且有测试」才算语言的一部分。
"""

from __future__ import annotations

import keyword
import math
import re
from dataclasses import dataclass

from .errors import ParseError

FIELD_TYPES = ("int", "str", "bool", "float")
METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")

QUOTE = chr(34)
BACKSLASH = chr(92)

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
FIELD_TYPE = re.compile(r"^(?:int|str|bool|float)$")
SLOT_NAME = re.compile(r"^[^\s=]+$")
WORD = r"[\w\u4e00-\u9fff]+"
# 规则只认「字段为空 -> 4xx "消息"」；可带实体限定 `实体.字段为空`
RULE = re.compile(
    r"^(?:(?P<entity>" + WORD + r")\.)?(?P<field>\S+?)为空\s*->\s*"
    r'(?P<status>4\d\d)\s*"(?P<message>[^"]*)"$'
)
# 测试：[实体] METHOD /path [带 k=v] 期望 状态码
CASE = re.compile(
    r"^(?:(?P<entity>" + WORD + r")\s+)?(?P<method>GET|POST|PATCH|PUT|DELETE)\s+"
    r"(?P<path>/\S*)(?:\s+带\s+(?P<body>.+?))?\s+期望\s+(?P<status>[245]\d\d)$"
)
# 路由：路由 <实体> = /路径
ROUTE = re.compile(r"^(?P<entity>" + WORD + r")\s*=\s*(?P<path>/\S*)$")
# 宏引用：用 <名字>@<版本>，例如 用 crud-fa@1
MACRO = re.compile(r"^(?P<name>[A-Za-z0-9_.-]+)@(?P<version>\d+)$")


def _is_identifier(name: str) -> bool:
    """Python 标识符（允许中文，因为生成的是 Python 标识符）；关键字不行。"""
    return bool(name) and name.isidentifier() and not keyword.iskeyword(name)


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    default: object | None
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
    entity: str = ""


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    body: dict
    status: int
    line: int
    entity: str = ""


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
    routes: dict  # 实体名 → 路由前缀（`路由 实体 = /路径`）
    route_lines: dict  # 实体名 → 那一行
    source: str
    lines: dict  # 行号 → 原文，给 explain 用
    macro: str | None = None  # 显式引用的宏名（`用 <名字>@<版本>`）
    macro_version: int | None = None
    macro_line: int = 0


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
        if char == QUOTE:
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
    if len(value) >= 2 and value[0] == value[-1] == QUOTE:
        return value[1:-1]
    return value


def _literal(value: str):
    """测试请求体里的值：引号→str，true/false→bool，数字→int/float。"""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == QUOTE:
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


# pydantic v2 会把这些名字当模型方法/配置，字段叫这些名字要么直接报错、要么静默失效。
_PYDANTIC_RESERVED = frozenset(
    {
        "model_config",
        "model_fields",
        "model_dump",
        "model_dump_json",
        "model_json_schema",
        "model_validate",
        "model_validate_json",
        "model_copy",
        "model_post_init",
        "model_rebuild",
        "model_extra",
        "model_fields_set",
        "model_computed_fields",
    }
)


def _default_literal(raw: str, field_type: str, line: int, source: str):
    """字段默认值 → 带类型的 Python 值。文字就是数据，绝不允许它变成代码。"""
    text = raw.strip()
    if not text:
        raise ParseError(line, "字段默认值是空的：不想要默认值就别写 =", source)
    quoted = len(text) >= 2 and text[0] == text[-1] == QUOTE
    inner = text[1:-1] if quoted else text
    if field_type == "str":
        return inner
    if quoted:
        raise ParseError(line, f"{field_type} 字段的默认值不要加引号：{text!r}", source)
    lowered = text.lower()
    if field_type == "bool":
        if lowered in ("true", "false"):
            return lowered == "true"
        raise ParseError(line, f"bool 字段的默认值只认 true/false，拿到 {text!r}", source)
    if field_type == "int":
        try:
            return int(text)
        except ValueError:
            raise ParseError(line, f"int 字段的默认值必须是整数，拿到 {text!r}", source) from None
    if field_type == "float":
        try:
            value = float(text)
        except ValueError:
            raise ParseError(line, f"float 字段的默认值必须是数字，拿到 {text!r}", source) from None
        if not math.isfinite(value):
            raise ParseError(line, f"float 默认值必须是有限数，拿到 {text!r}", source)
        return value
    raise ParseError(line, f"不认识的字段类型：{field_type!r}", source)


def _parse_entity(rest: str, line: int, source: str) -> Entity:
    if ":" not in rest:
        raise ParseError(line, "实体 缺少冒号，应写成 实体 名字: 字段:类型[, ...]", source)
    name, body = rest.split(":", 1)
    name = name.strip()
    if not _is_identifier(name):
        raise ParseError(line, f"实体名不合法：{name!r}（只用字母/数字/下划线或中文，且不以数字开头）", source)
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
        if field_name.startswith("_"):
            # pydantic 把 `_x` 当私有属性：build 全绿，但这一列永远存不进去。
            raise ParseError(
                line,
                f"字段名不能以下划线开头：{field_name!r}（会被 pydantic 当私有属性，数据存不进去）",
                source,
            )
        if field_name in _PYDANTIC_RESERVED:
            raise ParseError(
                line,
                f"字段名 {field_name!r} 与 pydantic 的模型成员重名，换一个名字",
                source,
            )
        default = None
        if "=" in rest_type:
            rest_type, _, raw_default = rest_type.partition("=")
            default = raw_default
        field_type = rest_type.strip()
        if not FIELD_TYPE.match(field_type):
            raise ParseError(
                line,
                f"字段 {field_name!r} 的类型只认 int/str/bool/float，拿到 {field_type!r}",
                source,
            )
        if default is not None:
            default = _default_literal(default, field_type, line, source)
        if any(existing.name == field_name for existing in fields):
            raise ParseError(line, f"字段 {field_name!r} 重复", source)
        fields.append(Field(field_name, field_type, default, line))
    if not fields:
        raise ParseError(line, "实体至少要有一个字段", source)
    if not any(field.name != "id" for field in fields):
        # 只有 id 的实体：模板会把 id 当自增主键并排除出可写字段，剩下的入参模型是空类，
        # 生成出来必然 IndentationError。在说明书这一层就拒掉，别让用户等一次门禁。
        raise ParseError(
            line,
            "实体至少要有一个 id 以外的字段（id 由模板自动补成自增主键，不算业务字段）",
            source,
        )
    return Entity(name, tuple(fields), line)


def _parse_case(rest: str, line: int, source: str) -> Case:
    match = CASE.match(rest)
    if not match:
        raise ParseError(
            line,
            "测试 写法：[实体] POST /路径 带 字段=值 期望 201"
            '（"带" 可省；多实体时必须带实体名）',
            source,
        )
    _check_code_safe(match.group("path"), "测试路径", line, source)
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
    return Case(
        method=match.group("method"),
        path=match.group("path"),
        body=body,
        status=int(match.group("status")),
        line=line,
        entity=match.group("entity") or "",
    )


def _entity_of(kind: str, qualified: str, entities: tuple[Entity, ...], line: int, source: str) -> Entity:
    """把「规则/测试」挂到实体上：单实体可省略，多实体必须写。"""
    if not entities:
        raise ParseError(line, "没有 实体 就不能写 规则/测试", source)
    if len(entities) == 1:
        entity = entities[0]
        if qualified and qualified != entity.name:
            raise ParseError(
                line,
                f"{kind} 写的实体 {qualified!r} 不存在（只有实体 {entity.name!r}）",
                source,
            )
        return entity
    if not qualified:
        raise ParseError(
            line,
            f"多实体时 {kind} 必须带实体名，例如 {kind} {entities[0].name}.字段 …"
            if kind == "规则"
            else f"多实体时 {kind} 必须带实体名，例如 {kind} {entities[0].name} POST /路径 …",
            source,
        )
    for entity in entities:
        if entity.name == qualified:
            return entity
    raise ParseError(
        line,
        f"{kind} 写的实体 {qualified!r} 不存在（实体有：{', '.join(e.name for e in entities)}）",
        source,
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


def _check_against_entity(spec: Spec) -> None:
    if not spec.entities:
        if spec.rules or spec.tests:
            line = spec.rules[0].line if spec.rules else spec.tests[0].line
            raise ParseError(line, "没有 实体 就不能写 规则/测试", spec.source)
        return
    for rule in spec.rules:
        entity = _entity_of("规则", rule.entity, spec.entities, rule.line, spec.source)
        fields = {field.name: field for field in entity.fields}
        field = fields.get(rule.field)
        if field is None:
            raise ParseError(
                rule.line,
                f"规则引用了实体 {entity.name!r} 里不存在的字段 {rule.field!r}"
                f"（该实体有：{', '.join(fields)}）",
                spec.source,
            )
        if field.type != "str":
            raise ParseError(
                rule.line,
                f"规则只支持 str 字段的「为空」判断，{rule.field!r} 是 {field.type}",
                spec.source,
            )
    for case in spec.tests:
        entity = _entity_of("测试", case.entity, spec.entities, case.line, spec.source)
        fields = {field.name: field for field in entity.fields}
        for key, value in case.body.items():
            field = fields.get(key)
            if field is None:
                raise ParseError(
                    case.line,
                    f"测试引用了实体 {entity.name!r} 里不存在的字段 {key!r}"
                    f"（该实体有：{', '.join(fields)}）",
                    spec.source,
                )
            if not _type_matches(field.type, value):
                raise ParseError(
                    case.line,
                    f"测试里 {key}={value!r} 与字段类型 {field.type} 不符",
                    spec.source,
                )
        # 期望 2xx 的有体请求：必填字段必须都在请求体里，否则 pydantic 先 422，
        # 用例永远不可能过——在说明书写错的那一行就报出来，不要拖到门禁。
        if case.status < 300 and case.method in ("POST", "PATCH", "PUT"):
            required = [
                field.name for field in entity.fields if field.name != "id" and field.default is None
            ]
            missing = [name for name in required if name not in case.body]
            if missing:
                raise ParseError(
                    case.line,
                    f"测试期望 {case.status}，但请求体缺必填字段 {', '.join(missing)}"
                    f"（这些字段没有默认值，不写会被 pydantic 拒成 422，用例不可能过）",
                    spec.source,
                )


def _reconcile(spec: Spec) -> None:
    """规则只写校验，测试只写用例；每条规则必须有一条同实体的测试兜住。"""
    for rule in spec.rules:
        entity = _entity_of("规则", rule.entity, spec.entities, rule.line, spec.source)
        covered = any(
            _entity_of("测试", case.entity, spec.entities, case.line, spec.source) == entity
            and case.status == rule.status
            and rule.field in case.body
            for case in spec.tests
        )
        if not covered:
            raise ParseError(
                rule.line,
                f'规则「{rule.field}为空 -> {rule.status}」在实体 {entity.name!r} 上没有对应的测试。'
                f'补一条：测试 {entity.name} POST <路径> 带 {rule.field}="" 期望 {rule.status}',
                spec.source,
            )


def _check_code_safe(value: str, what: str, line: int, source: str) -> None:
    """路由/测试路径会被原样拼进生成代码的字符串字面量：引号、反斜杠、控制字符直接拒。

    词法上不提供转义，所以「路径里想要一个引号」这种需求本来也表达不出来；
    与其让它到 compile 门禁才炸，不如在写错的那一行说清楚。
    """
    bad = [ch for ch in value if ch in '"\\' or ord(ch) < 32 or ord(ch) == 127]
    if bad:
        raise ParseError(
            line,
            f"{what}不能含双引号、反斜杠或控制字符（会被拼进生成代码）：{value!r}",
            source,
        )


def _check_routes(spec: Spec) -> None:
    if not spec.routes:
        if len(spec.entities) > 1:
            raise ParseError(
                spec.entities[0].line,
                "多实体必须给每个实体写路由：路由 <实体> = /路径",
                spec.source,
            )
        return
    known = {entity.name for entity in spec.entities}
    seen_paths: dict = {}
    for name, path in spec.routes.items():
        if path in seen_paths:
            raise ParseError(
                spec.route_lines.get(name, 1),
                f"路由路径 {path!r} 被 {seen_paths[path]!r} 和 {name!r} 同时使用",
                spec.source,
            )
        seen_paths[path] = name
        if name not in known:
            raise ParseError(
                spec.route_lines.get(name, 1),
                f"路由 指向的实体 {name!r} 不存在（实体有：{', '.join(known)}）",
                spec.source,
            )
        if path in ("/", "") or not path.startswith("/") or path.endswith("/"):
            raise ParseError(
                spec.route_lines.get(name, 1),
                f"路由 {name!r} 的路径不合法：{path!r}（要以 / 开头、且不以 / 结尾）",
                spec.source,
            )
        _check_code_safe(path, "路由路径", spec.route_lines.get(name, 1), spec.source)
    if len(spec.entities) > 1:
        missing = [entity for entity in spec.entities if entity.name not in spec.routes]
        if missing:
            raise ParseError(
                missing[0].line,
                f"这些实体没有写路由：{', '.join(entity.name for entity in missing)}（多实体必须每个都写）",
                spec.source,
            )


def parse(text: str, source: str = "<text>") -> Spec:
    """说明书文本 → Spec。任何语法/语义问题都报 行号，不静默忽略。"""
    # 有些编辑器会把 BOM 写进文件；它不是语句的一部分，行号也不能因此平移。
    if text.startswith("\ufeff"):
        text = text[1:]
    package: str | None = None
    package_line = 0
    stack: str | None = None
    stack_line = 0
    entities: list[Entity] = []
    rules: list[Rule] = []
    tests: list[Case] = []
    slots: dict = {}
    slot_lines: dict = {}
    routes: dict = {}
    route_lines: dict = {}
    macro: str | None = None
    macro_version: int | None = None
    macro_line = 0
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
                raise ParseError(number, f"栈 要写成 lang/framework[/db]，拿到 {rest!r}", source)
            stack, stack_line = rest, number
        elif head == "实体":
            entity = _parse_entity(rest, number, source)
            if any(existing.name == entity.name for existing in entities):
                raise ParseError(number, f"实体 {entity.name!r} 重复", source)
            entities.append(entity)
        elif head == "用":
            match = MACRO.match(rest)
            if not match:
                raise ParseError(number, "用 的写法：用 <宏名>@<版本>，例如 用 crud-fa@1", source)
            if macro is not None:
                raise ParseError(number, "用 只能写一次", source)
            macro = match.group("name")
            macro_version = int(match.group("version"))
            macro_line = number
        elif head == "路由":
            match = ROUTE.match(rest)
            if not match:
                raise ParseError(number, "路由 写法：路由 <实体> = /路径", source)
            name = match.group("entity")
            path = match.group("path")
            if name in routes:
                raise ParseError(number, f"实体 {name!r} 的路由写了两次", source)
            routes[name] = path
            route_lines[name] = number
        elif head == "槽":
            name, separated, value = rest.partition("=")
            name = name.strip()
            if not separated or not name:
                raise ParseError(number, "槽 写法：槽 名字 = 值，或 槽 名字 = ?", source)
            if not SLOT_NAME.match(name) or '"' in name or "'" in name:
                # `槽 "a=b" = 1` 会在第一个 = 处切分，切出名字 `"a`；带引号的名字一律拒。
                raise ParseError(number, f"槽位名不合法：{name!r}（不能含空格、=、引号）", source)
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
                    '规则 只支持：规则 [实体.]<字段>为空 -> 4xx "消息"（别的条件形式未实现）',
                    source,
                )
            rules.append(
                Rule(
                    field=match.group("field"),
                    status=int(match.group("status")),
                    message=match.group("message"),
                    line=number,
                    entity=match.group("entity") or "",
                )
            )
        elif head == "测试":
            tests.append(_parse_case(rest, number, source))
        else:
            raise ParseError(
                number, f"未知语句 {head!r}（只认 包/栈/实体/路由/槽/规则/测试/用）", source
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
        routes=routes,
        route_lines=route_lines,
        macro=macro,
        macro_version=macro_version,
        macro_line=macro_line,
        source=source,
        lines=lines,
    )
    _check_routes(spec)
    _check_against_entity(spec)
    _reconcile(spec)
    return spec
