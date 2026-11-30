#!/usr/bin/env bash
# NLZ 最小体验 demo：一条命令从 12 行说明书跑到可运行工程 + 追溯 + 真跑 pytest。
#
# 用法：
#   bash scripts/demo.sh                 # 终端演示（README / 落地页引用）
#   bash scripts/demo.sh > docs/demo.txt # 保存真实输出（本文档就是这么做出来的）
#   bash scripts/demo.sh --render-svg    # 把 docs/demo.txt 渲染成 docs/demo.svg
#
# 约定：
#   - 在系统临时目录里跑，退出时删除（NLZ_DEMO_KEEP=1 可保留现场），仓库不被污染；
#   - 每步先打印 "$ 命令"，再原样输出；任何一步非 0 退出即打印 FAIL 并以 1 退出；
#   - 只用系统 python（fastapi/pytest/httpx 已装）+ PATH 上的 ruff，无网络、无模型；
#   - PYTHONPATH 指向仓库 src/，所以任意 cwd 下都能 `python -m nlz`；
#   - pytest 的依赖 DeprecationWarning 不参与演示，用 --disable-warnings 保留可读输出。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

# --render-svg：只做「docs/demo.txt → docs/demo.svg」，不跑 demo，不伪造任何内容。
if [ "${1:-}" = "--render-svg" ]; then
  python - "$REPO/docs/demo.txt" "$REPO/docs/demo.svg" <<'PY'
"""把 docs/demo.txt 渲染成单文件 SVG 终端动画（逐行出现，无外部字体/图片）。"""
import html
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
try:  # Windows 控制台默认 GBK，中文提示会乱码；终端支持 UTF-8。
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass
lines = src.read_text(encoding="utf-8").split("\n")
if lines and lines[-1] == "":
    lines.pop()

WIDTH, PAD = 900, 24


