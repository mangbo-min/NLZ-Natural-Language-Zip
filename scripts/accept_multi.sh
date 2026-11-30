#!/usr/bin/env bash
# 多实体验收：一个包两个资源，各自路由/规则/测试；产物是单应用多路由。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }

rm -rf .tmp/multi-out .tmp/multi-out2 .tmp/multi.db
mkdir -p .tmp

$PY -m nlz lock >/dev/null || fail "lock"
$PY -m nlz build examples/shop.nlz -o .tmp/multi-out || fail "build shop"
grep -q "class 商品In" .tmp/multi-out/src/models.py || fail "缺少商品模型"
grep -q "class 订单In" .tmp/multi-out/src/models.py || fail "缺少订单模型"
grep -q 'post("/products"' .tmp/multi-out/src/routes.py || fail "缺少商品路由"
grep -q 'post("/orders"' .tmp/multi-out/src/routes.py || fail "缺少订单路由"
grep -q "def test_商品_1" .tmp/multi-out/tests/test_api.py || fail "缺少商品用例"
grep -q "def test_订单_1" .tmp/multi-out/tests/test_api.py || fail "缺少订单用例"

( cd .tmp/multi-out && $PY -m pytest -q ) || fail "产物单测"

# 逐行溯源：第二实体要指回它自己的实体行
line=$(grep -n "class 订单In" .tmp/multi-out/src/models.py | cut -d: -f1)
$PY -m nlz explain "src/models.py:$line" --out .tmp/multi-out | grep -q "实体 订单" || fail "订单模型没指回 实体 订单"
$PY -m nlz audit --out .tmp/multi-out | grep -q "100.0%" || fail "多实体产物没做到 100% 可追溯"

# 确定性：两次展开逐字节相同
$PY -m nlz build examples/shop.nlz -o .tmp/multi-out2 >/dev/null || fail "第二次 build"
diff -r --exclude=.pytest_cache --exclude=__pycache__ .tmp/multi-out .tmp/multi-out2 >/dev/null \
    || fail "两次展开不一致"

# 真 HTTP：两个资源各两个状态码
( cd .tmp/multi-out && exec env NLZ_DB=accept.db "$PY" -m uvicorn src.main:app --port "$PORT" --log-level warning ) >.tmp/multi-uvicorn.log 2>&1 &
server=$!
sleep 3
code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
base="http://127.0.0.1:$PORT"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"name":"铅笔","price":3}' "$base/products")" = "201" ] || fail "POST /products 应 201"
[ "$(code "$base/orders")" = "200" ] || fail "GET /orders 应 200"
[ "$(code "$base/orders/999")" = "404" ] || fail "GET /orders/999 应 404"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"note":""}' "$base/orders")" = "400" ] || fail "空备注应 400"
kill "$server" 2>/dev/null
wait "$server" 2>/dev/null
rm -f .tmp/multi-out/accept.db

echo "accept ok"
