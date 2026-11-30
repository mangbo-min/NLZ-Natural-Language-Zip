#!/usr/bin/env bash
# 验收：rust/std（Rust 1.100 + 标准库，零第三方 crate）
# 流程：lock → build 两份（门禁里的 cargo test 真跑产物用例）→ audit 100% → 两遍 sha256 一致 → 真 HTTP 冒烟。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/rust-a .tmp/rust-b .tmp/rust-multi .tmp/rust-server.log
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 产物里的 cargo test 门禁全绿。
nlz build examples/rust.nlz -o .tmp/rust-a || fail "build examples/rust.nlz（第一次）"
nlz build examples/rust.nlz -o .tmp/rust-b || fail "build examples/rust.nlz（第二次）"
nlz build examples/rust-multi.nlz -o .tmp/rust-multi || fail "build examples/rust-multi.nlz（多实体）"

for f in Cargo.toml src/lib.rs src/json.rs src/store.rs src/routes.rs src/main.rs tests/api.rs Cargo.lock; do
    [ -f ".tmp/rust-a/$f" ] || fail "缺少产物 $f"
done

nlz audit --out .tmp/rust-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/rust-multi | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 用例都真的进了产物（不是只有第一个实体）
grep -q 'route: "/products"' .tmp/rust-multi/src/routes.rs || fail "多实体缺少商品路由"
grep -q 'route: "/orders"' .tmp/rust-multi/src/routes.rs || fail "多实体缺少订单路由"
grep -q 'fn test_商品_1' .tmp/rust-multi/tests/api.rs || fail "多实体缺少商品用例"
grep -q 'fn test_订单_1' .tmp/rust-multi/tests/api.rs || fail "多实体缺少订单用例"

# 确定性：两次展开逐字节一致（Cargo.lock 由门禁生成、无依赖，内容也稳定）
hash_tree() { ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done ); }
[ "$(hash_tree .tmp/rust-a)" = "$(hash_tree .tmp/rust-b)" ] || fail "两次展开 sha256 不一致"

# 真实 HTTP：产物自带服务器能起，5 个状态码对（catches main.rs 的请求解析问题）
( cd .tmp/rust-a && cargo build --quiet --offline ) || fail "cargo build 产物"
BIN=.tmp/rust-a/target/debug/nlz-app
[ -f "$BIN.exe" ] && BIN="$BIN.exe"
[ -x "$BIN" ] || fail "找不到产物二进制：$BIN"
"$BIN" 127.0.0.1:"$PORT" >.tmp/rust-server.log 2>&1 &
server=$!
sleep 2
code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
base="http://127.0.0.1:$PORT"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/tasks")" = "201" ] || fail "POST /tasks 应 201"
[ "$(code "$base/tasks")" = "200" ] || fail "GET /tasks 应 200"
[ "$(code "$base/tasks/999")" = "404" ] || fail "GET /tasks/999 应 404"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/tasks")" = "400" ] || fail "空标题应 400"
[ "$(code -X DELETE "$base/tasks/1")" = "204" ] || fail "DELETE /tasks/1 应 204"
kill "$server" 2>/dev/null
wait "$server" 2>/dev/null
( cd .tmp/rust-a && cargo clean --quiet )

echo "accept rust/std ok"
