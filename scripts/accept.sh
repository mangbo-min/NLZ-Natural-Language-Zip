#!/usr/bin/env bash
# 验收：一条命令跑通「说明书 → 产物 → 门禁 → 真 HTTP → 可追溯」。
# 任何一步不过就打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }

rm -rf out .tmp/accept.db
mkdir -p .tmp

$PY -m nlz lock >/dev/null || fail "lock"
$PY -m nlz build examples/todo.nlz -o out --decisions examples/decisions.json || fail "build"
[ -f out/src/main.py ] || fail "缺少产物 out/src/main.py"
[ -f out/map.json ] || fail "缺少源映射 out/map.json"

( cd out && $PY -m pytest -q ) || fail "产物单测"

( cd out && exec env NLZ_DB=accept.db "$PY" -m uvicorn src.main:app --port "$PORT" --log-level warning ) >.tmp/uvicorn.log 2>&1 &
server=$!
sleep 3

code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
base="http://127.0.0.1:$PORT"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/todos")" = "201" ] || fail "POST 应 201"
[ "$(code "$base/todos")" = "200" ] || fail "GET 列表应 200"
[ "$(code "$base/todos/999")" = "404" ] || fail "GET 不存在应 404"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/todos")" = "400" ] || fail "空标题应 400"
kill "$server" 2>/dev/null
wait "$server" 2>/dev/null
rm -f out/accept.db 2>/dev/null || true

line=$(grep -n "title: str" out/src/models.py | head -1 | cut -d: -f1)
[ -n "$line" ] || fail "产物里找不到字段行"
$PY -m nlz explain "src/models.py:$line" --out out | grep -q "实体 任务" || fail "explain 字段行没指回说明书"
$PY -m nlz audit --out out --sample 8 | grep -q "100.0%" || fail "audit 没做到 100% 可追溯"
$PY -m nlz explain "src/main.py:1" --out out | grep -q "包 todo" || fail "explain 首行没指回说明书"

$PY -m pytest -q || fail "仓库单测"

echo "accept ok"
