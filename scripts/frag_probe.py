#!/usr/bin/env python3
"""片段探针：对指定模型逐题出题 -> 抽片段 -> 过同一套过滤 -> pass@1 表。

出题 prompt 与 frag_dataset.py 共用（`prompt_for`），保证基线/特调收到逐字相同的题面；
模型侧差异只来自 SYSTEM / few-shot / 采样参数（由 Modelfile 决定）。

「抽片段」= 约束解码的兜底：模型只给文本 API（ollama /api/chat 不暴露 logits / grammar），
所以这里做的是确定性的输出后投影 —— 用 AST 当文法，从回答里找出最长的、
能被 `ast.parse("def _check(payload): ...")` 接受、且含 `raise HTTPException(...)` 的代码块。
不重试、不猜：一次出题一次裁决，抽出什么就过滤什么。

pass@1 的口径（两栏都给，不混着说）：
- pass_exec：硬性过滤 + 执行过滤（compileall / pytest / ruff）通过 —— 这是「真能过门禁」；
- pass_full：再叠加语义过滤 + 质量打分器通过 —— 这是用户指定的五层全过。

用法：
    python scripts/frag_probe.py --model qwen3.5-wsp:0.8b --split heldout
    python scripts/frag_probe.py --model nlz-frag:v1 --split heldout --json experiments/model/probe-tuned-heldout.json
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import textwrap
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import frag_dataset as fd

ROOT = fd.ROOT
DEFAULT_OUT = fd.DEFAULT_OUT
DEFAULT_MODEL = "qwen3.5-wsp:0.8b"

DEF_LINE = re.compile(r"^\s*(?:async\s+)?def\s+_check\s*\([^)]*\)\s*(?:->\s*[^:]+)?\s*:\s*$")
RETURN_TAIL = re.compile(r"^return\s*(?:None|payload)?\s*$")
FENCE = re.compile(r"```([A-Za-z0-9_+.-]*)\s*\n(.*?)```", re.S)


# --------------------------------------------------------------------------- #
# 约束解码兜底：AST 当文法，从自由文本里投影出函数体
# --------------------------------------------------------------------------- #


def _parse_body(piece: str):
    try:
        return ast.parse(
            "def _check(payload: dict) -> None:\n" + textwrap.indent(textwrap.dedent(piece), "    ")
        )
    except SyntaxError:
        return None


def _has_http_raise(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            func = node.exc.func
            if isinstance(func, ast.Name) and func.id == "HTTPException":
                return True
    return False


def _strip_tail(lines: list[str]) -> list[str]:
    """去掉模型爱加的包装行：末尾单独的 return / return None / return payload。"""
    trimmed = list(lines)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()
    while len(trimmed) > 1 and RETURN_TAIL.match(trimmed[-1].strip()):
        trimmed.pop()
        while trimmed and not trimmed[-1].strip():
            trimmed.pop()
    return trimmed


def _candidates(text: str):
    sources: list[tuple[str, str]] = []
    for match in FENCE.finditer(text):
        sources.append(("fenced", match.group(2)))
    sources.append(("raw", text))
    for mode, block in sources:
        lines = block.split("\n")
        for start in range(len(lines)):
            sub = lines[start:]
            while sub and sub[0].strip().startswith("```"):
                sub = sub[1:]
            if not sub:
                continue
            if DEF_LINE.match(sub[0]):
                sub = sub[1:]
            sub = _strip_tail(sub)
            if not sub:
                continue
            for end in range(len(sub), 0, -1):
                piece = "\n".join(sub[:end])
                if not piece.strip():
                    continue
                tree = _parse_body(piece)
                if tree is None:
                    continue
                yield mode, start, end, piece, tree, _has_http_raise(tree)


def constrained_extract(raw: str) -> dict:
    """从自由回答里投影出函数体。返回原始片段、投影方式、行号窗口。"""
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    best_with_raise = None
    best_any = None
    for mode, start, end, piece, tree, has_raise in _candidates(text):
        non_empty = len([line for line in piece.splitlines() if line.strip()])
        key = (non_empty, -start, 1 if mode == "fenced" else 0, end)
        if has_raise and (best_with_raise is None or key > best_with_raise[0]):
            best_with_raise = (key, mode, start, end, piece)
        if best_any is None or key > best_any[0]:
            best_any = (key, mode, start, end, piece)
    chosen = best_with_raise or best_any
    if chosen is None:
        cleaned = textwrap.dedent(text.strip("\n"))
        return {
            "fragment": cleaned,
            "mode": "no_parse",
            "start": 0,
            "end": 0,
            "lines": len([line for line in cleaned.splitlines() if line.strip()]),
            "has_http_raise": False,
        }
    _, mode, start, end, piece = chosen
    fragment = textwrap.dedent(piece).strip("\n")
    return {
        "fragment": fragment,
        "mode": mode if fragment else "empty",
        "start": start,
        "end": end,
        "lines": len([line for line in fragment.splitlines() if line.strip()]),
        "has_http_raise": bool(best_with_raise),
    }


# --------------------------------------------------------------------------- #
# ollama 模型元信息
# --------------------------------------------------------------------------- #


def model_digest(url: str, model: str) -> dict:
    request = urllib.request.Request(url.rstrip("/") + "/api/tags", method="GET")
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    for item in data.get("models") or []:
        if item.get("name") == model or item.get("model") == model:
            return {
                "name": item.get("name"),
                "digest": item.get("digest"),
                "size": item.get("size"),
                "modified_at": item.get("modified_at"),
                "details": item.get("details"),
            }
    return {"name": model, "digest": None}


def select_questions(split: str) -> list[dict]:
    if split == "dev":
        return fd.DEV_QUESTIONS
    if split == "heldout":
        return fd.HELDOUT_QUESTIONS
    return fd.QUESTIONS


# --------------------------------------------------------------------------- #
# 单题探针
# --------------------------------------------------------------------------- #


def probe_question(
    question: dict,
    url: str,
    model: str,
    temperature: float,
    num_predict: int,
    timeout: float,
    judge_model: str,
) -> dict:
    prompt = fd.prompt_for(question)
    started = time.time()
    answer = fd.chat(
        url,
        model,
        [{"role": "user", "content": prompt}],
        timeout,
        temperature,
        num_predict,
    )
    elapsed = round(time.time() - started, 2)
    extraction = constrained_extract(answer["content"])
    fragment = extraction["fragment"]
    hard_ok, hard_codes, hard_info = fd.hard_filter(fragment)
    row = {
        "question_id": question["id"],
        "split": question["split"],
        "prompt": prompt,
        "raw": answer["content"],
        "elapsed_s": elapsed,
        "eval_count": answer.get("eval_count"),
        "extraction": extraction,
        "fragment": fragment,
        "hard": {"ok": hard_ok, "codes": hard_codes, "info": hard_info},
        "execution": None,
        "semantic": None,
        "quality": None,
        "pass_exec": False,
        "pass_full": False,
    }
    if not hard_ok:
        return row
    execution = fd.execution_filter(question, fragment)
    row["execution"] = execution
    row["pass_exec"] = bool(execution["ok"])
    if not row["pass_exec"]:
        return row
    semantic = fd.semantic_filter(question, fragment, url, judge_model, timeout)
    row["semantic"] = semantic
    if semantic["ok"]:
        row["quality"] = fd.quality_score(question, fragment, hard_info, semantic)
    row["pass_full"] = bool(semantic["ok"] and row["quality"] and row["quality"]["ok"])
    return row


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #


def _slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", model)


def print_table(rows: list[dict], model: str, split: str) -> None:
    print("=" * 92)
    print(f"frag_probe  model={model}  split={split}  questions={len(rows)}")
    print("=" * 92)
    header = f"{'题目':<26} {'exec':<5} {'full':<5} {'硬性':<5} {'执行':<6} {'语义':<5} {'质量':<6} {'行数':<4} 首行"
    print(header)
    print("-" * 92)
    for row in rows:
        hard = "ok" if row["hard"]["ok"] else ",".join(row["hard"]["codes"])
        execution = "-"
        if row["execution"] is not None:
            execution = "ok" if row["execution"]["ok"] else str(row["execution"]["layer"])
        semantic = "-" if row["semantic"] is None else str(row["semantic"]["score"])
        quality = "-" if row["quality"] is None else f"{row['quality']['score']:.2f}"
        first = next((line.strip() for line in row["fragment"].splitlines() if line.strip()), "")
        print(
            f"{row['question_id']:<26} {str(row['pass_exec']):<5} {str(row['pass_full']):<5} "
            f"{hard:<5} {execution:<6} {semantic:<5} {quality:<6} {row['extraction']['lines']:<4} {first[:32]}"
        )
    total = len(rows)
    exec_pass = sum(1 for row in rows if row["pass_exec"])
    full_pass = sum(1 for row in rows if row["pass_full"])
    hard_pass = sum(1 for row in rows if row["hard"]["ok"])
    extracted = sum(1 for row in rows if row["extraction"]["mode"] not in ("no_parse", "empty"))
    print("-" * 92)
    print(
        f"汇总：pass@1(exec) = {exec_pass}/{total} = {exec_pass / total:.3f}    "
        f"五层全过 = {full_pass}/{total} = {full_pass / total:.3f}"
    )
    print(f"      硬性过滤通过 {hard_pass}/{total}    约束解码投影成功 {extracted}/{total}")
    print(f"      平均耗时 {sum(row['elapsed_s'] for row in rows) / total:.2f}s/题")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="片段探针：pass@1（按题 + 汇总）")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--url", default=fd.DEFAULT_URL)
    parser.add_argument("--split", default="heldout", choices=("dev", "heldout", "all"))
    parser.add_argument("--judge-model", default=fd.DEFAULT_JUDGE, help="语义过滤/质量打分用的裁判模型")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="JSON 输出目录")
    parser.add_argument("--json", default=None, help="显式指定 JSON 输出路径")
    parser.add_argument("--dump-raw", default=None, help="把抽出的片段写成 JSONL（给 frag_dataset --extra-raw）")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--num-predict", type=int, default=240)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（0=全部）")
    args = parser.parse_args(argv)

    questions = select_questions(args.split)
    if args.limit:
        questions = questions[: args.limit]
    if not questions:
        raise SystemExit("E_INPUT: 没有题目")

    digest = model_digest(args.url, args.model)
    rows = []
    for index, question in enumerate(questions, start=1):
        print(f"[{index}/{len(questions)}] {question['id']} ...", flush=True)
        rows.append(
            probe_question(
                question,
                args.url,
                args.model,
                args.temperature,
                args.num_predict,
                args.timeout,
                args.judge_model,
            )
        )

    total = len(rows)
    summary = {
        "model": args.model,
        "model_meta": digest,
        "split": args.split,
        "n": total,
        "pass_exec": sum(1 for row in rows if row["pass_exec"]),
        "pass_full": sum(1 for row in rows if row["pass_full"]),
        "hard_pass": sum(1 for row in rows if row["hard"]["ok"]),
        "extraction_ok": sum(1 for row in rows if row["extraction"]["mode"] not in ("no_parse", "empty")),
        "temperature": args.temperature,
        "num_predict": args.num_predict,
        "judge_model": args.judge_model,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    summary["pass_at_1_exec"] = round(summary["pass_exec"] / total, 4)
    summary["pass_at_1_full"] = round(summary["pass_full"] / total, 4)
    payload = {"summary": summary, "questions": rows}

    json_path = Path(args.json) if args.json else Path(args.out) / f"probe-{_slug(args.model)}-{args.split}.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    if args.dump_raw:
        dump_path = Path(args.dump_raw)
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        with dump_path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                if not row["fragment"].strip():
                    continue
                handle.write(
                    json.dumps(
                        {
                            "question_id": row["question_id"],
                            "split": row["split"],
                            "fragment": row["fragment"],
                            "raw": row["raw"],
                            "source": f"model:{args.model}",
                            "label": f"model-{row['question_id']}",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        print(f"已写入原始候选：{dump_path}")

    print_table(rows, args.model, args.split)
    print(f"JSON：{json_path}")
    if digest.get("digest"):
        print(f"模型 digest：{digest['digest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
