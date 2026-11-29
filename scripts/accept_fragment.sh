#!/usr/bin/env bash
# 片段槽验收：模型写的函数体能过门禁才落盘；违规片段被拦在门外。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
fail() { echo "FAIL: $*"; exit 1; }

rm -rf out .tmp/frag-bad .tmp/frag-gate
mkdir -p .tmp

$PY -m nlz lock >/dev/null || fail "lock"
$PY -m nlz build examples/fragment.nlz -o out --decisions examples/fragment.decisions.json || fail "build 片段样例"
grep -q "已完成的标题太长" out/src/routes.py || fail "片段没进产物"
[ -f out/map.json ] || fail "缺少 map.json"

( cd out && $PY -m pytest -q ) || fail "产物单测"

line=$(grep -n "已完成的标题太长" out/src/routes.py | cut -d: -f1)
[ -n "$line" ] || fail "找不到片段行"
$PY -m nlz explain "src/routes.py:$line" --out out | grep -q "槽 校验片段" || fail "片段行没追回说明书槽位"
$PY -m nlz explain "src/routes.py:$line" --out out | grep -q "sha256" || fail "片段行没记哈希"

# 负例 1：违规片段（import）必须被 E_SLOT 拦住，且不落盘
mkdir -p .tmp/frag-bad
cat > .tmp/frag-bad/decisions.json <<'JSON'
{"校验片段": "import os\nos.system('echo hi')"}
JSON
$PY -m nlz build examples/fragment.nlz -o .tmp/frag-bad/out --decisions .tmp/frag-bad/decisions.json 2>.tmp/frag-bad/err.txt
[ $? -eq 1 ] || fail "违规片段应当失败"
grep -q "E_SLOT" .tmp/frag-bad/err.txt || fail "违规片段应报 E_SLOT"
[ ! -e .tmp/frag-bad/out ] || fail "违规片段不应落盘"

# 负例 2：语义错（状态码不合测试预期）必须被门禁拦住，且不落盘
mkdir -p .tmp/frag-gate
cat > .tmp/frag-gate/decisions.json <<'JSON'
{"校验片段": "raise HTTPException(400, \"总是不行\")"}
JSON
$PY -m nlz build examples/fragment.nlz -o .tmp/frag-gate/out --decisions .tmp/frag-gate/decisions.json 2>.tmp/frag-gate/err.txt
[ $? -eq 1 ] || fail "语义错的片段应当失败"
grep -q "E_GATE" .tmp/frag-gate/err.txt || fail "语义错应报 E_GATE"
[ ! -e .tmp/frag-gate/out ] || fail "门禁失败不应落盘"

echo "accept ok"
