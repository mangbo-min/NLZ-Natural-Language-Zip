#!/usr/bin/env bash
# 验收：cpp/socket（C++17 + WinSock2，零第三方依赖）
# 流程：lock → 两次 build（门禁真编译并真跑 tests.exe）→ audit 100% → 两遍 sha256 一致 → 真 HTTP 冒烟。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
export PATH="/d/tools/mingw64/bin:$PATH"
PY=${PYTHON:-python}
# 冒烟端口：默认由系统分配一个空闲端口，避免和别的栈/PoC 服务撞端口；PORT 可覆盖。
if [ -z "${PORT:-}" ]; then
    PORT=$("$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()') || exit 1
fi
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/cpp-a .tmp/cpp-b .tmp/cpp-multi .tmp/cpp-smoke .tmp/cpp-server.log
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 产物里的 g++ 门禁与 tests.exe 全绿。
nlz build examples/cpp.nlz -o .tmp/cpp-a || fail "build examples/cpp.nlz（第一次）"
nlz build examples/cpp.nlz -o .tmp/cpp-b || fail "build examples/cpp.nlz（第二次）"
nlz build examples/cpp-multi.nlz -o .tmp/cpp-multi || fail "build examples/cpp-multi.nlz（多实体）"

for f in src/json.hpp src/models.hpp src/store.hpp src/routes.hpp src/routes.cpp src/main.cpp tests/tests.cpp; do
    [ -f ".tmp/cpp-a/$f" ] || fail "缺少产物 $f"
done
[ ! -e .tmp/cpp-a/app.exe ] || fail "clean 门禁没清掉编译产物 app.exe"
[ ! -e .tmp/cpp-a/tests.exe ] || fail "clean 门禁没清掉编译产物 tests.exe"

nlz audit --out .tmp/cpp-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/cpp-multi --sample 8 | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"products"' .tmp/cpp-multi/src/models.hpp || fail "多实体缺少商品路由"
grep -q '"orders"' .tmp/cpp-multi/src/models.hpp || fail "多实体缺少订单路由"
grep -q 'test_商品_1' .tmp/cpp-multi/tests/tests.cpp || fail "多实体缺少商品用例"
grep -q 'test_订单_1' .tmp/cpp-multi/tests/tests.cpp || fail "多实体缺少订单用例"

# 确定性：两次展开逐字节一致（clean 门禁已清掉 app.exe / tests.exe，整棵树直接比）
hash_tree() {
    ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done )
}
[ "$(hash_tree .tmp/cpp-a)" = "$(hash_tree .tmp/cpp-b)" ] || fail "两次展开 sha256 不一致"

# 真实 HTTP：产物源码重新编译一个服务器（产物目录本身保持纯展开状态），6 个状态码对。
mkdir -p .tmp/cpp-smoke
( cd .tmp/cpp-a && g++ -std=c++17 -O1 -Wall -Wextra -Werror -o ../cpp-smoke/app.exe src/*.cpp -lws2_32 ) \
    || fail "冒烟用服务器编译失败"
.tmp/cpp-smoke/app.exe "127.0.0.1:$PORT" >.tmp/cpp-server.log 2>&1 &
server=$!
trap 'kill "${server:-}" 2>/dev/null' EXIT
sleep 1
grep -q "listening on" .tmp/cpp-server.log || fail "服务器没起来（端口 $PORT 被占用？）：$(cat .tmp/cpp-server.log)"
code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
base="http://127.0.0.1:$PORT"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/tasks")" = "201" ] || fail "POST /tasks 应 201"
created=$(curl -s -X POST -H 'Content-Type: application/json' -d '{"title":"带默认值"}' "$base/tasks")
echo "$created" | grep -q '"done":false' || fail "POST 没应用说明书里的默认值 done=false：$created"
[ "$(code "$base/tasks")" = "200" ] || fail "GET /tasks 应 200"
[ "$(code "$base/tasks/999")" = "404" ] || fail "GET /tasks/999 应 404"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/tasks")" = "400" ] || fail "空标题应 400"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"done":true}' "$base/tasks")" = "422" ] || fail "缺必填应 422"
[ "$(code -X DELETE "$base/tasks/1")" = "204" ] || fail "DELETE /tasks/1 应 204"
kill "$server" 2>/dev/null
wait "$server" 2>/dev/null
trap - EXIT

echo "accept cpp/socket ok"
