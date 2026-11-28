#!/usr/bin/env bash
# 第二栈验收：ts/canvas 说明书 → 真能编译、真能测、两次展开逐字节相同的俄罗斯方块。
# 任何一步不过就打印 FAIL 并退出 1。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
fail() { echo "FAIL: $*"; exit 1; }

rm -rf build/tetris build/tetris2
mkdir -p build

$PY -m nlz lock >/dev/null || fail "lock"

$PY -m nlz build examples/tetris.nlz -o build/tetris || fail "build build/tetris"
[ -f build/tetris/dist/tetris.js ] || fail "缺少产物 build/tetris/dist/tetris.js"
[ -f build/tetris/index.html ] || fail "缺少浏览器入口 build/tetris/index.html"
grep -q './dist/tetris.js' build/tetris/index.html || fail "index.html 没引用 ./dist/tetris.js"

( cd build/tetris && node --test tests/tetris.test.mjs ) || fail "产物单测 build/tetris/tests"

$PY -m nlz build examples/tetris.nlz -o build/tetris2 || fail "build build/tetris2"

$PY - build/tetris build/tetris2 <<'PY' || fail "两次 build 产物不是逐字节相同"
"""逐字节比较两次展开：文件集合一致，且每个文件 bytes 相等。"""
import sys
from pathlib import Path

left, right = (Path(arg) for arg in sys.argv[1:3])
left_files = sorted(path.relative_to(left).as_posix() for path in left.rglob("*") if path.is_file())
right_files = sorted(path.relative_to(right).as_posix() for path in right.rglob("*") if path.is_file())
if left_files != right_files:
    print(f"文件集合不一致：{left_files} != {right_files}")
    raise SystemExit(1)
for relative in left_files:
    if (left / relative).read_bytes() != (right / relative).read_bytes():
        print(f"字节不一致：{relative}")
        raise SystemExit(1)
print(f"逐字节一致：{len(left_files)} 个文件")
PY

echo "accept ok"