def columns(text: str) -> int:
    """按等宽终端口径估算显示宽度：CJK 全角算 2 列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


max_cols = max((columns(line) for line in lines), default=1)
font = 14.0
while font > 10 and max_cols * 0.60 * font > WIDTH - 2 * PAD:
    font -= 0.5
line_h = round(font * 1.45)
rows = len(lines) + 1  # 最后一行留给闪烁光标
height = PAD * 2 + rows * line_h

parts = [
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
    f'viewBox="0 0 {WIDTH} {height}" role="img" aria-label="NLZ minimal demo terminal">',
    "<title>NLZ minimal demo</title>",
    "<desc>Generated from docs/demo.txt by scripts/demo.sh --render-svg</desc>",
    "<style>",
    "text{font-family:Consolas, Menlo, monospace;font-size:%.2fpx;white-space:pre}" % font,
    ".line{animation:nlz-in 160ms ease-out both}",
    "@keyframes nlz-in{from{opacity:0}to{opacity:1}}",
    ".cursor{opacity:0;animation:nlz-blink 1.1s linear infinite}",
    "@keyframes nlz-blink{0%,49%{opacity:1}50%,100%{opacity:0}}",
    ".cmd{fill:#79c0ff}.dim{fill:#8b949e}.out{fill:#c9d1d9}.ok{fill:#7ee787}.bad{fill:#ff7b72}",
    "@media (prefers-reduced-motion: reduce){.line{animation:none}.cursor{animation:none;opacity:1}}",
    "</style>",
    f'<rect width="{WIDTH}" height="{height}" fill="#0d1117"/>',
]
for index, line in enumerate(lines):
    if line.startswith("$ "):
        cls = "cmd"
    elif line.startswith("# "):
        cls = "dim"
    elif line.startswith("demo ok:"):
        cls = "ok"
    elif line.startswith("FAIL"):
        cls = "bad"
    else:
        cls = "out"
    y = PAD + font * 0.95 + index * line_h
    delay = index * 90
    parts.append(
        f'<text class="line {cls}" x="{PAD}" y="{y:.1f}" xml:space="preserve" '
        f'style="animation-delay:{delay}ms">{html.escape(line)}</text>'
    )
cursor_y = PAD + font * 0.95 + len(lines) * line_h - font * 0.80
parts.append(
    f'<rect class="cursor" x="{PAD}" y="{cursor_y:.1f}" width="{font * 0.60:.1f}" '
    f'height="{font * 1.05:.1f}" fill="#7ee787" style="animation-delay:{len(lines) * 90 + 120}ms"/>'
)
parts.append("</svg>")
svg = "\n".join(parts) + "\n"

# 自检：SVG 里每个 <text> 必须逐字等于 demo.txt 的对应行（不允许手写/漂移）。
root = ET.fromstring(svg)
rendered = [node.text or "" for node in root.iter("{http://www.w3.org/2000/svg}text")]
if rendered != lines:
    raise SystemExit("SVG 文本与 docs/demo.txt 不一致，拒绝写盘")
dst.write_text(svg, encoding="utf-8", newline="\n")
shown = dst
try:
    shown = dst.relative_to(Path.cwd())
except ValueError:
    pass
print(f"ok: 已写入 {shown}（{len(lines)} 行 / {WIDTH}x{height} / {font:.1f}px）")
PY
  exit $?
fi

PY_SEP="$(python -c 'import os; print(os.pathsep)' | tr -d '\r')"
REPO_WIN="$(cygpath -m "$REPO" 2>/dev/null || printf '%s' "$REPO")"
if [ -n "${PYTHONPATH:-}" ]; then
  export PYTHONPATH="$REPO_WIN/src$PY_SEP$PYTHONPATH"
else
  export PYTHONPATH="$REPO_WIN/src"
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/nlz-demo.XXXXXX")"
cleanup() {
  cd "$REPO" 2>/dev/null || cd /
  if [ "${NLZ_DEMO_KEEP:-0}" = "1" ]; then
    echo "# 保留现场: $WORK（NLZ_DEMO_KEEP=1）"
  else
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT INT TERM

fail() {
  echo "FAIL: $*"
  exit 1
}

# 打印 "$ 命令" 并执行；stderr 合并进 stdout；Windows 的 CRLF 在抄写时去掉。
run() {
  local label="$1"
  shift
  echo
  echo "\$ $label"
  set +e
  "$@" 2>&1 | tr -d '\r'
  local code=${PIPESTATUS[0]}
  set -e
  if [ "$code" -ne 0 ]; then
    fail "$label（退出码 $code）"
  fi
}

# demo 体在子 shell 里跑：主 shell 从不进入 $WORK，退出时才能把临时目录整个删掉
# （Windows 上当前目录被占用时 rm -rf 会报 Device or resource busy）。
demo() {
cd "$WORK"
echo "# NLZ 最小体验：12 行说明书 → 可运行工程（check / lock / build / audit / explain / pytest）"
echo "# 仓库根: $REPO"
echo "# 临时目录: $WORK（退出时删除；NLZ_DEMO_KEEP=1 保留现场）"
echo "# 解释器: $(python --version 2>&1 | tr -d '\r')"

cat > spec.nlz <<'SPEC'
# 演示：一个待办服务（12 行说明书 → 可运行工程）
包 demo
栈 py/fastapi/sqlite
实体 任务: id:int, title:str, done:bool=false
路由 任务 = /tasks
槽 错误语言 = zh
规则 title为空 -> 400 "标题不能为空"
测试 POST /tasks 带 title="买菜" 期望 201
测试 POST /tasks 带 title="" 期望 400
测试 GET /tasks/999 期望 404
测试 POST /tasks 期望 422
测试 GET /tasks 期望 200
SPEC

echo
echo '$ cat spec.nlz'
cat spec.nlz

run "python -m nlz check spec.nlz" python -m nlz check spec.nlz
run "python -m nlz lock" python -m nlz lock

echo
echo '$ python -m nlz build spec.nlz -o out'
BUILD_T0="$EPOCHREALTIME"
set +e
python -m nlz build spec.nlz -o out 2>&1 | tr -d '\r'
BUILD_CODE=${PIPESTATUS[0]}
set -e
BUILD_T1="$EPOCHREALTIME"
if [ "$BUILD_CODE" -ne 0 ]; then
  fail "python -m nlz build spec.nlz -o out（退出码 $BUILD_CODE）"
fi
BUILD_SECONDS="$(awk -v t0="$BUILD_T0" -v t1="$BUILD_T1" 'BEGIN { printf "%.2f", t1 - t0 }')"

echo
echo '$ python -m nlz audit --out out'
set +e
python -m nlz audit --out out 2>&1 | tr -d '\r' | tee "$WORK/audit.txt"
AUDIT_CODE=${PIPESTATUS[0]}
set -e
if [ "$AUDIT_CODE" -ne 0 ]; then
  fail "python -m nlz audit --out out（退出码 $AUDIT_CODE）"
fi

# explain 的行号不写死：从 map.json 里挑一条真正归属「规则」行的产物行。
EXPLAIN_TARGET="$(
  python - 2>&1 <<'PY' | tr -d '\r'
import json
from pathlib import Path

mapping = json.loads(Path("out/map.json").read_text(encoding="utf-8"))
rule_line = next((int(n) for n, text in mapping["nlz_lines"].items() if "->" in text), None)
for relative, entry in mapping["files"].items():
    for record in entry.get("lines", []):
        if record.get("nlz") == rule_line:
            print(relative + ":" + str(record["n"]))
            raise SystemExit(0)
raise SystemExit(1)
PY
)" || fail "在 map.json 里找不到指向 规则 行的产物行"
run "python -m nlz explain $EXPLAIN_TARGET --out out" python -m nlz explain "$EXPLAIN_TARGET" --out out

run_pytest() {
  ( cd out && pytest -q --disable-warnings )
}
run "cd out && pytest -q --disable-warnings" run_pytest

# 汇总数字全部从磁盘上的真实文件/真实 map.json 统计，并与 audit 的口径互相对账。
STATS="$(
  python - 2>&1 <<'PY' | tr -d '\r'
import json
from pathlib import Path

out = Path("out")
mapping = json.loads((out / "map.json").read_text(encoding="utf-8"))
nlz_lines = mapping.get("nlz_lines") or {}
files = sorted(
    path
    for path in out.rglob("*")
    if path.is_file()
    and path.name != "map.json"
    and "__pycache__" not in path.parts
    and not any(part.startswith(".") for part in path.relative_to(out).parts)
)
spec_lines = Path("spec.nlz").read_text(encoding="utf-8").count("\n")
product_lines = sum(path.read_text(encoding="utf-8").count("\n") for path in files)
mapped = total = 0
for entry in mapping["files"].values():
    for record in entry.get("lines", []):
        total += 1
        if record.get("nlz") is not None and str(record["nlz"]) in nlz_lines:
            mapped += 1
coverage = f"{100.0 * mapped / total:.1f}" if total else "100.0"
print(f"SPEC_LINES={spec_lines}")
print(f"PROD_LINES={product_lines}")
print(f"PROD_FILES={len(files)}")
print(f"MAP_LINES={total}")
print(f"MAPPED={mapped}")
print(f"COVERAGE={coverage}")
PY
)" || fail "产物统计失败"
eval "$STATS"

if [ "$PROD_LINES" -ne "$MAP_LINES" ]; then
  fail "磁盘产物 ${PROD_LINES} 行，map.json 记了 ${MAP_LINES} 行（对不上）"
fi

echo
echo "demo ok: 说明书 ${SPEC_LINES} 行 → 产物 ${PROD_LINES} 行（${PROD_FILES} 个文件，构建 ${BUILD_SECONDS}s，可追溯 ${MAPPED}/${MAP_LINES} = ${COVERAGE}%）"
}

( demo )
