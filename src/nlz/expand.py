"""expand()：模板 + Spec（+ 槽位决策）→ 生成文件，并**逐行记录来源**。

两条不变量：
1. 纯替换 —— 不读时间、随机数、环境变量，同输入逐字节同输出；
2. 每一行生成代码都有一条来源（模板行 + 说明书行 + 槽位决策），由 write() 落成 map.json。
   这就是 0007 欠的第一笔账：可追溯不是事后补的，是渲染时就带着的。
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import textwrap
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from .errors import NlzError
from .parse import Entity, Field, Spec
from .slots import requests_for, resolve as resolve_decisions

# 栈 → 模板目录。一个语言一套模板，不做注册表、不做多模板选择。
STACKS = {
    "py/fastapi/sqlite": "py-fastapi",
    "ts/canvas": "ts-canvas",
    # 以下为并行开发中的新栈（模板目录由子代理产出，主代理验收）
    "py/flask/sqlite": "py-flask",
    "node/http/sqlite": "node-http",
    "ts/node": "ts-node",
    "rust/std": "rust-std",
    # 第二批（Go/Java/.NET/C/C++，工具链装在 D:/tools）
    "go/net-http": "go-nethttp",
    "java/httpserver": "java-httpserver",
    "dotnet/http": "dotnet-http",
    "c/socket": "c-socket",
    "cpp/socket": "cpp-socket",
    # 共享库 / DLL 目标（导出 handle，由宿主加载）
    "c/dll": "c-dll",
    "cpp/dll": "cpp-dll",
    "dotnet/classlib": "dotnet-classlib",
}
PY_TYPES = {"int": "int", "str": "str", "bool": "bool", "float": "float"}
DEFAULT_LITERALS = {"true": "True", "false": "False"}
SAMPLE_FALLBACK = {"int": "1", "float": "1.0", "bool": "True", "str": '""'}

# 块里允许出现的占位符。出现别的直接报错，不静默留空。
BLOCK_ALLOWED = {
    # type/default/sample/body 是 Python 字面量（py 栈模板用）；
    # kind/default_json/sample_json/body_json 是语言中立的原始值和 JSON，供其它语言栈用。
    "fields": ("name", "type", "kind", "default", "default_json", "default_value_json", "sample", "sample_json"),
    "rules": ("field", "status", "message", "message_json", "expr"),
    "tests": ("func", "call", "method", "path", "status", "body", "body_json", "kwargs"),
    # 多实体：每个实体一套模型/表/路由/测试，块内可以再嵌 fields/rules/tests
    "entities": (
        "ident",
        "name",
        "route",
        "route_json",
        "table",
        "missing_message",
        "missing_message_json",
        "fields_list",
    ),
}

GENERATED_TEMPLATE = "(generated)"

QUOTE = chr(34)
BACKSLASH = chr(92)


@dataclass(frozen=True)
class LineProv:
    tpl: str
    tpl_line: int
    nlz: int | None
    slot: dict | None = None


@dataclass(frozen=True)
class RenderedFile:
    text: str
    prov: tuple[LineProv, ...]


@dataclass(frozen=True)
class Expanded:
    files: dict  # 相对路径 → RenderedFile（含 manifest.json）
    context: dict
    slots: dict  # 实际生效的槽位值
    gates: list | None
    build_outputs: tuple[str, ...] = ()  # 门禁会生成的编译产物（glob），不参与逐行溯源


# --------------------------------------------------------------------------- #
# 模板 → token 流
# --------------------------------------------------------------------------- #


@dataclass
class _Tok:
    kind: str  # text | scalar | block | fragment
    text: str = ""
    name: str = ""
    line: int = 0
    indent_text: str = ""  # 片段占位符独占一行时，行首的缩进
    children: list = dc_field(default_factory=list)


_PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _parse_template(text: str) -> list[_Tok]:
    root: list[_Tok] = []
    stack: list[list[_Tok]] = [root]
    open_names: list[str] = []
    position = 0
    for match in _PLACEHOLDER.finditer(text):
        if match.start() > position:
            stack[-1].append(_Tok("text", text=text[position : match.start()], line=_line_of(text, position)))
        raw = match.group(1).strip()
        line = _line_of(text, match.start())
        if raw.startswith("#"):
            name = raw[1:].strip()
            if name not in BLOCK_ALLOWED:
                raise NlzError("E_SLOT", f"模板第 {line} 行有未知的块 {{{{#{name}}}}}")
            block = _Tok("block", name=name, line=line)
            stack[-1].append(block)
            stack.append(block.children)
            open_names.append(name)
        elif raw.startswith("片段:"):
            name = raw[3:].strip()
            if not name:
                raise NlzError("E_SLOT", f"模板第 {line} 行的片段占位符没有名字")
            line_start = text.rfind("\n", 0, match.start()) + 1
            indent = text[line_start:match.start()]
            line_end = text.find("\n", match.end())
            tail = text[match.end(): line_end if line_end != -1 else len(text)]
            if indent.strip() or tail.strip():
                raise NlzError(
                    "E_SLOT",
                    f"模板第 {line} 行的 {{{{片段:{name}}}}} 必须独占一行（前面只能有缩进）",
                )
            stack[-1].append(_Tok("fragment", name=name, line=line, indent_text=indent))
        elif raw.startswith("/"):
            name = raw[1:].strip()
            if not open_names or open_names[-1] != name:
                raise NlzError("E_SLOT", f"模板第 {line} 行的 {{{{/{name}}}}} 没有对应的开始标记")
            stack.pop()
            open_names.pop()
        else:
            if not raw:
                raise NlzError("E_SLOT", f"模板第 {line} 行有空占位符 {{{{}}}}")
            stack[-1].append(_Tok("scalar", name=raw, line=line))
        position = match.end()
    if position < len(text):
        stack[-1].append(_Tok("text", text=text[position:], line=_line_of(text, position)))
    if open_names:
        raise NlzError("E_SLOT", f"模板里有没闭合的块：{{{{#{open_names[-1]}}}}}")
    return root


# --------------------------------------------------------------------------- #
# 渲染：输出「带来源的行」
# --------------------------------------------------------------------------- #


@dataclass
class _Emit:
    text: str = ""
    newline: bool = False
    tpl_line: int = 0
    nlz: int | None = None
    slot: dict | None = None


def _emit_text(text: str, start_line: int, nlz: int | None, slot: dict | None, emits: list[_Emit]) -> None:
    line = start_line
    pieces = text.split("\n")
    for index, piece in enumerate(pieces):
        if piece:
            emits.append(_Emit(text=piece, tpl_line=line, nlz=nlz, slot=slot))
        if index < len(pieces) - 1:
            emits.append(_Emit(newline=True, tpl_line=line, nlz=nlz, slot=slot))
            line += 1


def _lookup(name: str, tpl_line: int, context: dict, item: dict | None, item_nlz: int | None) -> tuple:
    if item is not None and name in item:
        # 行内某个 token 可以声明自己的来源（例如路由来自 槽/路由 语句，而不是实体行）
        nlz = item.get("_nlz_" + name, item_nlz)
        slot = item.get("_slot_" + name)
        return str(item[name]), nlz, slot
    scalars = context["scalars"]
    if name in scalars:
        meta = context["scalar_meta"].get(name) or {}
        slot_name = meta.get("slot")
        slot = {slot_name: str(scalars[name])} if slot_name else None
        return str(scalars[name]), meta.get("nlz"), slot
    raise NlzError("E_SLOT", f"模板第 {tpl_line} 行有不认识的占位符 {{{{{name}}}}}")


def _render_tokens(
    tokens: list[_Tok], context: dict, emits: list[_Emit], item: dict | None, item_nlz: int | None
) -> None:
    for tok in tokens:
        if tok.kind == "text":
            _emit_text(tok.text, tok.line, item_nlz, None, emits)
        elif tok.kind == "scalar":
            value, nlz, slot = _lookup(tok.name, tok.line, context, item, item_nlz)
            _emit_text(value, tok.line, nlz, slot, emits)
        elif tok.kind == "fragment":
            fragment = (context.get("fragments") or {}).get(tok.name)
            if fragment is None:
                raise NlzError(
                    "E_SLOT",
                    f"模板第 {tok.line} 行要片段 {tok.name!r}，但 meta.json 没声明这个片段槽",
                )
            rows = fragment["text"].split("\n")
            for index, piece in enumerate(rows):
                if index and tok.indent_text:
                    emits.append(
                        _Emit(
                            text=tok.indent_text,
                            tpl_line=tok.line,
                            nlz=fragment["nlz"],
                            slot=fragment["slot"],
                        )
                    )
                if piece:
                    emits.append(
                        _Emit(
                            text=piece,
                            tpl_line=tok.line,
                            nlz=fragment["nlz"],
                            slot=fragment["slot"],
                        )
                    )
                if index < len(rows) - 1:
                    emits.append(
                        _Emit(
                            newline=True,
                            tpl_line=tok.line,
                            nlz=fragment["nlz"],
                            slot=fragment["slot"],
                        )
                    )
        else:
            allowed = BLOCK_ALLOWED[tok.name]
            for child in tok.children:
                if child.kind == "scalar" and child.name not in allowed:
                    raise NlzError(
                        "E_SLOT",
                        "模板第 %d 行的块 {{#%s}} 里出现了未声明的占位符 {{%s}}"
                        % (child.line, tok.name, child.name),
                    )
            bucket = item.get(tok.name) if item is not None else None
            if not isinstance(bucket, list):
                bucket = context.get(tok.name) or []
            for entry in bucket:
                _render_tokens(tok.children, context, emits, entry, entry.get("_nlz"))


def _group(
    emits: list[_Emit], tpl_name: str, default_nlz: int | None = None
) -> tuple[str, tuple[LineProv, ...]]:
    parts: list[str] = []
    provs: list[LineProv] = []
    line_tpl = 0
    line_nlz: int | None = None
    line_slot: dict | None = None
    pending = False
    for emit in emits:
        if emit.newline:
            parts.append("\n")
            # 空行没有文本 emission，来源取「换行本身」带的 nlz（块内是条目行，块外是栈）
            provs.append(
                LineProv(
                    tpl_name,
                    line_tpl or emit.tpl_line,
                    line_nlz if line_nlz is not None else (emit.nlz if emit.nlz is not None else default_nlz),
                    line_slot,
                )
            )
            line_tpl = 0
            line_nlz = None
            line_slot = None
            pending = False
            continue
        parts.append(emit.text)
        pending = True
        if not line_tpl:
            line_tpl = emit.tpl_line
        if line_nlz is None and emit.nlz is not None:
            line_nlz = emit.nlz
        if emit.slot:
            line_slot = dict(line_slot or {}, **emit.slot)
            if emit.nlz is not None:
                line_nlz = emit.nlz
    if pending:
        parts.append("\n")
        provs.append(LineProv(tpl_name, line_tpl, line_nlz, line_slot))
    return "".join(parts), tuple(provs)


def render_text(text: str, tpl_name: str, context: dict) -> RenderedFile:
    emits: list[_Emit] = []
    _render_tokens(_parse_template(text), context, emits, None, None)
    default_nlz = (context.get("scalar_meta") or {}).get("栈", {}).get("nlz")
    rendered, prov = _group(emits, tpl_name, default_nlz)
    return RenderedFile(rendered, prov)


# --------------------------------------------------------------------------- #
# 上下文：模板能看见什么
# --------------------------------------------------------------------------- #


def _default_expr(field: Field) -> str | None:
    """默认值 → 字面量。parse 已经按类型校验过，这里只负责转义，绝不原样拼代码。"""
    if field.default is None:
        return None
    return _py_literal(field.default)


def _str_literal(value: str) -> str:
    """嵌进生成代码双引号字面量的文本：只转义反斜杠（模板决定用不用双引号）。

    规则消息是自由文本，用户完全可能写 `C:\\temp` 或单独的 `\\`。原样拼进去会让
    `raise HTTPException(400, "...")` 变成语法错——这是「说明书合法、产物编译不过」，
    属于必须在展开层转义、而不是拿去问门禁的错。
    """
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _py_literal(value: object) -> str:
    """说明书里的值 → Python 字面量（生成的是源码，不是 JSON）。"""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, dict):
        return "{" + ", ".join(
            f"{json.dumps(str(key), ensure_ascii=False)}: {_py_literal(item)}"
            for key, item in value.items()
        ) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_py_literal(item) for item in value) + "]"
    return str(value)


def _field_items(spec: Spec, entity: Entity | None) -> list[dict]:
    if entity is None:
        return []
    items = []
    for field in entity.fields:
        # id 是主键，由模板固定生成（自增），不参与入参模型与列定义。
        if field.name == "id":
            continue
        default = _default_expr(field)
        default_json = "" if field.default is None else json.dumps(field.default, ensure_ascii=False)
        sample_value: object = {"int": 1, "float": 1.0, "bool": True, "str": ""}[field.type]
        for case in spec.tests:
            if field.name in case.body:
                sample_value = case.body[field.name]
                break
        items.append(
            {
                "name": field.name,
                "type": PY_TYPES[field.type],
                "kind": field.type,
                "default": "" if default is None else f" = {default}",
                "default_json": "" if not default_json else f" = {default_json}",
                "default_value_json": default_json,
                "sample": _py_literal(sample_value),
                "sample_json": json.dumps(sample_value, ensure_ascii=False),
                "_nlz": field.line,
            }
        )
    return items


def _rule_items(spec: Spec, entity: Entity) -> list[dict]:
    """规则按实体归属筛选；单实体时可以不带实体限定。"""
    items = []
    for rule in spec.rules:
        if rule.entity and rule.entity != entity.name:
            continue
        if not rule.entity and len(spec.entities) > 1:
            continue
        items.append(
            {
                "field": rule.field,
                "status": rule.status,
                "message": _str_literal(rule.message),
                "message_json": json.dumps(rule.message, ensure_ascii=False),
                "expr": 'not str(payload.get("%s") or "").strip()' % rule.field,
                "_nlz": rule.line,
            }
        )
    return items


def _test_items(
    spec: Spec,
    entity: Entity,
    route: str | None,
    default_route: str | None,
    multi: bool,
) -> list[dict]:
    """测试按实体归属筛选；路径若写的是默认前缀，整体替换成该实体的路由。"""
    items = []
    for case in spec.tests:
        if case.entity and case.entity != entity.name:
            continue
        if not case.entity and multi:
            continue
        path = case.path
        if route and default_route and path.startswith(default_route):
            path = route + path[len(default_route) :]
        body = _py_literal(case.body) if case.body else ""
        body_json = json.dumps(case.body, ensure_ascii=False) if case.body else "{}"
        index = len(items) + 1
        items.append(
            {
                "func": f"test_{entity.name}_{index}" if multi else f"test_case_{index}",
                "call": case.method.lower(),
                "method": case.method,
                "path": path,
                "status": case.status,
                "body": body or "{}",
                "body_json": body_json,
                "kwargs": (", json=" + body) if body else "",
                "_nlz": case.line,
            }
        )
    return items


def _route_for(spec: Spec, entity: Entity, chosen: dict, declared: dict) -> tuple:
    """→ (route, 说明书行号, 槽位来源)。显式 路由 语句 > 槽 路由 > 模板默认。"""
    explicit = spec.routes.get(entity.name)
    if explicit:
        return explicit, spec.route_lines.get(entity.name), None
    if len(spec.entities) == 1:
        route = chosen.get("路由")
        if route:
            line = spec.slot_lines.get("路由")
            return str(route), line, {"路由": str(route)}
        conf = declared.get("路由") or {}
        return str(conf.get("default") or "/tasks"), spec.stack_line, None
    raise NlzError(
        "E_SLOT", f"实体 {entity.name!r} 没有路由（多实体必须写 路由 实体 = /路径）"
    )


def _entity_items(
    spec: Spec,
    chosen: dict,
    declared: dict,
    default_route: str | None,
    language: str,
) -> list[dict]:
    multi = len(spec.entities) > 1
    items = []
    for entity in spec.entities:
        route, route_nlz, route_slot = _route_for(spec, entity, chosen, declared)
        names = [field.name for field in entity.fields if field.name != "id"]
        item = {
            "ident": entity.name,
            "name": entity.name,
            "route": route,
            "_nlz_route": route_nlz,
        }
        if route_slot:
            item["_slot_route"] = route_slot
        items.append(
            {
                **item,
                "table": route.strip("/").replace("/", "_"),
                "route_json": json.dumps(route, ensure_ascii=False),
                "missing_message": "not found" if language == "en" else f"{entity.name}不存在",
                "missing_message_json": json.dumps(
                    "not found" if language == "en" else f"{entity.name}不存在", ensure_ascii=False
                ),
                "fields_list": json.dumps(names, ensure_ascii=False),
                "fields": _field_items(spec, entity),
                "rules": _rule_items(spec, entity),
                "tests": _test_items(spec, entity, route, default_route, multi),
                "_nlz": entity.line,
            }
        )
    tables: dict[str, str] = {}
    for item in items:
        owner = tables.get(item["table"])
        if owner is not None:
            # 路由 `/a/b` 和 `/a_b` 都会归一成表名 `a_b`：不拦就是两个实体静默共表，
            # 产物能过门禁（各自单测互不干扰），跑起来才会 500。
            raise NlzError(
                "E_SLOT",
                f"实体 {owner!r} 和 {item['ident']!r} 的路由归一成了同一张表 "
                f"{item['table']!r}（换一个路由，别只用 / 和 _ 区分）",
            )
        tables[item["table"]] = item["ident"]
    return items


_BANNED_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.Global,
    ast.Nonlocal,
    ast.Await,
    ast.Yield,
    ast.YieldFrom,
    ast.With,
    ast.AsyncWith,
)


def validate_fragment(text: str, request, line: int) -> str:
    """片段是「一段函数体」：限行、禁结构、查符号；能不能跑由门禁裁决。"""
    body = textwrap.dedent(text).strip("\n")
    if not body.strip():
        raise NlzError("E_SLOT", f"片段槽 {request.name!r} 的决策是空的（第 {line} 行）")
    rows = [row for row in body.split("\n") if row.strip()]
    if request.max_lines is not None and len(rows) > request.max_lines:
        raise NlzError(
            "E_SLOT",
            f"片段 {len(rows)} 行，超过上限 {request.max_lines} 行（第 {line} 行）",
        )
    try:
        tree = ast.parse("def _fragment(payload):\n" + textwrap.indent(body, "    ") + "\n")
    except SyntaxError as error:
        raise NlzError(
            "E_SLOT",
            f"片段不是合法的 Python 函数体：第 {error.lineno} 行 {error.msg}（第 {line} 行）",
        ) from None
    # 只看函数体里的节点：包一层的 def 是我们自己加的，不该被禁
    nodes = [child for statement in tree.body[0].body for child in ast.walk(statement)]
    for node in nodes:
        if isinstance(node, _BANNED_NODES):
            raise NlzError(
                "E_SLOT",
                f"片段里不允许 {type(node).__name__}（片段只是函数体，不是模块）",
            )
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise NlzError("E_SLOT", f"片段里不允许访问 {node.attr}")
        if isinstance(node, ast.Attribute) and node.attr in ("format", "format_map"):
            # format 的 {} 字段可以穿过 Attribute/Name 白名单检查，直接禁掉调用。
            raise NlzError("E_SLOT", f"片段里不允许调用 .{node.attr}()")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise NlzError("E_SLOT", f"片段里不允许 {node.id}")
    if request.allowed:
        allowed = set(request.allowed)
        used = {node.id for node in nodes if isinstance(node, ast.Name)}
        unknown = sorted(used - allowed)
        if unknown:
            raise NlzError(
                "E_SLOT",
                "片段用了允许表以外的名字：%s（允许：%s）"
                % (", ".join(unknown), ", ".join(sorted(allowed))),
            )
    return body


def _check_macro(spec: Spec, meta: dict) -> dict:
    """显式宏引用必须和模板 meta 声明的宏一致；不写就沿用栈的隐式选择。"""
    declared = meta.get("macro")
    if spec.macro is None:
        if not declared:
            return {"name": None, "version": None, "explicit": False}
        return {"name": declared.get("name"), "version": declared.get("version"), "explicit": False}
    if not declared:
        raise NlzError(
            "E_MACRO",
            f"说明书引用了宏 {spec.macro}@{spec.macro_version}，但这套模板没有声明宏",
        )
    if declared.get("name") != spec.macro or declared.get("version") != spec.macro_version:
        raise NlzError(
            "E_MACRO",
            f"宏不匹配：说明书写 {spec.macro}@{spec.macro_version}，"
            f"模板声明 {declared.get('name')}@{declared.get('version')}（模板改了？重锁或改说明书）",
        )
    return {
        "name": declared.get("name"),
        "version": declared.get("version"),
        "explicit": True,
        "nlz": spec.macro_line,
    }


def context_for(
    spec: Spec, meta: dict, decisions: dict | None = None, lock_id: str | None = None
) -> dict:
    """说明书 + 模板 + 决策 → 渲染上下文（scalars / entities / 四个块的数据）。"""
    multi = len(spec.entities) > 1
    declared = meta.get("slots") or {}
    requests = requests_for(meta)
    macro = _check_macro(spec, meta)

    if multi and "路由" in spec.slots:
        raise NlzError("E_SLOT", "多实体用 `路由 <实体> = /路径` 指定前缀，不要用 槽 路由")
    fragment_slots = {request.name for request in requests if request.type == "fragment"}
    provided = set(spec.slots) | set(decisions or {})
    if multi and fragment_slots & provided:
        raise NlzError(
            "E_SLOT",
            "多实体暂不支持片段槽：说明书/决策里不要给 "
            + "、".join(sorted(fragment_slots & provided))
            + "（片段槽目前只服务单实体模板）",
        )

    merged = dict(decisions or {})
    for name, value in spec.slots.items():
        if name not in declared:
            raise NlzError(
                "E_SLOT",
                f"说明书里的槽位 {name!r} 模板不认识（模板有：{', '.join(declared) or '无'}）",
            )
        if value is None:
            if name not in merged:
                raise NlzError(
                    "E_SLOT",
                    f"槽位 {name!r} 在说明书里写成 ?，需要 filler 给出决策"
                    "（配置文件 / 人或模型；CLI 用 --decisions）",
                )
            continue
        if declared[name].get("type") == "fragment":
            raise NlzError(
                "E_SLOT",
                f"片段槽 {name!r} 只能在说明书里写成 ?（片段内容由决策文件提供，不能钉死）",
            )
        if name in merged and merged[name] != value:
            raise NlzError(
                "E_SLOT",
                f"槽位 {name!r} 冲突：说明书写的 {value!r}，决策给的是 {merged[name]!r}",
            )
        merged[name] = value
    chosen = resolve_decisions(requests, merged)

    entity = spec.entities[0] if spec.entities else None
    scalars: dict = {"包": spec.package, "栈": spec.stack}
    scalar_meta: dict = {
        "包": {"nlz": spec.package_line},
        "栈": {"nlz": spec.stack_line},
    }
    if entity is not None:
        scalars["实体"] = entity.name
        scalar_meta["实体"] = {"nlz": entity.line}
    else:
        scalars["实体"] = spec.package
        scalar_meta["实体"] = {"nlz": spec.package_line}

    fragment_names = {request.name for request in requests if request.type == "fragment"}
    for name, value in chosen.items():
        if name in fragment_names:
            continue
        scalars[name] = value
        scalar_meta[name] = {"nlz": spec.slot_lines.get(name, spec.stack_line), "slot": name}

    default_route = None
    if "路由" in declared:
        options = [
            option["value"] if isinstance(option, dict) else option
            for option in declared["路由"].get("options") or []
        ]
        default_route = options[0] if options else declared["路由"].get("default")

    scalars["模板锁"] = lock_id or "unlocked"
    scalar_meta["模板锁"] = {"nlz": spec.stack_line}

    language = str(chosen.get("错误语言") or (declared.get("错误语言") or {}).get("default") or "zh")
    entities = _entity_items(spec, chosen, declared, default_route, language)

    if entities:
        first = entities[0]
        scalars["路由"] = first["route"]
        scalars["表名"] = first["table"]
        first_slot = first.get("_slot_route")
        scalar_meta["路由"] = {"nlz": first.get("_nlz_route", spec.stack_line)}
        if first_slot:
            scalar_meta["路由"]["slot"] = "路由"
        scalar_meta["表名"] = scalar_meta["路由"]
        scalars["字段名列表"] = first["fields_list"]
        scalar_meta["字段名列表"] = {"nlz": entity.line if entity else spec.package_line}

    first_name = entity.name if entity else ""
    scalars["消息_不存在"] = "not found" if language == "en" else f"{first_name}不存在"
    scalar_meta["消息_不存在"] = scalar_meta.get("错误语言") or {"nlz": spec.stack_line}

    fragments: dict = {}
    for request in requests:
        if request.type != "fragment":
            continue
        line = spec.slot_lines.get(request.name)
        body = validate_fragment(chosen[request.name], request, line or spec.stack_line)
        fragments[request.name] = {
            "text": body,
            "nlz": line,
            "slot": {
                request.name: "片段 %d 行 sha256:%s"
                % (len(body.split("\n")), hashlib.sha256(body.encode("utf-8")).hexdigest()[:12])
            },
        }

    return {
        "macro": macro,
        "scalars": scalars,
        "scalar_meta": scalar_meta,
        "entities": entities,
        "fields": entities[0]["fields"] if entities else [],
        "rules": entities[0]["rules"] if entities else [],
        "tests": entities[0]["tests"] if entities else [],
        "fragments": fragments,
    }


def read_meta(template_dir: Path) -> dict:
    meta_path = Path(template_dir) / "meta.json"
    if not meta_path.is_file():
        raise NlzError("E_SLOT", f"模板目录缺少 meta.json：{template_dir}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise NlzError("E_SLOT", f"meta.json 不是合法 JSON：{meta_path}（{error}）") from None
    if not isinstance(meta, dict):
        raise NlzError("E_SLOT", f"meta.json 顶层必须是对象：{meta_path}")
    if "slots" in meta and not isinstance(meta["slots"], dict):
        raise NlzError("E_SLOT", f"{meta_path} 的 slots 必须是对象")
    return meta


def resolve(stack: str, templates_root: Path) -> Path:
    name = STACKS.get(stack)
    if name is None:
        raise NlzError("E_SLOT", f"不认识的栈 {stack!r}（已知：{', '.join(STACKS)}）")
    directory = Path(templates_root) / name
    if not (directory / "meta.json").is_file():
        raise NlzError("E_SLOT", f"模板目录缺少 meta.json：{directory}")
    return directory


def _safe_output(relative: str, meta_path: Path) -> str:
    """产物路径必须是相对、不含 .. 的 posix 路径：模板不能写到包外。

    Windows 上 `Path(staging) / "C:/x.py"` 会直接跳到 C 盘根，所以盘符必须单独拦；
    "." 这种会拼成目录、写盘时抛 PermissionError，也算非法。
    """
    if not relative or relative.startswith("/") or "\\" in relative:
        raise NlzError("E_SLOT", f"{meta_path} 里的输出路径不合法：{relative!r}")
    if ":" in relative:
        raise NlzError("E_SLOT", f"{meta_path} 里的输出路径不能带盘符：{relative!r}")
    parts = relative.split("/")
    if any(part in ("..", "", ".") for part in parts):
        raise NlzError("E_SLOT", f"{meta_path} 里的输出路径不合法：{relative!r}")
    return relative


def _manifest(
    spec: Spec, context: dict, outputs: list[str], build_outputs: tuple[str, ...] = ()
) -> RenderedFile:
    macro = context.get("macro") or {}
    data = {
        "package": spec.package,
        "stack": spec.stack,
        "macro": {"name": macro.get("name"), "version": macro.get("version"), "explicit": bool(macro.get("explicit"))},
        "entity": context["scalars"]["实体"],
        "route": context["scalars"].get("路由", ""),
        "files": sorted(outputs) + ["manifest.json"],
        "generator": "nlz",
        "template_lock": context["scalars"].get("模板锁", ""),
        "build_outputs": sorted(build_outputs),
    }
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    prov = tuple(
        LineProv(GENERATED_TEMPLATE, index + 1, spec.package_line, None)
        for index in range(text.count("\n"))
    )
    return RenderedFile(text, prov)


def expand(
    spec: Spec,
    template_dir: Path,
    decisions: dict | None = None,
    lock_id: str | None = None,
) -> Expanded:
    template_dir = Path(template_dir)
    meta = read_meta(template_dir)
    context = context_for(spec, meta, decisions, lock_id=lock_id)

    files: dict = {}
    for output in meta.get("outputs") or []:
        source_name = output.get("from") if isinstance(output, dict) else None
        target_name = output.get("to") if isinstance(output, dict) else None
        if not source_name or not target_name:
            raise NlzError("E_SLOT", f"{template_dir / 'meta.json'} 的 outputs 项要有 from 和 to")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", str(source_name)):
            raise NlzError("E_SLOT", f"模板文件名不合法：{source_name!r}")
        source = template_dir / str(source_name)
        try:
            text = source.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise NlzError("E_SLOT", f"模板文件不存在：{source}") from None
        files[_safe_output(str(target_name), template_dir / "meta.json")] = render_text(
            text, str(source_name), context
        )

    # 只记模板声明的槽位：`表名`/`消息_不存在` 这类派生标量不是槽位决策。
    declared_slots = meta.get("slots") or {}
    slots = {
        name: str(context["scalars"][name])
        for name in declared_slots
        if name in context["scalars"]
    }
    build_outputs = _build_outputs(meta, template_dir / "meta.json")
    _check_ignored(spec, meta, template_dir / "meta.json")
    files["manifest.json"] = _manifest(spec, context, list(files), build_outputs)
    return Expanded(
        files=files,
        context=context,
        slots=slots,
        gates=meta.get("gates"),
        build_outputs=build_outputs,
    )


def _check_ignored(spec: Spec, meta: dict, meta_path: Path) -> None:
    """模板可以声明 ignores：它不消费的语句。写了就必须报错，不能静默丢。"""
    ignored = meta.get("ignores") or []
    if not isinstance(ignored, list) or any(not isinstance(item, str) for item in ignored):
        raise NlzError("E_SLOT", f"{meta_path} 的 ignores 必须是字符串数组")
    present = []
    if spec.entities:
        present.append("实体")
    if spec.rules:
        present.append("规则")
    if spec.tests:
        present.append("测试")
    clash = [name for name in present if name in ignored]
    if clash:
        raise NlzError(
            "E_SLOT",
            f"栈 {spec.stack!r} 的模板不消费 {'/'.join(clash)} 语句（模板声明了 ignores），"
            "换了这些语句只会被静默丢掉",
        )


def _build_outputs(meta: dict, meta_path: Path) -> tuple[str, ...]:
    """meta.json 的 build_outputs：门禁（如 tsc --outDir dist）会生成的文件 glob。

    这些文件是编译产物，没有逐行来源，audit 不能把它们当「来源不明」；
    形状上只接受相对 posix 路径/glob，不许 `..`、不许绝对路径。
    """
    raw = meta.get("build_outputs") or []
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise NlzError("E_SLOT", f"{meta_path} 的 build_outputs 必须是字符串数组")
    cleaned = []
    for item in raw:
        if not item or item.startswith("/") or "\\" in item or ".." in item.split("/"):
            raise NlzError("E_SLOT", f"{meta_path} 的 build_outputs 项不合法：{item!r}")
        cleaned.append(item)
    return tuple(cleaned)


def build_map(spec: Spec, expanded: Expanded, template_name: str) -> dict:
    """map.json：每个生成文件的每一行 → 模板行 + 说明书行 + 槽位决策。"""
    files: dict = {}
    used_lines: dict = {}
    for relative in sorted(expanded.files):
        rendered = expanded.files[relative]
        entries = []
        for number, prov in enumerate(rendered.prov, start=1):
            entries.append(
                {
                    "n": number,
                    "tpl": prov.tpl,
                    "tpl_line": prov.tpl_line,
                    "nlz": prov.nlz,
                    "slot": prov.slot,
                }
            )
            if prov.nlz is not None:
                used_lines[prov.nlz] = spec.lines.get(prov.nlz, "")
        files[relative] = {
            "lines": entries,
            # 行数相同的内容篡改（改状态码、CRLF、BOM）只有整文件哈希能抓。
            "sha256": hashlib.sha256(rendered.text.encode("utf-8")).hexdigest(),
        }
    return {
        "version": 1,
        "package": spec.package,
        "stack": spec.stack,
        "source": spec.source,
        "template": template_name,
        "slots": expanded.slots,
        "build_outputs": list(expanded.build_outputs),
        "files": files,
        "nlz_lines": {str(number): used_lines[number] for number in sorted(used_lines)},
    }
