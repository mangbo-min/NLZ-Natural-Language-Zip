#!/usr/bin/env python3
"""把一次 build 拆开：每个阶段实测耗时（3 轮取中位）。

用法：
    python scripts/steps.py                      # 默认拆 examples/tetris.nlz
    python scripts/steps.py examples/todo.nlz    # 换样例

口径：按 write.build 的顺序逐段 perf_counter 量：解析 → 锁 → 展开 → 暂存写盘 →
每道门禁 → 清缓存 → 改名；另外单量 python 启动 + import 的固定开销。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "src"))

from nlz.expand import build_map, expand, read_meta, resolve  # noqa: E402
from nlz.gate import _materialize  # noqa: E402
from nlz.lock import LOCK_NAME, load as load_lock, verify as verify_lock  # noqa: E402
from nlz.parse import parse  # noqa: E402
from nlz.write import _drop_caches  # noqa: E402

SPEC = ROOT / sys.argv[1] if len(sys.argv) > 1 else ROOT / "examples" / "tetris.nlz"
TEMPLATES = ROOT / "templates"


def once() -> dict:
    rows: dict[str, float] = {}
    text = SPEC.read_text(encoding="utf-8")

    t = time.perf_counter()
    spec = parse(text, str(SPEC))
    rows["parse"] = time.perf_counter() - t

    t = time.perf_counter()
    template_dir = resolve(spec.stack, TEMPLATES)
    meta = read_meta(template_dir)
    rows["resolve+meta"] = time.perf_counter() - t

    t = time.perf_counter()
    lock = load_lock(ROOT / LOCK_NAME)
    verify_lock(template_dir, TEMPLATES, lock)
    rows["lock load+verify"] = time.perf_counter() - t

    import hashlib

    lock_id = hashlib.sha256((ROOT / LOCK_NAME).read_bytes()).hexdigest()[:12]
    t = time.perf_counter()
    expanded = expand(spec, template_dir, None, lock_id=lock_id)
    rows["expand(render)"] = time.perf_counter() - t

    t = time.perf_counter()
    map_data = build_map(spec, expanded, template_dir.name)
    rows["build_map"] = time.perf_counter() - t

    staging = Path(tempfile.mkdtemp(prefix=".nlz-step-", dir=str(ROOT)))
    try:
        t = time.perf_counter()
        for relative, rendered in expanded.files.items():
            path = staging / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered.text, encoding="utf-8", newline="\n")
        (staging / "map.json").write_text(
            json.dumps(map_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        rows["write staging"] = time.perf_counter() - t

        env = dict(**__import__("os").environ)
        env["PYTHONDONTWRITEBYTECODE"] = ""
        for spec_gate in expanded.gates or []:
            name = str(spec_gate.get("name"))
            argv = _materialize([str(part) for part in spec_gate.get("command")])
            t = time.perf_counter()
            done = subprocess.run(
                argv, cwd=staging, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=300, env=env,
            )
            rows[f"gate:{name}"] = time.perf_counter() - t
            assert done.returncode == 0, (name, done.stdout, done.stderr)

        t = time.perf_counter()
        _drop_caches(staging)
        rows["drop caches"] = time.perf_counter() - t

        target = ROOT / ".tmp" / "steps-out"
        shutil.rmtree(target, ignore_errors=True)
        t = time.perf_counter()
        staging.rename(target)
        rows["rename"] = time.perf_counter() - t
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return rows


def timed(cmd: list[str], target: Path | None = None) -> float:
    if target is not None:
        shutil.rmtree(target, ignore_errors=True)
    t = time.perf_counter()
    done = subprocess.run(cmd, capture_output=True, cwd=ROOT, text=True, encoding="utf-8", errors="replace")
    elapsed = time.perf_counter() - t
    if done.returncode != 0:
        raise SystemExit(f"构建失败：{done.stderr[:300]}")
    return elapsed


def main() -> int:
    # 解释器 + import + argparse 的固定开销：端到端里这是第一段（用 check 量，解析本身不到 1ms）
    startup = min(timed([sys.executable, "-m", "nlz", "check", str(SPEC)]) for _ in range(3))
    target = ROOT / ".tmp" / "steps-e2e"
    e2e = sorted(timed([sys.executable, "-m", "nlz", "build", str(SPEC), "-o", ".tmp/steps-e2e"], target) for _ in range(3))

    rounds = [once() for _ in range(3)]
    keys = list(rounds[0])
    median = {key: sorted(row[key] for row in rounds)[1] for key in keys}
    total = sum(median.values())

    print(f"端到端 `python -m nlz build` 三次: {[round(x, 2) for x in e2e]} 中位 {round(e2e[1], 2)}s")
    print(f"其中 `python -m nlz check`（启动+import+argparse+解析）: {startup * 1000:.0f} ms")
    print()
    print(f"{'阶段':<22}{'中位耗时':>10}{'占比':>8}")
    for key in keys:
        value = median[key]
        print(f"{key:<22}{value * 1000:>8.0f} ms{value / total * 100:>7.0f}%")
    print(f"{'合计（不含解释器启动）':<22}{total * 1000:>8.0f} ms")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
