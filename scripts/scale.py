#!/usr/bin/env python3
"""体量实验：N 个实体 → 说明书 → 真构建（含门禁）→ 量耗时、产物、覆盖率、压缩比。

为什么要它：NLZ 的价值主张是「小说明书生成大产物」，那就必须给出**体量曲线**，
而不只是拿 todo 这种 20 行的样例说话。这里把「实体数」当自变量：

    python scripts/scale.py                 # 默认 1/4/12/30/60/120
    python scripts/scale.py --counts 30     # 只跑 30 个实体
    python scripts/scale.py --emit examples/large.nlz --counts 30   # 只落说明书，不构建

三个口径：
- 构建秒：build 全流程（展开 + 门禁 compile/pytest/ruff）。
- 产物行：代码产物总行数，**不含 map.json**（那是元数据，不参与压缩比）。
- 压缩比：代码产物字符数 / 说明书字符数；固定模板开销会被小说明书摊薄，
  所以这个数随体量下降是正常的（见 docs/ACCURACY.md 第 7 节）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
SKIP = {"__pycache__", ".pytest_cache"}


def make_spec(count: int) -> str:
    """一份 N 实体的说明书：每实体 5 字段 + 1 规则 + 4 测试。"""
    entities = [f"资源{index:02d}" for index in range(count)]
    lines = ["包 scale", "栈 py/fastapi/sqlite", "用 crud-fa@1"]
    for name in entities:
        lines.append(f'实体 {name}: id:int, title:str, note:str="n", amount:int=0, active:bool=false')
    for index, name in enumerate(entities):
        lines.append(f"路由 {name} = /r{index:02d}")
    lines.append("槽 错误语言 = zh")
    for name in entities:
        lines.append(f'规则 {name}.title为空 -> 400 "{name}标题不能为空"')
    for index, name in enumerate(entities):
        route = f"/r{index:02d}"
        lines.append(f'测试 {name} POST {route} 带 title="a" 期望 201')
        lines.append(f'测试 {name} POST {route} 带 title="" 期望 400')
        lines.append(f"测试 {name} GET {route} 期望 200")
        lines.append(f"测试 {name} GET {route}/999 期望 404")
    return "\n".join(lines) + "\n"


def run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PY, "-m", "nlz", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )


def product_files(out: Path) -> list[Path]:
    return sorted(
        path
        for path in out.rglob("*")
        if path.is_file()
        and not any(part in SKIP for part in path.parts)
        and path.suffix != ".db"
        and path.name not in ("map.json", "manifest.json")  # 元数据不算代码产物
    )


def measure(count: int, work: Path) -> dict | None:
    spec_path = work / f"scale-{count}.nlz"
    text = make_spec(count)
    spec_path.write_text(text, encoding="utf-8")
    out = work / f"out-{count}"
    shutil.rmtree(out, ignore_errors=True)
    started = time.time()
    done = run(["build", str(spec_path), "-o", str(out)])
    elapsed = round(time.time() - started, 2)
    if done.returncode != 0:
        print(f"{count:>4}  构建失败：{(done.stderr or done.stdout).strip().splitlines()[:1]}")
        return None
    files = product_files(out)
    texts = [path.read_text(encoding="utf-8") for path in files]
    lines = sum(text.count("\n") for text in texts)
    chars = sum(len(text) for text in texts)
    audit_run = run(["audit", "--out", str(out), "--sample", "1"])
    audit_line = (audit_run.stdout or "").strip().splitlines()
    audit_ok = audit_run.returncode == 0 and audit_line[:1] and audit_line[0].startswith("ok:")
    coverage = audit_line[0] if audit_line else "audit 失败"
    return {
        "entities": count,
        "spec_lines": text.count("\n"),
        "seconds": elapsed,
        "lines": lines,
        "files": len(files),
        "coverage": coverage,
        "audit_ok": bool(audit_ok),
        "ratio": chars / len(text),
        "map_bytes": (out / "map.json").stat().st_size,
    }


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="体量实验：N 实体 → 说明书 → 构建 → 量指标")
    parser.add_argument("--counts", default="1,4,12,30,60,120", help="逗号分隔的实体数")
    parser.add_argument("--work", default=".tmp/scale", help="工作目录（放说明书与产物）")
    parser.add_argument("--emit", help="只把指定体量的说明书写到这个路径，然后退出")
    args = parser.parse_args(argv)

    if args.emit:
        counts = [piece for piece in args.counts.split(",") if piece.strip()]
        if len(counts) != 1:
            parser.error("--emit 一次只写一份说明书：把 --counts 收成一个数")
        target = Path(args.emit)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(make_spec(int(counts[0])), encoding="utf-8")
        print(f"已写入 {target}")
        return 0

    work = ROOT / args.work
    work.mkdir(parents=True, exist_ok=True)
    counts = [int(piece) for piece in args.counts.split(",") if piece.strip()]
    print(f"{'实体':>4} {'说明书行':>7} {'构建秒':>7} {'产物行':>7} {'文件':>4} {'压缩比':>7}  audit")
    failed = 0
    for count in counts:
        row = measure(count, work)
        if row is None:
            failed += 1
            continue
        print(
            f"{row['entities']:>4} {row['spec_lines']:>7} {row['seconds']:>7} "
            f"{row['lines']:>7} {row['files']:>4} {row['ratio']:>6.1f}x  {row['coverage']}"
        )
        if not row["audit_ok"]:
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
