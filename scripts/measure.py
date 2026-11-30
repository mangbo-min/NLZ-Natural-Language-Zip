"""度量「说明书 → 产物」的压缩比与边际成本。

回答两个问题：
1. 压缩成立吗？—— 说明书行数 vs 产物行数（同时看产物能不能过门禁）；
2. 改动便宜吗？—— 改说明书 1 处，产物要 diff 多少行（差分压缩的真实成本）。

用法：python scripts/measure.py [--keep]
"""

from __future__ import annotations

import difflib
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nlz.lock import write_lock  # noqa: E402
from nlz.parse import parse  # noqa: E402
from nlz.slots import load_decisions  # noqa: E402
from nlz.write import build  # noqa: E402

TEMPLATES = ROOT / "templates"
EXAMPLES = ROOT / "examples"
SKIP = {"manifest.json", "map.json"}


def spec_lines(text: str) -> int:
    count = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        count += 1
    return count


def product_files(directory: Path) -> dict:
    files = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.name in SKIP:
            continue
        if any(part in ("__pycache__", ".pytest_cache", ".ruff_cache") for part in path.parts):
            continue
        if path.suffix not in (".py", ".toml", ".html", ".ts", ".mjs", ".js", ".json", ".md"):
            continue
        try:
            files[path.relative_to(directory).as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return files


def product_lines(files: dict) -> int:
    return sum(text.count("\n") for text in files.values())


def build_case(spec_text: str, decisions, workdir: Path, name: str) -> Path:
    spec = parse(spec_text, f"{name}.nlz")
    target = workdir / name
    build(spec, name, workdir, templates_root=TEMPLATES, decisions=decisions)
    return target


def measure_examples(workdir: Path) -> list[dict]:
    cases = [
        ("todo", EXAMPLES / "todo.nlz", EXAMPLES / "decisions.json"),
        ("shop", EXAMPLES / "shop.nlz", None),
        ("fragment", EXAMPLES / "fragment.nlz", EXAMPLES / "fragment.decisions.json"),
        ("tetris", EXAMPLES / "tetris.nlz", None),
    ]
    for path in sorted((EXAMPLES / "handoff").glob("*/*.nlz")):
        sibling = path.with_suffix(".decisions.json")
        cases.append((path.stem, path, sibling if sibling.is_file() else None))

    rows = []
    for name, spec_path, decision_path in cases:
        text = spec_path.read_text(encoding="utf-8")
        decisions = load_decisions(decision_path) if decision_path else None
        # 第一次是冷构建（进程/编译器/磁盘都要热身），计时只认第二次，
        # 免得报告里出现 5.9s 这种一次性的冷启动异常值。
        times = []
        target = None
        for _ in range(2):
            shutil.rmtree(workdir / name, ignore_errors=True)
            started = time.perf_counter()
            target = build_case(text, decisions, workdir, name)
            times.append(time.perf_counter() - started)
        elapsed = times[-1]
        files = product_files(target)
        product_text = "".join(files.values())
        rows.append(
            {
                "name": name,
                "spec": spec_lines(text),
                "product": product_lines(files),
                "files": len(files),
                "ratio": product_lines(files) / max(1, spec_lines(text)),
                "char_ratio": len(product_text) / max(1, len(text)),
                "ms": elapsed * 1000,
            }
        )
    return rows


def diff_stats(before: dict, after: dict) -> tuple[int, int, int]:
    added = removed = changed = 0
    for name in sorted(set(before) | set(after)):
        old = before.get(name, "").splitlines()
        new = after.get(name, "").splitlines()
        if old == new:
            continue
        matcher = difflib.SequenceMatcher(a=old, b=new)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "replace":
                changed += max(i2 - i1, j2 - j1)
            elif tag == "delete":
                removed += i2 - i1
            elif tag == "insert":
                added += j2 - j1
    return added, removed, changed


def measure_deltas(workdir: Path) -> list[dict]:
    base = (EXAMPLES / "todo.nlz").read_text(encoding="utf-8")
    base_decisions = load_decisions(EXAMPLES / "decisions.json")
    base_dir = build_case(base, base_decisions, workdir, "delta-base")
    base_files = product_files(base_dir)

    fragments = load_decisions(EXAMPLES / "fragment.decisions.json")
    extra_field = base.replace(
        "实体 任务: id:int, title:str, done:bool=false",
        "实体 任务: id:int, title:str, done:bool=false, note:str=\"\"",
    )
    extra_rule = base.replace(
        "实体 任务: id:int, title:str, done:bool=false",
        '实体 任务: id:int, title:str, done:bool=false, note:str="备注"',
    ).replace(
        '规则 title为空 -> 400 "标题不能为空"',
        '规则 title为空 -> 400 "标题不能为空"\n规则 note为空 -> 400 "备注不能为空"',
    ).replace(
        '测试 POST /tasks 带 title="" 期望 400',
        '测试 POST /tasks 带 title="" 期望 400\n测试 POST /tasks 带 title=\"x\", note=\"\" 期望 400',
    )
    with_fragment = base.replace("槽 错误语言 = zh", "槽 错误语言 = zh\n槽 校验片段 = ?")
    other_route = load_decisions(EXAMPLES / "decisions.json")
    other_route["路由"] = "/items"

    scenarios = [
        ("加一个字段", base, base_decisions, extra_field, base_decisions, "+1 个字段（改实体行）"),
        ("加一条规则+用例", base, base_decisions, extra_rule, base_decisions, "+2 行（规则/测试各一）"),
        ("加一个片段槽", base, base_decisions, with_fragment, {**base_decisions, **fragments}, "+1 行槽 + 决策"),
        ("换路由", base, base_decisions, base, other_route, "决策改一个值"),
    ]

    rows = []
    for label, old_text, old_decisions, new_text, new_decisions, note in scenarios:
        old_dir = build_case(old_text, old_decisions, workdir, f"delta-{label}-old")
        new_dir = build_case(new_text, new_decisions, workdir, f"delta-{label}-new")
        added, removed, changed = diff_stats(product_files(old_dir), product_files(new_dir))
        spec_delta = spec_lines(new_text) - spec_lines(old_text)
        rows.append(
            {
                "label": label,
                "spec_delta": spec_delta,
                "added": added,
                "removed": removed,
                "changed": changed,
                "note": note,
            }
        )
    return rows


def main() -> int:
    workdir = Path(tempfile.mkdtemp(prefix="nlz-measure-"))
    try:
        write_lock(TEMPLATES, workdir / "templates.lock")
        examples = measure_examples(workdir)
        deltas = measure_deltas(workdir)

        print("## 压缩比（说明书 → 产物，产物均已过门禁）\n")
        print("| 样例 | 说明书行 | 产物行 | 行压缩比 | 字符压缩比 | 产物文件 | 构建耗时 |")
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for row in examples:
            print(
                f"| {row['name']} | {row['spec']} | {row['product']} | "
                f"{row['ratio']:.1f}× | {row['char_ratio']:.1f}× | {row['files']} | {row['ms'] / 1000:.2f}s |"
            )

        print("\n## 边际成本（改说明书，产物 diff）\n")
        print("| 改动 | 说明书 Δ行 | 产物 +行 | 产物 −行 | 产物 改动行 |")
        print("| --- | ---: | ---: | ---: | ---: |")
        for row in deltas:
            print(
                f"| {row['label']} | {row['spec_delta']:+d} | {row['added']} | "
                f"{row['removed']} | {row['changed']} |"
            )
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
