#!/usr/bin/env python3
"""量模型生成耗时：字母槽（只回一个字母）与片段槽（写 4 行函数体）。

只有模型真被调用的那一步才计时：
- 字母槽：`nlz.model.ask_letter`（进程内热身后逐次）
- 片段槽：`nlz.model.ask_fragment`（热身一次加载模型，再逐题）
进程启动（~0.17s）与门禁（0.9–1.2s）另算，见 scripts/steps.py。

用法：python scripts/llm_time.py   （需要 ollama；模型在 OLLAMA_MODELS 里）
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from nlz import model as client  # noqa: E402
from nlz.slots import requests_for  # noqa: E402

URL = "http://127.0.0.1:11434"
LETTERS = {



    "todo": "examples/decisions.json",
    "ledger": "examples/handoff/ledger/ledger.decisions.json",
    "readings": "examples/handoff/readings/readings.decisions.json",
}


def meta_for(stack: str) -> dict:
    from nlz.expand import read_meta, resolve

    return read_meta(resolve(stack, ROOT / "templates"))


def choice_requests(stack: str, spec_name: str) -> list:
    meta = meta_for(stack)
    return [req for req in requests_for(meta) if req.type == "choice"]


def time_calls(fn, rounds: int = 3):
    times = []
    for _ in range(rounds):
        started = time.perf_counter()
        fn()
        times.append(time.perf_counter() - started)
    return times


def main() -> int:
    py = sys.executable

    # 1) 字母槽：三种委托槽 × 两个模型，进程内热身后逐次计时
    print("== 字母槽（只回一个字母）==")
    print(f"{'模型':<18}{'题目':<10}{'三次耗时(s)':<28}{'中位':>8}")
    letter_rows = []
    for model in ("qwen3.5-wsp:0.8b", "nlz-slot:v2"):
        for name, stack in (("路由", "py/fastapi/sqlite"),):
            requests = choice_requests(stack, name)
            request = next(req for req in requests if req.name == "路由")
            times = time_calls(lambda: client.ask_letter(request, url=URL, model=model))
            median = statistics.median(times)
            letter_rows.append((model, request.name, times, median))
            print(f"{model:<18}{request.name:<10}{str([round(t, 2) for t in times]):<28}{median:>7.2f}s")

    # 2) 片段槽：用 frag_probe 的 JSON（一次真实跑题集），统计每题耗时
    print("\n== 片段槽（写 4 行以内的函数体，held-out 12 题）==")
    import frag_dataset as fd  # noqa: E402

    meta = meta_for("py/fastapi/sqlite")
    fragment = next(req for req in requests_for(meta) if req.type == "fragment")
    for model in ("qwen3.5-wsp:0.8b", "nlz-frag:v1"):
        # 先热身一次（加载模型），再逐题计时
        warm = time.perf_counter()
        client.ask_fragment(fragment, url=URL, model=model, context="实体 Item：name:str", hint=None)
        warm = time.perf_counter() - warm
        times = []
        for question in fd.HELDOUT_QUESTIONS[:6]:
            started = time.perf_counter()
            client.ask_fragment(fragment, url=URL, model=model, context=fd.prompt_for(question), hint=None)
            times.append(time.perf_counter() - started)
        times.sort()
        print(
            f"{model:<18} 热身 {warm:5.2f}s | 6 题 {[round(t, 2) for t in times]} "
            f"中位 {statistics.median(times):.2f}s 最快 {times[0]:.2f}s 最慢 {times[-1]:.2f}s"
        )
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
