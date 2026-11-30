#!/usr/bin/env bash
# 第三栈（node/http/sqlite）验收：
#   lock → 两份说明书 build → 真跑产物单测（临时端口 + 临时 sqlite + fetch）
#   → audit 100% → 同一说明书两遍构建逐字节一致。
# 任何一步不过就打印 FAIL 并退出 1。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
NODE=${NODE:-node}
fail() { echo "FAIL: $*"; exit 1; }

rm -rf .tmp/node-accept .tmp/node-multi-accept .tmp/node-det-a .tmp/node-det-b
mkdir -p .tmp

$PY -m nlz lock >/dev/null || fail "lock"

# 两份说明书：单实体 + 多实体，共用同一套模板
$PY -m nlz build examples/node.nlz -o .tmp/node-accept || fail "build examples/node.nlz"
$PY -m nlz build examples/node-multi.nlz -o .tmp/node-multi-accept || fail "build examples/node-multi.nlz"

for out in .tmp/node-accept .tmp/node-multi-accept; do
  [ -f "$out/package.json" ] || fail "缺少产物 $out/package.json"
  [ -f "$out/src/server.mjs" ] || fail "缺少产物 $out/src/server.mjs"
  [ -f "$out/tests/api.test.mjs" ] || fail "缺少产物 $out/tests/api.test.mjs"
  for file in "$out"/src/*.mjs "$out"/tests/*.mjs; do
    [ -f "$file" ] || fail "产物缺文件：$file"
    "$NODE" --check "$file" || fail "node --check 失败：$file"
  done
done

# 真跑产物自带测试：起临时端口的真 HTTP 服务，fetch 断言状态码
( cd .tmp/node-accept && "$NODE" --test tests/api.test.mjs ) || fail "产物单测 node"
( cd .tmp/node-multi-accept && "$NODE" --test tests/api.test.mjs ) || fail "产物单测 node-multi"

# 逐行溯源必须 100%
for out in .tmp/node-accept .tmp/node-multi-accept; do
  report=$($PY -m nlz audit --out "$out" --sample 8) || fail "audit $out"
  echo "$report" | grep -q "^ok:" || fail "audit $out 不是 ok：$report"
  echo "$report" | grep -q "100.0%" || fail "audit $out 没做到 100% 可追溯：$report"
done

# 确定性：同一说明书两次构建，文件集合与每个文件 bytes 都相同
$PY -m nlz build examples/node.nlz -o .tmp/node-det-a || fail "第二次 build（a）"
$PY -m nlz build examples/node.nlz -o .tmp/node-det-b || fail "第二次 build（b）"
$PY - .tmp/node-det-a .tmp/node-det-b <<'PY' || fail "两次 build 产物不是逐字节相同"
"""逐字节比较两次展开：文件集合一致，且每个文件 bytes 相等。"""
import sys
from pathlib import Path

left, right = (Path(arg) for arg in sys.argv[1:3])
left_files = sorted(path.relative_to(left).as_posix() for path in left.rglob("*") if path.is_file())
right_files = sorted(path.relative_to(right).as_posix() for path in right.rglob("*") if path.is_file())
if left_files != right_files:
    print(f"file sets differ: {left_files} != {right_files}")
    raise SystemExit(1)
for relative in left_files:
    if (left / relative).read_bytes() != (right / relative).read_bytes():
        print(f"bytes differ: {relative}")
        raise SystemExit(1)
print(f"byte-identical: {len(left_files)} files")
PY

echo "accept ok"
