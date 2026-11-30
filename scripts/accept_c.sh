#!/usr/bin/env bash
# 验收：c/socket（C11 + WinSock2 标准 API，零第三方依赖）
# 流程：lock → 两份示例 build（门禁里真编译 + 真跑产物用例）→ audit 100% →
#       两遍构建 sha256 一致 → 真 HTTP 冒烟（起 ./app.exe + curl）。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
export PATH="/d/tools/mingw64/bin:$PATH"
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/c-a .tmp/c-b .tmp/c-multi .tmp/c-server.log
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 模板门禁（gcc 编译 + 产物用例）全绿。
nlz build examples/c.nlz -o .tmp/c-a || fail "build examples/c.nlz（第一次）"
nlz build examples/c.nlz -o .tmp/c-b || fail "build examples/c.nlz（第二次）"
nlz build examples/c-multi.nlz -o .tmp/c-multi || fail "build examples/c-multi.nlz（多实体）"

for f in src/json.h src/json.c src/models.h src/models.c src/store.h src/store.c \
         src/routes.h src/routes.c src/main.c tests/test.c; do
    [ -f ".tmp/c-a/$f" ] || fail "缺少产物 $f"
done
[ ! -e .tmp/c-a/app.exe ] || fail "门禁产出的 app.exe 没清理（会被 audit 当成来源不明）"
[ ! -e .tmp/c-a/nlz_test.exe ] || fail "门禁产出的 nlz_test.exe 没清理"

nlz audit --out .tmp/c-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/c-multi --sample 8 | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 规则 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"/products"' .tmp/c-multi/src/models.c || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/c-multi/src/models.c || fail "多实体缺少订单路由"
grep -q '商品名不能为空' .tmp/c-multi/src/models.c || fail "多实体缺少商品规则消息"
grep -q '备注不能为空' .tmp/c-multi/src/models.c || fail "多实体缺少订单规则消息"
grep -q 'POST", "/orders", 201' .tmp/c-multi/tests/test.c || fail "多实体缺少订单用例"

# 确定性：两次展开逐字节一致（编译产物已由门禁 clean 层删掉）
hash_tree() { ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done ); }
[ "$(hash_tree .tmp/c-a)" = "$(hash_tree .tmp/c-b)" ] || fail "两次展开 sha256 不一致"

# 真跑产物自带用例（不是只看门禁返回 0）
( cd .tmp/c-a && gcc -std=c11 -O1 -Wall -Wextra -Werror -Isrc \
    -o nlz_test.exe src/json.c src/models.c src/store.c src/routes.c tests/test.c \
    && ./nlz_test.exe ) || fail "产物自带用例没通过"

# 真 HTTP：产物自带服务器能起，六个状态码对（catches main.c 的请求解析问题）
( cd .tmp/c-a && gcc -std=c11 -O1 -Wall -Wextra -Werror -Isrc \
    -o app.exe src/json.c src/models.c src/store.c src/routes.c src/main.c -lws2_32 ) \
    || fail "产物服务器编译失败"
BIN=.tmp/c-a/app.exe
"$BIN" "127.0.0.1:$PORT" >.tmp/c-server.log 2>&1 &
server=$!
cleanup() {
    kill "$server" 2>/dev/null
    wait "$server" 2>/dev/null
    rm -f .tmp/c-a/app.exe .tmp/c-a/nlz_test.exe
}
trap cleanup EXIT

code() { curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$@"; }
base="http://127.0.0.1:$PORT"
for _ in $(seq 1 50); do
    [ "$(code "$base/tasks")" = "200" ] && break
    sleep 0.1
done
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜","owner":"张三"}' "$base/tasks")" = "201" ] || fail "POST /tasks 应 201"
[ "$(code "$base/tasks")" = "200" ] || fail "GET /tasks 应 200"
[ "$(code "$base/tasks/1")" = "200" ] || fail "GET /tasks/1 应 200"
[ "$(code "$base/tasks/999")" = "404" ] || fail "GET /tasks/999 应 404"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"","owner":"张三"}' "$base/tasks")" = "400" ] || fail "空标题应 400"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"加班"}' "$base/tasks")" = "422" ] || fail "缺必填 owner 应 422"
[ "$(code -X DELETE "$base/tasks/1")" = "204" ] || fail "DELETE /tasks/1 应 204"

echo "accept c/socket ok"
