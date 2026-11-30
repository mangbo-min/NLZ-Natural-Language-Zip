#!/usr/bin/env python3
"""准确性基准：四道轴，全部给数字，不给形容词。

1. 可复现（确定性）：同一份说明书 + 同一份决策，构建两遍，产物是否逐字节相同？
   —— 这是「模板展开」与「模型生成」的根本分界；不一致就说明有隐藏输入。
2. 门禁（真跑）：构建成功是否等于模板声明的每道门禁都真跑过、真通过？
   —— 口径：build 返回 0；build 内部按 meta.json 的 gates 顺序执行，任一失败即 E_GATE。
3. 溯源（可校验）：map.json 是否把产物每一行都指回说明书某一行？
   —— 用 `nlz audit` 数，不看自我声明。
4. 拒错（宁失败不静默错）：坏说明书 / 被篡改的模板 / 被手改的产物，是否被拒在正确位置？
   —— 解析错要比对「文件:行号 + 关键词」，语义错要比对 code。

模型侧的准确性（片段 pass@1、字母槽合规率）不在这里：它需要 ollama，
由 scripts/frag_probe.py 单独测，两者结果一起写进 docs/ACCURACY.md。

用法：
    python scripts/accuracy.py [--json .tmp/accuracy.json] [--case todo ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
WORK = ROOT / ".tmp" / "accuracy"

# 产物里的门禁残留物（pytest 缓存、字节码、临时库）不参与确定性比对。
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".git"}
SKIP_SUFFIX = {".db"}

CASES = [
    ("todo", "examples/todo.nlz", "examples/decisions.json"),
    ("shop", "examples/shop.nlz", None),
    ("fragment", "examples/fragment.nlz", "examples/fragment.decisions.json"),
    ("tetris", "examples/tetris.nlz", None),
    ("handoff-ledger", "examples/handoff/ledger/ledger.nlz", "examples/handoff/ledger/ledger.decisions.json"),
    ("handoff-books", "examples/handoff/books/books.nlz", "examples/handoff/books/books.decisions.json"),
    ("handoff-readings", "examples/handoff/readings/readings.nlz", "examples/handoff/readings/readings.decisions.json"),
]

BASE_SPEC = """\
包 acc
栈 py/fastapi/sqlite
实体 任务: 标题:str, 完成:bool=False
路由 任务 = /todos
规则 任务.标题为空 -> 400 "标题不能为空"
测试 任务 POST /todos 带 标题="" 期望 400
测试 任务 POST /todos 带 标题=买菜 期望 201
槽 错误语言 = zh
""".splitlines()

# (名字, 行号 1-based, 新行内容, 期望关键词)；行号为 0 表示追加到末尾。
PARSE_NEGATIVES = [
    ("实体没有字段", 3, "实体 任务:", "至少要有一个字段"),
    ("字段类型不认", 3, "实体 任务: 标题:text", "只认 int/str/bool/float"),
    ("字段重复", 3, "实体 任务: 标题:str, 标题:int", "重复"),
    ("字段缺类型", 3, "实体 任务: 标题", "缺少类型"),
    ("规则字段不存在", 5, '规则 任务.不存在为空 -> 400 "x"', "不存在的字段"),
    ("规则类型不是 str", 5, '规则 任务.完成为空 -> 400 "x"', "只支持 str 字段"),
    ("路由实体不存在", 4, "路由 不存在 = /x", "不存在"),
    ("测试字段不存在", 7, "测试 任务 POST /todos 带 不存在=1 期望 201", "不存在的字段"),
    ("测试值类型不符", 7, "测试 任务 POST /todos 带 完成=abc 期望 201", "与字段类型"),
    ("槽重复", 0, "槽 错误语言 = en", "重复"),
    ("包写两次", 0, "包 另一个", "只能写一次"),
]


def run(args: list[str], timeout: float = 600, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    # cwd 不是仓库根时（模板锁用例）也要能 import nlz：显式补 src。
    env["PYTHONPATH"] = str(ROOT / "src") + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return subprocess.run(
        [PY, "-m", "nlz", *args],
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def snapshot(directory: Path) -> dict[str, str]:
    """目录里所有产物的 相对路径 -> sha256；跳过门禁残留。"""
    hashes: dict[str, str] = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix in SKIP_SUFFIX:
            continue
        hashes[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def build(spec: str, out: Path, decisions: str | None, templates: str | None = None) -> subprocess.CompletedProcess:
    args = ["build", spec, "-o", str(out)]
    if decisions:
        args += ["--decisions", decisions]
    if templates:
        args += ["--templates-root", templates]
    return run(args)


def check_determinism(name: str, spec: str, decisions: str | None) -> dict:
    first = WORK / f"{name}-a"
    second = WORK / f"{name}-b"
    shutil.rmtree(first, ignore_errors=True)
    shutil.rmtree(second, ignore_errors=True)
    started = time.time()
    one = build(spec, first, decisions)
    two = build(spec, second, decisions)
    elapsed = round(time.time() - started, 2)
    result = {
        "case": name,
        "ok": False,
        "gate_ok": one.returncode == 0 and two.returncode == 0,
        "files": 0,
        "elapsed": elapsed,
        "error": None,
        "differing": [],
    }
    if one.returncode != 0 or two.returncode != 0:
        failed = one if one.returncode != 0 else two
        result["error"] = (failed.stderr or failed.stdout).strip().splitlines()[:3]
        return result
    left, right = snapshot(first), snapshot(second)
    differing = sorted(set(left) ^ set(right)) + sorted(k for k in set(left) & set(right) if left[k] != right[k])
    result.update(ok=not differing, files=len(left), differing=differing[:10])
    return result


def audit_case(name: str, out: Path) -> dict:
    done = run(["audit", "--out", str(out), "--sample", "3"])
    text = (done.stdout or "") + (done.stderr or "")
    coverage = re.search(r"可追溯\s*(\d+)\s*行[（(]([\d.]+)%", text)
    total = re.search(r"文件\s*/\s*(\d+)\s*行", text)
    fixed = re.search(r"模板固定行\s*(\d+)", text)
    mapped = int(coverage.group(1)) if coverage else 0
    lines = int(total.group(1)) if total else 0
    # 退出码必须为 0：audit 会把「来源不明/行数对不上」放进 problems 并以 1 退出。
    # 只盯覆盖率百分比会造成假绿（曾经在 ts 栈上：覆盖率 100% 但 audit 实际 FAIL）。
    return {
        "case": name,
        "ok": done.returncode == 0 and mapped == lines and lines > 0,
        "mapped": mapped,
        "lines": lines,
        "coverage": float(coverage.group(2)) if coverage else 0.0,
        "fixed": int(fixed.group(1)) if fixed else 0,
        "rc": done.returncode,
        "raw": text.strip().splitlines()[:2],
    }


def parse_negatives() -> list[dict]:
    """改一行说明书，要求：退出码非 0、报错指向那一行、消息含关键词。"""
    rows = []
    target_dir = WORK / "neg"
    target_dir.mkdir(parents=True, exist_ok=True)
    for name, line, text, keyword in PARSE_NEGATIVES:
        lines = list(BASE_SPEC)
        if line == 0:
            lines.append(text)
            expected = len(lines)
        else:
            lines[line - 1] = text
            expected = line
        path = target_dir / f"{name}.nlz"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        done = run(["check", str(path)])
        stderr = done.stderr or ""
        where = f"{path}:{expected}:"
        message = stderr.split(where, 1)[-1] if where in stderr else stderr
        rows.append(
            {
                "case": name,
                "rejected": done.returncode != 0,
                "right_line": where in stderr,
                "keyword": keyword in message,
                "line": expected,
                "message": stderr.strip().splitlines()[0] if stderr.strip() else "",
            }
        )
    rows.append(_macro_case(target_dir))
    rows.append(_slot_case(target_dir))
    return rows


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _spec(target_dir: Path, name: str, lines: list[str]) -> Path:
    return _write(target_dir / f"{name}.nlz", "\n".join(lines) + "\n")


def _macro_case(target_dir: Path) -> dict:
    spec = _spec(target_dir, "macro-bad", [BASE_SPEC[0], BASE_SPEC[1], "用 crud-fa@9", *BASE_SPEC[2:]])
    out = WORK / "neg-out-macro"
    shutil.rmtree(out, ignore_errors=True)
    done = build(str(spec), out, None)
    text = (done.stderr or "") + (done.stdout or "")
    return {
        "case": "宏版本不匹配（E_MACRO）",
        "rejected": done.returncode != 0,
        "right_line": True,
        "keyword": "E_MACRO" in text and not out.exists(),
        "line": 0,
        "message": text.strip().splitlines()[0] if text.strip() else "",
    }


def _slot_case(target_dir: Path) -> dict:
    spec = _spec(target_dir, "slot-bad", [*BASE_SPEC[:7], "槽 错误语言 = ?"])
    decisions = _write(target_dir / "slot-bad.json", json.dumps({"错误语言": "xx"}, ensure_ascii=False))
    out = WORK / "neg-out-slot"
    shutil.rmtree(out, ignore_errors=True)
    done = build(str(spec), out, str(decisions))
    text = (done.stderr or "") + (done.stdout or "")
    return {
        "case": "槽位取值越界（E_SLOT）",
        "rejected": done.returncode != 0,
        "right_line": True,
        "keyword": "E_SLOT" in text and not out.exists(),
        "line": 0,
        "message": text.strip().splitlines()[0] if text.strip() else "",
    }


def gate_case() -> dict:
    """没有测试的说明书：pytest 退出码 5（没收集到用例）必须变成 E_GATE，且不许落盘。"""
    target_dir = WORK / "neg"
    spec = _spec(
        target_dir,
        "no-tests",
        ["包 acc", "栈 py/fastapi/sqlite", "实体 任务: 标题:str", "路由 任务 = /todos"],
    )
    out = WORK / "neg-out-gate"
    shutil.rmtree(out, ignore_errors=True)
    done = build(str(spec), out, None)
    text = (done.stderr or "") + (done.stdout or "")
    return {
        "case": "门禁拦下空测试（E_GATE）",
        "rejected": done.returncode != 0,
        "right_line": True,
        "keyword": "E_GATE" in text and not out.exists(),
        "line": 0,
        "message": text.strip().splitlines()[0] if text.strip() else "",
    }


def lock_case() -> dict:
    """改一个模板字节：必须 E_LOCK，且产物目录不出现。"""
    target_dir = WORK / "neg"
    templates = WORK / "tpl"
    shutil.rmtree(templates, ignore_errors=True)
    shutil.copytree(ROOT / "templates", templates)
    (templates / "templates.lock").unlink(missing_ok=True)
    # lock 写的是「当前目录/templates.lock」，这里 cwd 指到工作目录，
    # 否则会把仓库根的锁重写一遍——被测脚本自己破坏模板锁这条保证。
    run(["lock", "--templates-root", str(templates)], cwd=WORK)
    with (templates / "py-fastapi" / "main.py.tpl").open("a", encoding="utf-8") as handle:
        handle.write("\n# tampered\n")
    spec = _spec(target_dir, "lock-bad", BASE_SPEC)
    out = WORK / "neg-out-lock"
    shutil.rmtree(out, ignore_errors=True)
    done = run(["build", str(spec), "-o", out.name, "--templates-root", str(templates)], cwd=WORK)
    text = (done.stderr or "") + (done.stdout or "")
    return {
        "case": "模板被改（E_LOCK）",
        "rejected": done.returncode != 0,
        "right_line": True,
        "keyword": "E_LOCK" in text and not out.exists(),
        "line": 0,
        "message": text.strip().splitlines()[0] if text.strip() else "",
    }


def map_case() -> dict:
    """手改产物一行：audit 必须抓出来（行数对不上）。"""
    target_dir = WORK / "neg"
    spec = _spec(target_dir, "map-bad", BASE_SPEC)
    out = WORK / "neg-out-map"
    shutil.rmtree(out, ignore_errors=True)
    built = build(str(spec), out, None)
    if built.returncode != 0:
        return {"case": "产物被手改（audit 抓到）", "rejected": False, "right_line": True, "keyword": False, "line": 0, "message": "基线构建失败"}
    with (out / "src" / "main.py").open("a", encoding="utf-8") as handle:
        handle.write("\n# tampered\n")
    done = run(["audit", "--out", str(out), "--sample", "3"])
    text = (done.stdout or "") + (done.stderr or "")
    return {
        "case": "产物被手改（audit 抓到）",
        "rejected": done.returncode != 0,
        "right_line": True,
        "keyword": "被手改过" in text,
        "line": 0,
        "message": text.strip().splitlines()[:2],
    }


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="准确性基准：确定性 / 门禁 / 溯源 / 拒错")
    parser.add_argument("--json", default=str(WORK / "report.json"))
    parser.add_argument("--case", action="append", help="只跑指定样例的确定性与溯源（拒错 16 例始终全跑）")
    args = parser.parse_args(argv)

    WORK.mkdir(parents=True, exist_ok=True)
    cases = [c for c in CASES if not args.case or c[0] in args.case]
    if not cases:
        print(f"没有匹配的案例：{args.case}", file=sys.stderr)
        return 2

    print("== 可复现性：同一说明书构建两遍，逐字节比对 ==")
    determinism = []
    for name, spec, decisions in cases:
        row = check_determinism(name, spec, decisions)
        determinism.append(row)
        mark = "一致" if row["ok"] else ("构建失败" if row["error"] else f"不一致 {row['differing']}")
        print(f"  {name:<18} 文件 {row['files']:>3}  {mark}  ({row['elapsed']}s)")

    print("== 门禁：两次构建的返回码都为 0（模板门禁全过） ==")
    passed = sum(1 for row in determinism if row["gate_ok"])
    print(f"  {passed}/{len(determinism)} 套说明书通过全部门禁")

    print("== 溯源：nlz audit 对着 map.json 数 ==")
    audits = []
    for name, _, _ in cases:
        row = audit_case(name, WORK / f"{name}-a")
        audits.append(row)
        print(f"  {name:<18} 可追溯 {row['mapped']}/{row['lines']} 行 {row['coverage']:.1f}%  模板固定行 {row['fixed']}")

    print("== 拒错：坏输入必须在正确位置被拒 ==")
    negatives = parse_negatives() + [gate_case(), lock_case(), map_case()]
    for row in negatives:
        where = f"第 {row['line']} 行" if row["line"] else "code"
        ok = row["rejected"] and row["right_line"] and row["keyword"]
        print(f"  {'OK ' if ok else 'MISS'} {row['case']:<26} {where:<10} {row['message']}")

    summary = {
        "determinism": f"{sum(1 for r in determinism if r['ok'])}/{len(determinism)}",
        "traceability": f"{sum(1 for r in audits if r['ok'])}/{len(audits)}",
        "rejection": f"{sum(1 for r in negatives if r['rejected'] and r['right_line'] and r['keyword'])}/{len(negatives)}",
    }
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0],
        "determinism": determinism,
        "audit": audits,
        "negatives": negatives,
        "summary": summary,
    }
    target = Path(args.json)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("== 小结 ==")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    print(f"  明细: {target}")
    ok = (
        all(r["ok"] for r in determinism)
        and all(r["ok"] for r in audits)
        and all(r["rejected"] and r["right_line"] and r["keyword"] for r in negatives)
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
