#!/usr/bin/env python3
"""片段数据集生产流水线（用户指定的五层，一层不许省）。

    原始候选 -> 硬性过滤（正则/AST/解析器） -> 执行过滤（沙箱编译+测试+lint）
             -> 语义过滤（LLM 打分） -> 质量打分器（多维度加权阈值）
             -> accepted.jsonl / rejected.jsonl

「片段」的契约（与 NLZ 引擎的片段槽一致）：
- 一段 Python **函数体**，会被插进生成的 `_check(payload: dict) -> None`；
- 只允许符号 payload / str / len / HTTPException（加字面量、比较、布尔运算）；
- 最多 4 个非空行；禁止 import/from/def/class/lambda/try/global/nonlocal/双下划线；
- 语义：违反规则时 `raise HTTPException(400, "消息")`，合法请求必须放过。

执行过滤真跑：把片段注入 templates/py-fastapi 的**临时副本**（换掉 `_check` 的函数体），
在系统临时目录里跑 meta.json 声明的三道门禁（compileall / pytest / ruff），
cwd=临时目录，不写仓库、不写产物目录。

原始候选来自两处：
1. 内置的确定性候选生成器（每道开发题 2 个正解 + 一批定向变异），保证脚本离线可复跑；
2. 可选 `--extra-raw FILE`：别的脚本（如 frag_probe.py --dump-raw）导出的模型原始输出。

用法：
    python scripts/frag_dataset.py [--out experiments/model] [--extra-raw FILE]
        [--url http://127.0.0.1:11434] [--judge-model qwen3.5-wsp:0.8b] [--timeout 60]
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import sys
import tempfile
import textwrap
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_ROOT = ROOT / "templates"
DEFAULT_OUT = ROOT / "experiments" / "model"
DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_JUDGE = "qwen3.5-wsp:0.8b"
DEFAULT_TIMEOUT = 60.0

MAX_LINES = 4
MAX_NODES = 60
ALLOWED_NAMES = frozenset({"payload", "str", "len", "HTTPException"})
QUALITY_THRESHOLD = 0.86
SEMANTIC_MIN = 3
QUALITY_WEIGHTS = {
    "exec": 0.40,
    "contract": 0.10,
    "message": 0.25,
    "parsimony": 0.15,
    "semantic": 0.10,
}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# --------------------------------------------------------------------------- #
# 题集：dev 用于造数据/烘 few-shot；heldout 只测量，不参与造数据
# --------------------------------------------------------------------------- #

QUESTIONS: list[dict] = [
    {
        "id": "d01_empty_title",
        "split": "dev",
        "entity": "title:str",
        "requirement": (
            'payload 里的 title 为空字符串时拒绝请求：raise HTTPException(400, "标题不能为空")；'
            "title 非空时放过。"
        ),
        "messages": ["标题不能为空"],
        "accept": {"title": "买菜"},
        "reject": {"title": ""},
        "tests": [
            ({"title": "买菜"}, 201),
            ({"title": ""}, 400),
            ({"title": "读论文"}, 201),
        ],
        "correct": [
            'if not str(payload.get("title") or "").strip():\n'
            '    raise HTTPException(400, "标题不能为空")',
            'if payload.get("title") == "":\n'
            '    raise HTTPException(400, "标题不能为空")',
        ],
    },
    {
        "id": "d02_title_max20",
        "split": "dev",
        "entity": "title:str",
        "requirement": (
            "title 的长度超过 20 个字符时拒绝："
            'raise HTTPException(400, "标题不能超过20个字符")；长度 <= 20 时放过。'
        ),
        "messages": ["标题不能超过20个字符"],
        "accept": {"title": "项目周报"},
        "reject": {"title": "123456789012345678901"},
        "tests": [
            ({"title": "项目周报"}, 201),
            ({"title": "123456789012345678901"}, 400),
            ({"title": "12345678901234567890"}, 201),
        ],
        "correct": [
            'if len(str(payload.get("title") or "")) > 20:\n'
            '    raise HTTPException(400, "标题不能超过20个字符")',
            'if len(payload.get("title", "")) > 20:\n'
            '    raise HTTPException(400, "标题不能超过20个字符")',
        ],
    },
    {
        "id": "d03_status_enum",
        "split": "dev",
        "entity": "status:str",
        "requirement": (
            'status 只能是 "open" 或 "done"；其他值拒绝：'
            'raise HTTPException(400, "状态只能是 open 或 done")。'
        ),
        "messages": ["状态只能是 open 或 done"],
        "accept": {"status": "open"},
        "reject": {"status": "unknown"},
        "tests": [
            ({"status": "open"}, 201),
            ({"status": "unknown"}, 400),
            ({"status": "flying"}, 400),
            ({"status": "done"}, 201),
        ],
        "correct": [
            'if payload.get("status") not in ("open", "done"):\n'
            '    raise HTTPException(400, "状态只能是 open 或 done")',
            'if payload.get("status") != "open" and payload.get("status") != "done":\n'
            '    raise HTTPException(400, "状态只能是 open 或 done")',
        ],
    },
    {
        "id": "d04_priority_range",
        "split": "dev",
        "entity": "priority:int",
        "requirement": (
            "priority 必须在 1 到 10 之间（含端点），否则拒绝："
            'raise HTTPException(400, "优先级必须在1到10之间")。'
        ),
        "messages": ["优先级必须在1到10之间"],
        "accept": {"priority": 5},
        "reject": {"priority": 0},
        "tests": [
            ({"priority": 5}, 201),
            ({"priority": 0}, 400),
            ({"priority": 11}, 400),
            ({"priority": 1}, 201),
        ],
        "correct": [
            'if payload.get("priority", 0) < 1 or payload.get("priority", 0) > 10:\n'
            '    raise HTTPException(400, "优先级必须在1到10之间")',
            'if not (1 <= payload.get("priority", 0) <= 10):\n'
            '    raise HTTPException(400, "优先级必须在1到10之间")',
        ],
    },
    {
        "id": "d05_bool_mutex",
        "split": "dev",
        "entity": "done:bool=false, closed:bool=false",
        "requirement": (
            "done 与 closed 同时为 true 时拒绝："
            'raise HTTPException(400, "已完成和已关闭不能同时为真")；其他组合放过。'
        ),
        "messages": ["已完成和已关闭不能同时为真"],
        "accept": {"done": True, "closed": False},
        "reject": {"done": True, "closed": True},
        "tests": [
            ({"done": True, "closed": False}, 201),
            ({"done": True, "closed": True}, 400),
            ({"done": False, "closed": False}, 201),
        ],
        "correct": [
            'if payload.get("done") and payload.get("closed"):\n'
            '    raise HTTPException(400, "已完成和已关闭不能同时为真")',
            'if payload.get("done") is True and payload.get("closed") is True:\n'
            '    raise HTTPException(400, "已完成和已关闭不能同时为真")',
        ],
    },
    {
        "id": "d06_closed_needs_note",
        "split": "dev",
        "entity": 'status:str="open", note:str=""',
        "requirement": (
            'status 为 "closed" 时 note 不能为空，否则拒绝：'
            'raise HTTPException(400, "关闭时必须填写备注")；其他情况放过。'
        ),
        "messages": ["关闭时必须填写备注"],
        "accept": {"status": "closed", "note": "已处理"},
        "reject": {"status": "closed", "note": ""},
        "tests": [
            ({"status": "closed", "note": "已处理"}, 201),
            ({"status": "closed", "note": ""}, 400),
            ({"status": "open", "note": ""}, 201),
        ],
        "correct": [
            'if payload.get("status") == "closed" and not str(payload.get("note") or "").strip():\n'
            '    raise HTTPException(400, "关闭时必须填写备注")',
            'if payload.get("status") == "closed" and payload.get("note") == "":\n'
            '    raise HTTPException(400, "关闭时必须填写备注")',
        ],
    },
    {
        "id": "d07_score_bounds",
        "split": "dev",
        "entity": "score:float",
        "requirement": (
            "score 必须在 0 到 100 之间（含端点），否则拒绝："
            'raise HTTPException(400, "分数必须在0到100之间")。'
        ),
        "messages": ["分数必须在0到100之间"],
        "accept": {"score": 99.5},
        "reject": {"score": 101.5},
        "tests": [
            ({"score": 99.5}, 201),
            ({"score": 101.5}, 400),
            ({"score": -1.5}, 400),
            ({"score": 0}, 201),
            ({"score": 100}, 201),
        ],
        "correct": [
            'if payload.get("score", 0) < 0 or payload.get("score", 0) > 100:\n'
            '    raise HTTPException(400, "分数必须在0到100之间")',
            'if not (0 <= payload.get("score", 0) <= 100):\n'
            '    raise HTTPException(400, "分数必须在0到100之间")',
        ],
    },
    {
        "id": "d08_two_required",
        "split": "dev",
        "entity": "title:str, author:str",
        "requirement": (
            'title 为空时 raise HTTPException(400, "标题不能为空")；'
            'author 为空时 raise HTTPException(400, "作者不能为空")。两者都非空才放过。'
        ),
        "messages": ["标题不能为空", "作者不能为空"],
        "accept": {"title": "x", "author": "y"},
        "reject": {"title": "", "author": "y"},
        "tests": [
            ({"title": "x", "author": "y"}, 201),
            ({"title": "", "author": "y"}, 400),
            ({"title": "x", "author": ""}, 400),
        ],
        "correct": [
            'if not str(payload.get("title") or "").strip():\n'
            '    raise HTTPException(400, "标题不能为空")\n'
            'if not str(payload.get("author") or "").strip():\n'
            '    raise HTTPException(400, "作者不能为空")',
            'if payload.get("title") == "":\n'
            '    raise HTTPException(400, "标题不能为空")\n'
            'if payload.get("author") == "":\n'
            '    raise HTTPException(400, "作者不能为空")',
        ],
    },
    {
        "id": "d09_code_len6",
        "split": "dev",
        "entity": "code:str",
        "requirement": (
            'code 的长度必须正好是 6，否则拒绝：raise HTTPException(400, "编号必须是6位")。'
        ),
        "messages": ["编号必须是6位"],
        "accept": {"code": "AB1234"},
        "reject": {"code": "AB123"},
        "tests": [
            ({"code": "AB1234"}, 201),
            ({"code": "AB123"}, 400),
            ({"code": "1234567"}, 400),
            ({"code": "123456"}, 201),
        ],
        "correct": [
            'if len(str(payload.get("code") or "")) != 6:\n'
            '    raise HTTPException(400, "编号必须是6位")',
            'if len(payload.get("code", "")) != 6:\n'
            '    raise HTTPException(400, "编号必须是6位")',
        ],
    },
    {
        "id": "d10_quantity_positive",
        "split": "dev",
        "entity": "quantity:int",
        "requirement": (
            "quantity 小于 1 时拒绝："
            'raise HTTPException(400, "数量必须大于0")。'
        ),
        "messages": ["数量必须大于0"],
        "accept": {"quantity": 3},
        "reject": {"quantity": 0},
        "tests": [
            ({"quantity": 3}, 201),
            ({"quantity": 0}, 400),
            ({"quantity": -2}, 400),
            ({"quantity": 1}, 201),
        ],
        "correct": [
            'if payload.get("quantity", 0) < 1:\n'
            '    raise HTTPException(400, "数量必须大于0")',
            'if payload.get("quantity", 0) <= 0:\n'
            '    raise HTTPException(400, "数量必须大于0")',
        ],
    },
    {
        "id": "h01_empty_body",
        "split": "heldout",
        "entity": "body:str",
        "requirement": (
            'body 为空字符串时拒绝：raise HTTPException(400, "内容不能为空")；非空放过。'
        ),
        "messages": ["内容不能为空"],
        "accept": {"body": "hello"},
        "reject": {"body": ""},
        "tests": [
            ({"body": "hello"}, 201),
            ({"body": ""}, 400),
            ({"body": "写测试"}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h02_name_max10",
        "split": "heldout",
        "entity": "name:str",
        "requirement": (
            "name 的长度超过 10 时拒绝："
            'raise HTTPException(400, "名称不能超过10个字符")。'
        ),
        "messages": ["名称不能超过10个字符"],
        "accept": {"name": "ledger"},
        "reject": {"name": "abcdefghijk"},
        "tests": [
            ({"name": "ledger"}, 201),
            ({"name": "abcdefghijk"}, 400),
            ({"name": "abcdefghij"}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h03_kind_enum",
        "split": "heldout",
        "entity": "kind:str",
        "requirement": (
            'kind 只能是 "income"、"expense"、"transfer"；其他值拒绝：'
            'raise HTTPException(400, "类型只能是 income/expense/transfer")。'
        ),
        "messages": ["类型只能是 income/expense/transfer"],
        "accept": {"kind": "income"},
        "reject": {"kind": "other"},
        "tests": [
            ({"kind": "income"}, 201),
            ({"kind": "other"}, 400),
            ({"kind": "unknown"}, 400),
            ({"kind": "transfer"}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h04_level_range",
        "split": "heldout",
        "entity": "level:int",
        "requirement": (
            "level 必须在 1 到 5 之间，否则拒绝："
            'raise HTTPException(400, "等级必须在1到5之间")。'
        ),
        "messages": ["等级必须在1到5之间"],
        "accept": {"level": 3},
        "reject": {"level": 6},
        "tests": [
            ({"level": 3}, 201),
            ({"level": 6}, 400),
            ({"level": 0}, 400),
            ({"level": 5}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h05_two_bool_mutex",
        "split": "heldout",
        "entity": "urgent:bool=false, later:bool=false",
        "requirement": (
            "urgent 与 later 同时为 true 时拒绝："
            'raise HTTPException(400, "紧急和稍后不能同时为真")。'
        ),
        "messages": ["紧急和稍后不能同时为真"],
        "accept": {"urgent": True, "later": False},
        "reject": {"urgent": True, "later": True},
        "tests": [
            ({"urgent": True, "later": False}, 201),
            ({"urgent": True, "later": True}, 400),
            ({"urgent": False, "later": False}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h06_mode_reason",
        "split": "heldout",
        "entity": 'mode:str="auto", reason:str=""',
        "requirement": (
            'mode 为 "reject" 时 reason 不能为空，否则拒绝：'
            'raise HTTPException(400, "拒绝时必须说明原因")。'
        ),
        "messages": ["拒绝时必须说明原因"],
        "accept": {"mode": "reject", "reason": "格式错误"},
        "reject": {"mode": "reject", "reason": ""},
        "tests": [
            ({"mode": "reject", "reason": "格式错误"}, 201),
            ({"mode": "reject", "reason": ""}, 400),
            ({"mode": "auto", "reason": ""}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h07_rating_bounds",
        "split": "heldout",
        "entity": "rating:float",
        "requirement": (
            "rating 必须在 0 到 5 之间（含端点），否则拒绝："
            'raise HTTPException(400, "评分必须在0到5之间")。'
        ),
        "messages": ["评分必须在0到5之间"],
        "accept": {"rating": 4.5},
        "reject": {"rating": 5.5},
        "tests": [
            ({"rating": 4.5}, 201),
            ({"rating": 5.5}, 400),
            ({"rating": -0.5}, 400),
            ({"rating": 0}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h08_contact_required",
        "split": "heldout",
        "entity": "contact:str",
        "requirement": (
            'contact 为空字符串时拒绝：raise HTTPException(400, "联系方式不能为空")。'
        ),
        "messages": ["联系方式不能为空"],
        "accept": {"contact": "a@b.c"},
        "reject": {"contact": ""},
        "tests": [
            ({"contact": "a@b.c"}, 201),
            ({"contact": ""}, 400),
            ({"contact": "x"}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h09_tag_len",
        "split": "heldout",
        "entity": "tag:str",
        "requirement": (
            "tag 的长度必须在 3 到 12 之间（含端点），否则拒绝："
            'raise HTTPException(400, "标签长度必须在3到12之间")。'
        ),
        "messages": ["标签长度必须在3到12之间"],
        "accept": {"tag": "nlz"},
        "reject": {"tag": "ab"},
        "tests": [
            ({"tag": "nlz"}, 201),
            ({"tag": "ab"}, 400),
            ({"tag": "abcdefghijklm"}, 400),
            ({"tag": "abcdefghijkl"}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h10_amount_positive",
        "split": "heldout",
        "entity": "amount:int",
        "requirement": (
            "amount 小于等于 0 时拒绝："
            'raise HTTPException(400, "金额必须大于0")。'
        ),
        "messages": ["金额必须大于0"],
        "accept": {"amount": 100},
        "reject": {"amount": 0},
        "tests": [
            ({"amount": 100}, 201),
            ({"amount": 0}, 400),
            ({"amount": -5}, 400),
            ({"amount": 1}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h11_cancelled_reason",
        "split": "heldout",
        "entity": 'status:str="open", cancel_reason:str=""',
        "requirement": (
            'status 为 "cancelled" 时 cancel_reason 不能为空，否则拒绝：'
            'raise HTTPException(400, "取消时必须填写原因")。'
        ),
        "messages": ["取消时必须填写原因"],
        "accept": {"status": "cancelled", "cancel_reason": "重复"},
        "reject": {"status": "cancelled", "cancel_reason": ""},
        "tests": [
            ({"status": "cancelled", "cancel_reason": "重复"}, 201),
            ({"status": "cancelled", "cancel_reason": ""}, 400),
            ({"status": "open", "cancel_reason": ""}, 201),
        ],
        "correct": [],
    },
    {
        "id": "h12_blank_title",
        "split": "heldout",
        "entity": "title:str",
        "requirement": (
            "title 去掉首尾空白后为空时拒绝："
            'raise HTTPException(400, "标题不能为空")。'
        ),
        "messages": ["标题不能为空"],
        "accept": {"title": " 买菜 "},
        "reject": {"title": "   "},
        "tests": [
            ({"title": " 买菜 "}, 201),
            ({"title": "   "}, 400),
            ({"title": "  "}, 400),
        ],
        "correct": [],
    },
]

QUESTION_BY_ID = {question["id"]: question for question in QUESTIONS}
DEV_QUESTIONS = [question for question in QUESTIONS if question["split"] == "dev"]
HELDOUT_QUESTIONS = [question for question in QUESTIONS if question["split"] == "heldout"]


# --------------------------------------------------------------------------- #
# NLZ 说明书生成 + 渲染（只读调用引擎，不改模板）
# --------------------------------------------------------------------------- #


def _nlz_literal(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return '"' + value.replace('"', '\\"') + '"'
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _nlz_body(body: dict) -> str:
    return ", ".join(f"{key}={_nlz_literal(value)}" for key, value in body.items())


def prompt_for(question: dict) -> str:
    """出题 prompt：契约 + 字段 + 一句需求 + 一个该放过/该拒绝的请求。

    基线模型与特调模型收到**逐字相同**的这段文本；差异只在模型侧的 SYSTEM /
    few-shot / 采样参数，这样基线对比才对得上。
    """
    accept_body = json.dumps(question["accept"], ensure_ascii=False)
    reject_body = json.dumps(question["reject"], ensure_ascii=False)
    return (
        "你是 NLZ 片段生成器。\n\n"
        "任务：写一段 Python 函数体，它会被插进下面这个函数里（缩进由宿主补好）：\n"
        "def _check(payload: dict) -> None:\n"
        "    <你的片段>\n\n"
        "硬约束：\n"
        "- 只允许这些名字：payload、str、len、HTTPException；可以写字面量、比较、布尔运算。\n"
        "- 禁止 import / from / def / class / lambda / try / global / nonlocal / 双下划线名字。\n"
        "- 最多 4 个非空行。\n"
        '- 违反需求时 raise HTTPException(400, "消息")；合法请求必须放过。\n\n'
        f"payload 的字段（实体 Item）：{question['entity']}\n"
        f"需求：{question['requirement']}\n"
        f"应当放过：{accept_body}\n"
        f"应当拒绝：{reject_body}\n\n"
        "只输出函数体的代码行（缩进用 4 个空格），不要输出 def 行、不要 markdown 代码块、不要解释。"
    )


def spec_text(question: dict) -> str:
    """一道题 -> 一份最小 NLZ 说明书（一个实体 + 固定槽位 + 隐藏验收用例）。"""
    lines = [
        "包 fragq_" + question["id"],
        "栈 py/fastapi/sqlite",
        "实体 Item: " + question["entity"],
        "槽 路由 = /items",
        "槽 错误语言 = zh",
    ]
    for body, status in question["tests"]:
        lines.append(f"测试 POST /items 带 {_nlz_body(body)} 期望 {status}")
    return "\n".join(lines) + "\n"


_RENDER_CACHE: dict[str, dict] = {}
_GATE_CACHE: dict[str, list] = {}


def _render(question: dict) -> dict:
    """渲染一份产物文件（内存里缓存）：{相对路径: 文本}。"""
    qid = question["id"]
    if qid in _RENDER_CACHE:
        return _RENDER_CACHE[qid]
    from src.nlz.expand import expand, read_meta, resolve
    from src.nlz.parse import parse

    spec = parse(spec_text(question), f"<dataset:{qid}>")
    template_dir = resolve(spec.stack, TEMPLATES_ROOT)
    meta = read_meta(template_dir)
    # 并行开发中的引擎可能给模板加了「片段」槽；这里补一个占位决策，
    # 真正注入的片段在后面 inject_fragment() 里整段替换 `_check` 函数体，
    # 不依赖模板当前是否已经有片段槽。
    decisions: dict[str, str] = {}
    for name, conf in (meta.get("slots") or {}).items():
        if isinstance(conf, dict) and conf.get("type") == "fragment" and not conf.get("fallback"):
            decisions[name] = 'raise HTTPException(400, "占位")'
    expanded = expand(spec, template_dir, decisions)
    files = {relative: rendered.text for relative, rendered in expanded.files.items()}
    _RENDER_CACHE[qid] = files
    _GATE_CACHE[qid] = list(expanded.gates or [])
    return files


_CHECK_DEF = re.compile(r"^def _check_[A-Za-z0-9_]+\(payload: dict\) -> None:\s*$")


def _check_host(files: dict[str, str]) -> tuple[str, str] | None:
    """片段宿主不再固定是 main.py：多模块拆分后 `_check_<实体>` 长在 routes.py 里。
    这里按内容找宿主，找不到/找到多个都当成失败（契约破了要响）。"""
    hosts = [
        (relative, text)
        for relative, text in files.items()
        if any(_CHECK_DEF.match(line) for line in text.split("\n"))
    ]
    if len(hosts) > 1:
        raise RuntimeError(f"渲染结果里有 {len(hosts)} 个片段宿主：{[rel for rel, _ in hosts]}")
    return hosts[0] if hosts else None


def inject_fragment(text: str, fragment: str) -> str:
    """把 `_check` 的函数体整段换成片段（契约：片段就是函数体）。"""
    lines = text.split("\n")
    starts = [index for index, line in enumerate(lines) if _CHECK_DEF.match(line)]
    if len(starts) != 1:
        raise RuntimeError(f"片段宿主里 _check 定义数量={len(starts)}，期望 1")
    start = starts[0] + 1
    end = start
    while end < len(lines):
        line = lines[end]
        if line.strip() and not line.startswith(" "):
            break
        end += 1
    body = []
    for line in fragment.splitlines():
        body.append(("    " + line.rstrip()) if line.strip() else "")
    return "\n".join(lines[:start] + body + ["", ""] + lines[end:])


def render_status(question: dict) -> dict:
    """自检：模板能被渲染、能找到片段宿主、能注入、三道门禁存在。"""
    files = _render(question)
    if not files.get("src/main.py"):
        raise RuntimeError(f"{question['id']}: 渲染结果里没有 src/main.py")
    host = _check_host(files)
    if host is None:
        raise RuntimeError(f"{question['id']}: 渲染结果里找不到 _check_<实体> 片段宿主")
    inject_fragment(host[1], 'raise HTTPException(400, "自检")')
    gates = _GATE_CACHE.get(question["id"]) or []
    if len(gates) != 3:
        raise RuntimeError(f"{question['id']}: 门禁数量={len(gates)}，期望 3（compile/test/lint）")
    return {"files": sorted(files), "host": host[0], "gates": [gate.get("name") for gate in gates]}


# --------------------------------------------------------------------------- #
# 第 1 层：硬性过滤（正则 / AST / 解析器）
# --------------------------------------------------------------------------- #

BANNED_NODES = (
    (ast.Import, "H_IMPORT"),
    (ast.ImportFrom, "H_IMPORT"),
    (ast.FunctionDef, "H_DEF"),
    (ast.AsyncFunctionDef, "H_DEF"),
    (ast.ClassDef, "H_CLASS"),
    (ast.Lambda, "H_LAMBDA"),
    (ast.Try, "H_TRY"),
    (ast.TryStar, "H_TRY"),
    (ast.Global, "H_GLOBAL"),
    (ast.Nonlocal, "H_NONLOCAL"),
)

_CODE_PREFIX = "def _check(payload):\n"


def _fragment_statements(fragment: str) -> list[ast.stmt]:
    source = textwrap.dedent(fragment)
    tree = ast.parse(_CODE_PREFIX + textwrap.indent(source, "    "))
    return tree.body[0].body  # type: ignore[attr-defined]


def hard_filter(fragment: str) -> tuple[bool, list[str], dict]:
    """合同检查。返回 (ok, 理由码, 供质量打分用的信息)。"""
    codes: list[str] = []
    info: dict = {"lines": 0, "nodes": 0, "raises": 0}
    if not isinstance(fragment, str) or not fragment.strip():
        return False, ["H_EMPTY"], info

    non_empty = [line for line in fragment.splitlines() if line.strip()]
    info["lines"] = len(non_empty)
    if len(non_empty) > MAX_LINES:
        codes.append("H_LINE_BUDGET")

    source = textwrap.dedent(fragment)
    if "__" in source:
        codes.append("H_DUNDER")
    try:
        statements = _fragment_statements(fragment)
    except SyntaxError:
        return False, codes + ["H_SYNTAX"], info

    info["nodes"] = sum(sum(1 for _ in ast.walk(statement)) for statement in statements)
    for node in [node for statement in statements for node in ast.walk(statement)]:
        for node_type, code in BANNED_NODES:
            if isinstance(node, node_type):
                codes.append(code)
        if isinstance(node, ast.Name) and node.id not in ALLOWED_NAMES:
            codes.append("H_NAME")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            codes.append("H_DUNDER")

    raises = [node for node in [inner for statement in statements for inner in ast.walk(statement)] if isinstance(node, ast.Raise)]
    info["raises"] = len(raises)
    if not raises:
        codes.append("H_NO_RAISE")
    for node in raises:
        exc = node.exc
        if not (
            isinstance(exc, ast.Call)
            and isinstance(exc.func, ast.Name)
            and exc.func.id == "HTTPException"
            and len(exc.args) == 2
            and not exc.keywords
        ):
            codes.append("H_BAD_RAISE")
            continue
        status, message = exc.args
        if not (isinstance(status, ast.Constant) and status.value == 400):
            codes.append("H_BAD_STATUS")
        if not (
            isinstance(message, ast.Constant)
            and isinstance(message.value, str)
            and message.value.strip()
        ):
            codes.append("H_BAD_MESSAGE")

    unique: list[str] = []
    for code in codes:
        if code not in unique:
            unique.append(code)
    return (not unique), unique, info


# --------------------------------------------------------------------------- #
# 第 2 层：执行过滤（真跑：临时目录里的真实产物 + 三道门禁）
# --------------------------------------------------------------------------- #


def _write_product(files: dict, target: Path) -> None:
    for relative, text in files.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def execution_filter(question: dict, fragment: str, timeout: int = 120) -> dict:
    """注入临时副本 -> compileall + pytest + ruff。cwd=临时目录，不写仓库。"""
    from src.nlz.gate import gate

    files = dict(_render(question))
    gates = _GATE_CACHE.get(question["id"]) or []
    host = _check_host(files)
    if host is None:
        raise RuntimeError(f"{question['id']}: 渲染结果里找不到 _check_<实体> 片段宿主")
    relative, host_text = host
    files[relative] = inject_fragment(host_text, fragment)
    staging = Path(tempfile.mkdtemp(prefix="nlz-frag-exec-"))
    try:
        _write_product(files, staging)
        result = gate(staging, gates=gates, timeout=timeout)
        return {
            "ok": result.ok,
            "layer": result.layer,
            "summary": result.summary,
            "detail": result.detail[-1200:],
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# --------------------------------------------------------------------------- #
# 第 3 层：语义过滤（LLM 打分；0.8B 当裁判，分数只是过滤器的一层）
# --------------------------------------------------------------------------- #


class ModelError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clip(text: str, limit: int = 300) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def chat(
    url: str,
    model: str,
    messages: list[dict],
    timeout: float,
    temperature: float = 0.0,
    num_predict: int = 16,
) -> dict:
    """ollama /api/chat；必须显式 think=false（thinking 模型否则 content 为空）。"""
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {"temperature": temperature, "num_predict": num_predict},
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
        raise ModelError("E_MODEL", f"ollama HTTP {error.code}: {_clip(detail) or error.reason}") from None
    except TimeoutError:
        raise ModelError("E_MODEL", f"ollama 超时（>{timeout:g}s）") from None
    except urllib.error.URLError as error:
        raise ModelError("E_MODEL", f"连不上 ollama：{error.reason}") from None
    except OSError as error:
        raise ModelError("E_MODEL", f"连不上 ollama：{error}") from None
    text = raw.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ModelError("E_MODEL", f"ollama 返回的不是 JSON：{_clip(text)}") from None
    if not isinstance(data, dict) or data.get("error"):
        raise ModelError("E_MODEL", f"ollama 报错：{_clip(text)}")
    message = data.get("message") or {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ModelError("E_MODEL", f"响应没有 message.content：{_clip(text)}")
    return {"content": content, "eval_count": data.get("eval_count"), "raw": data}


def parse_judge_score(raw: str) -> int | None:
    text = (raw or "").strip()
    if re.fullmatch(r"[0-5]", text):
        return int(text)
    match = re.search(r"([0-5])\s*/\s*5", text)
    if match:
        return int(match.group(1))
    match = re.search(r"(?:分数|得分|评分|score)\D*([0-5])", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    match = re.search(r"([0-5])", text)
    if match:
        return int(match.group(1))
    return None


def judge_prompt(question: dict, fragment: str) -> str:
    return (
        "你在审阅一段 Python 函数体。payload 是 dict。\n"
        f"需求：{question['requirement']}\n"
        "待审阅的代码：\n"
        f"{fragment}\n\n"
        "这段代码是否在语义上实现了需求？只输出一个 0 到 5 的整数（不要解释）：\n"
        "0=完全没实现 3=基本正确 5=完全正确"
    )


def semantic_filter(
    question: dict,
    fragment: str,
    url: str,
    model: str,
    timeout: float,
) -> dict:
    prompt = judge_prompt(question, fragment)
    answer = chat(url, model, [{"role": "user", "content": prompt}], timeout, 0.0, 8)
    raw = answer["content"]
    score = parse_judge_score(raw)
    return {
        "ok": score is not None and score >= SEMANTIC_MIN,
        "score": score,
        "min": SEMANTIC_MIN,
        "raw": raw,
        "code": None if score is not None and score >= SEMANTIC_MIN else (
            "S_LOW_SCORE" if score is not None else "S_UNPARSEABLE"
        ),
    }


# --------------------------------------------------------------------------- #
# 第 4 层：质量打分器（多维度加权阈值）
# --------------------------------------------------------------------------- #


def _normalize_message(text: str) -> str:
    """错误消息比对前去掉所有空白：`名称不能超过 10 个字符` 与 `名称不能超过10个字符` 等价。"""
    return re.sub(r"\s+", "", text)


def quality_score(question: dict, fragment: str, hard_info: dict, semantic: dict) -> dict:
    contract = 1.0
    if hard_info.get("lines", 0) > MAX_LINES:
        contract = 0.0
    if re.search(r"payload\s*\[", fragment):
        contract = min(contract, 0.6)  # 直接下标：PATCH 部分字段时可能 KeyError
    messages = question["messages"]
    normalized_fragment = _normalize_message(fragment)
    hits = sum(1 for message in messages if _normalize_message(message) in normalized_fragment)
    message = hits / len(messages) if messages else 0.0
    non_empty = [line.strip() for line in fragment.splitlines() if line.strip()]
    duplicated = len(non_empty) != len(set(non_empty))
    parsimony = 1.0 if (not duplicated and hard_info.get("nodes", 0) <= MAX_NODES) else 0.0
    semantic_norm = (semantic.get("score") or 0) / 5.0
    dims = {
        "exec": 1.0,
        "contract": contract,
        "message": message,
        "parsimony": parsimony,
        "semantic": semantic_norm,
    }
    total = sum(QUALITY_WEIGHTS[name] * value for name, value in dims.items())
    return {
        "ok": total >= QUALITY_THRESHOLD,
        "score": round(total, 4),
        "threshold": QUALITY_THRESHOLD,
        "weights": dict(QUALITY_WEIGHTS),
        "dims": {name: round(value, 4) for name, value in dims.items()},
        "code": None if total >= QUALITY_THRESHOLD else "Q_BELOW_THRESHOLD",
    }


# --------------------------------------------------------------------------- #
# 原始候选：确定性正解 + 定向变异
# --------------------------------------------------------------------------- #


def _flip_operators(fragment: str) -> str:
    table = [
        (">=", "\x00GE"),
        ("<=", "\x00LE"),
        ("==", "\x00EQ"),
        ("!=", "\x00NE"),
        (">", "\x00GT"),
        ("<", "\x00LT"),
    ]
    text = fragment
    for source, marker in table:
        text = text.replace(source, marker)
    mapping = {
        "\x00GE": "<",
        "\x00LE": ">",
        "\x00EQ": "!=",
        "\x00NE": "==",
        "\x00GT": "<=",
        "\x00LT": ">=",
    }
    for marker, target in mapping.items():
        text = text.replace(marker, target)
    return text


def _bad_status(fragment: str) -> str:
    return fragment.replace("HTTPException(400", "HTTPException(422")


def _empty_message(fragment: str) -> str:
    return re.sub(r'(HTTPException\(400,\s*)"[^"]*"', r'\1""', fragment)


def _wrong_message(fragment: str) -> str:
    return re.sub(r'(HTTPException\(400,\s*)"[^"]*"', r'\1"出错了"', fragment)


def _bad_raise(fragment: str) -> str:
    return re.sub(r"HTTPException\(400,", "ValueError(", fragment)


def _import(fragment: str) -> str:
    return "import json\n" + fragment


def _def_helper(fragment: str) -> str:
    return fragment + "\ndef helper():\n    return None"


def _dunder(fragment: str) -> str:
    return fragment + '\npayload.__class__.__name__ == ""'


def _redundant(fragment: str) -> str:
    lines = [line for line in fragment.splitlines() if line.strip()]
    return fragment + "\n" + "\n".join(lines[:2])


def _unsafe_subscript(fragment: str) -> str:
    return re.sub(r'payload\.get\("([^"]+)"\)', r'payload["\1"]', fragment)


def _no_not(fragment: str) -> str:
    return fragment.replace("not ", "", 1)


MUTATIONS: list[tuple[str, callable]] = [
    ("bad_status", _bad_status),
    ("empty_message", _empty_message),
    ("wrong_message", _wrong_message),
    ("bad_raise", _bad_raise),
    ("import", _import),
    ("def_helper", _def_helper),
    ("dunder", _dunder),
    ("flip_ops", _flip_operators),
    ("no_not", _no_not),
    ("redundant", _redundant),
    ("unsafe_subscript", _unsafe_subscript),
]


def synthetic_candidates(question: dict) -> list[dict]:
    out: list[dict] = []
    for index, correct in enumerate(question["correct"], start=1):
        out.append(
            {
                "question_id": question["id"],
                "label": f"correct_{index}",
                "source": "synthetic",
                "fragment": correct,
            }
        )
        for name, mutate in MUTATIONS:
            try:
                mutated = mutate(correct)
            except Exception:  # 变异器失败不算数据，跳过
                continue
            if mutated == correct:
                continue
            out.append(
                {
                    "question_id": question["id"],
                    "label": f"correct_{index}-{name}",
                    "source": "synthetic",
                    "fragment": mutated,
                }
            )
    return out


def load_extra_raw(path: str, split: str) -> list[dict]:
    source = Path(path)
    if not source.is_file():
        raise SystemExit(f"E_INPUT: 读不到 --extra-raw 文件：{source}")
    out: list[dict] = []
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            raise SystemExit(f"E_INPUT: {source}:{number} 不是合法 JSON（{error}）") from None
        qid = item.get("question_id")
        fragment = item.get("fragment")
        question = QUESTION_BY_ID.get(qid)
        if question is None or question["split"] != split:
            continue
        if not isinstance(fragment, str) or not fragment.strip():
            continue
        out.append(
            {
                "question_id": qid,
                "label": str(item.get("label") or "model"),
                "source": str(item.get("source") or "model"),
                "fragment": fragment,
            }
        )
    return out


# --------------------------------------------------------------------------- #
# 流水线主函数
# --------------------------------------------------------------------------- #


def run_pipeline(candidates: list[dict], url: str, judge_model: str, timeout: float) -> tuple[list, list, dict]:
    accepted: list[dict] = []
    rejected: list[dict] = []
    stats = {
        "raw": len(candidates),
        "hard": {"passed": 0, "rejected": 0, "reasons": {}},
        "execution": {"passed": 0, "rejected": 0, "reasons": {}},
        "semantic": {"passed": 0, "rejected": 0, "reasons": {}},
        "quality": {"passed": 0, "rejected": 0, "reasons": {}},
        "accepted": 0,
        "rejected_total": 0,
    }

    def bump(layer: str, key: str, passed: bool) -> None:
        if passed:
            stats[layer]["passed"] += 1
        else:
            stats[layer]["rejected"] += 1
            stats[layer]["reasons"][key] = stats[layer]["reasons"].get(key, 0) + 1

    for candidate in candidates:
        question = QUESTION_BY_ID[candidate["question_id"]]
        fragment = candidate["fragment"]
        record = {
            "question_id": question["id"],
            "split": question["split"],
            "label": candidate["label"],
            "source": candidate["source"],
            "fragment": fragment,
            "layers": {},
        }

        ok, codes, info = hard_filter(fragment)
        record["layers"]["hard"] = {"ok": ok, "codes": codes, "info": info}
        bump("hard", codes[0] if codes else "ok", ok)
        if not ok:
            record["reason_code"] = codes[0]
            rejected.append(record)
            continue

        execution = execution_filter(question, fragment)
        record["layers"]["execution"] = execution
        if not execution["ok"]:
            reason = "X_" + str(execution["layer"]).upper()
            record["reason_code"] = reason
            bump("execution", reason, False)
            rejected.append(record)
            continue
        bump("execution", "ok", True)

        semantic = semantic_filter(question, fragment, url, judge_model, timeout)
        record["layers"]["semantic"] = semantic
        if not semantic["ok"]:
            record["reason_code"] = semantic["code"]
            bump("semantic", semantic["code"], False)
            rejected.append(record)
            continue
        bump("semantic", "ok", True)

        quality = quality_score(question, fragment, info, semantic)
        record["layers"]["quality"] = quality
        if not quality["ok"]:
            record["reason_code"] = quality["code"]
            bump("quality", quality["code"], False)
            rejected.append(record)
            continue
        bump("quality", "ok", True)

        record["factor"] = {
            "question": question["id"],
            "label": candidate["label"],
            "source": candidate["source"],
        }
        accepted.append(record)

    stats["accepted"] = len(accepted)
    stats["rejected_total"] = len(rejected)
    return accepted, rejected, stats


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def print_stats(stats: dict, judge_model: str, accepted: list[dict], rejected: list[dict]) -> None:
    def line(label: str, layer: str) -> None:
        block = stats[layer]
        total = block["passed"] + block["rejected"]
        rate = (block["passed"] / total * 100) if total else 0.0
        reasons = ", ".join(f"{key}={value}" for key, value in sorted(block["reasons"].items())) or "-"
        print(f"{label:<10} 通过 {block['passed']:>3} / 拒绝 {block['rejected']:>3}（通过率 {rate:5.1f}%）  拒绝原因：{reasons}")

    print("=" * 78)
    print("片段过滤流水线统计")
    print("=" * 78)
    print(f"原始候选    {stats['raw']}")
    line("硬性过滤", "hard")
    line("执行过滤", "execution")
    line("语义过滤", "semantic")
    line("质量打分", "quality")
    total = stats["raw"]
    rate = (stats["accepted"] / total * 100) if total else 0.0
    print(f"{'最终 accepted':<10} {stats['accepted']} / {total}（{rate:5.1f}%），rejected {stats['rejected_total']}")
    by_question: dict[str, int] = {}
    for record in accepted:
        by_question[record["question_id"]] = by_question.get(record["question_id"], 0) + 1
    print("accepted 按题：" + ", ".join(f"{qid}={count}" for qid, count in sorted(by_question.items())))
    print(f"语义裁判模型：{judge_model}（阈值 >= {SEMANTIC_MIN}）")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="片段数据集：五层过滤流水线")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录（默认 experiments/model）")
    parser.add_argument("--extra-raw", default=None, help="额外原始候选 JSONL（例如模型输出）")
    parser.add_argument(
        "--no-extra-raw",
        action="store_true",
        help="不自动载入 experiments/model/raw-model-dev.jsonl（默认存在就载入）",
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="ollama 地址")
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE, help="语义过滤用的裁判模型")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="单次 ollama 超时秒数")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条候选（0=全部，调试用）")
    parser.add_argument("--split", choices=["dev", "heldout", "all"], default="dev",
                        help="用哪套题面生成候选（默认 dev；heldout/all 需配合 --extra-raw）")
    args = parser.parse_args(argv)

    candidates: list[dict] = []
    questions = DEV_QUESTIONS if args.split == "dev" else HELDOUT_QUESTIONS if args.split == "heldout" else QUESTIONS
    for question in questions:
        candidates.extend(synthetic_candidates(question))
    extra_path = args.extra_raw
    if extra_path is None and not args.no_extra_raw:
        default_raw = Path(args.out) / f"raw-model-{args.split if args.split != 'all' else 'dev'}.jsonl"
        if default_raw.is_file():
            extra_path = str(default_raw)
            print(f"自动载入模型原始候选：{default_raw}（用 --no-extra-raw 可关闭）")
    if extra_path:
        extra = load_extra_raw(extra_path, "dev" if args.split == "all" else args.split)
        candidates.extend(extra)
        print(f"载入 --extra-raw：{len(extra)} 条（{extra_path}）")
    if args.limit:
        candidates = candidates[: args.limit]

    if not candidates:
        raise SystemExit("E_INPUT: 没有候选可过滤")

    # 先自检模板可渲染、可注入、门禁齐全，避免每条候选都报同一个错。
    for question in DEV_QUESTIONS:
        render_status(question)

    accepted, rejected, stats = run_pipeline(candidates, args.url, args.judge_model, args.timeout)

    out = Path(args.out)
    write_jsonl(out / "accepted.jsonl", accepted)
    write_jsonl(out / "rejected.jsonl", rejected)
    (out / "dataset-stats.json").write_text(
        json.dumps(
            {
                "stats": stats,
                "semantic_min": SEMANTIC_MIN,
                "quality_threshold": QUALITY_THRESHOLD,
                "quality_weights": QUALITY_WEIGHTS,
                "max_lines": MAX_LINES,
                "allowed_names": sorted(ALLOWED_NAMES),
                "judge_model": args.judge_model,
                "dev_questions": [question["id"] for question in DEV_QUESTIONS],
                "heldout_questions": [question["id"] for question in HELDOUT_QUESTIONS],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print_stats(stats, args.judge_model, accepted, rejected)
    print(f"已写入：{out / 'accepted.jsonl'} / {out / 'rejected.jsonl'} / {out / 'dataset-stats.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
