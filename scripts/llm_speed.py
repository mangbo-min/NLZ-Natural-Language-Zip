#!/usr/bin/env python3
"""量模型的「输出速度」：输出 token/秒、输入处理 token/秒。

直接读 ollama /api/chat 返回的 eval_count / eval_duration（ns），不用总耗时反推
——总耗时含模型加载、排队、网络。`think` 显式关掉（和管线一致），否则思考 token 会淹没结果。

用法：python scripts/llm_speed.py   （需要 ollama + OLLAMA_MODELS 里有模型）
"""

from __future__ import annotations

import json
import statistics
import sys
import urllib.request
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

URL = "http://127.0.0.1:11434"


def chat(model: str, prompt: str, num_predict: int) -> dict:
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            # 探针/管线都显式关掉思考；不关会先吐 240 个 token 的思考，速度就没意义
            "think": False,
            "options": {"temperature": 0, "num_predict": num_predict},
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        URL + "/api/chat", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def speed(payload: dict) -> dict:
    eval_count = payload.get("eval_count") or 0
    eval_ns = payload.get("eval_duration") or 0
    prompt_count = payload.get("prompt_eval_count") or 0
    prompt_ns = payload.get("prompt_eval_duration") or 0
    total_ns = payload.get("total_duration") or 0
    return {
        "out_tokens": eval_count,
        "out_tps": eval_count / (eval_ns / 1e9) if eval_ns else 0.0,
        "in_tokens": prompt_count,
        "in_tps": prompt_count / (prompt_ns / 1e9) if prompt_ns else 0.0,
        "total_s": total_ns / 1e9,
    }


def main() -> int:
    from nlz.expand import read_meta, resolve
    from nlz.model import fragment_prompt, letter_prompt
    from nlz.slots import requests_for

    import frag_dataset as fd  # 放在 nlz 之后：它会把仓库根插到 sys.path[0]，别让根部的 nlz.py 垫片抢先

    meta = read_meta(resolve("py/fastapi/sqlite", ROOT / "templates"))
    fragment = next(req for req in requests_for(meta) if req.type == "fragment")
    letter = next(req for req in requests_for(meta) if req.type == "choice")

    print("== 字母槽（应当只输出 1–2 个 token）==")
    for model in ("qwen3.5-wsp:0.8b", "nlz-slot:v2"):
        row = speed(chat(model, letter_prompt(letter), 8))
        print(
            f"{model:<18} 输出 {row['out_tokens']:>2} token | 输出 {row['out_tps']:>6.0f} tok/s "
            f"| 输入 {row['in_tps']:>5.0f} tok/s | 端到端 {row['total_s']:.2f}s"
        )

    print("\n== 片段槽（4 行函数体，12 题 held-out）==")
    for model in ("qwen3.5-wsp:0.8b", "nlz-frag:v1"):
        rows = []
        for question in fd.HELDOUT_QUESTIONS:
            # 用探针真实题面（fd.prompt_for），模型会自然收尾，不会跑满 240
            rows.append(speed(chat(model, fd.prompt_for(question), 240)))
        tps = sorted(row["out_tps"] for row in rows)
        tokens = [row["out_tokens"] for row in rows]
        total = sorted(row["total_s"] for row in rows)
        print(
            f"{model:<18} 输出 {min(tokens)}–{max(tokens)} token/题（中位 {statistics.median(tokens):.0f}）"
            f" | 输出 {tps[0]:.0f}–{tps[-1]:.0f} tok/s（中位 {statistics.median(tps):.0f}）"
            f" | 端到端中位 {statistics.median(total):.2f}s"
        )
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
