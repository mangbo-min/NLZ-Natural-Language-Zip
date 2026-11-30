#!/usr/bin/env bash
# 验收：java/httpserver（JDK 21 内置 com.sun.net.httpserver，零第三方依赖、无 Maven/Gradle）
# 流程：lock → 两份说明书 build（门禁 javac 编译 + java 跑产物自测）→ audit 100%
#       → 两遍构建 sha256 一致 → 真 HTTP 冒烟（java 起服务 + curl 校验状态码与响应体）。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

# JDK：本机装在 D:/tools；不在默认 PATH 时优先用它，否则用 PATH 里的 javac/java。
JDK_BIN=${JDK_BIN:-/d/tools/jdk-21.0.13.1+2/bin}
if [ -d "$JDK_BIN" ]; then
    export PATH="$JDK_BIN:$PATH"
fi
command -v javac >/dev/null 2>&1 || fail "找不到 javac（设置 JDK_BIN 或把 JDK bin 放进 PATH）"
command -v java >/dev/null 2>&1 || fail "找不到 java（设置 JDK_BIN 或把 JDK bin 放进 PATH）"
echo "toolchain: $(javac -version 2>&1) / $(java -version 2>&1 | head -1)"

rm -rf .tmp/java-a .tmp/java-b .tmp/java-multi .tmp/java-server.log .tmp/java-audit.txt .tmp/java-multi-audit.txt
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

start=$(date +%s)
nlz build examples/java.nlz -o .tmp/java-a || fail "build examples/java.nlz（第一次）"
nlz build examples/java.nlz -o .tmp/java-b || fail "build examples/java.nlz（第二次）"
nlz build examples/java-multi.nlz -o .tmp/java-multi || fail "build examples/java-multi.nlz（多实体）"
echo "三次 build（含 javac + ApiTest 门禁）用时 $(( $(date +%s) - start ))s"

for f in src/nlz/Json.java src/nlz/Models.java src/nlz/Store.java src/nlz/Routes.java src/nlz/Main.java src/nlz/ApiTest.java; do
    for out in .tmp/java-a .tmp/java-multi; do
        [ -f "$out/$f" ] || fail "缺少产物 $out/$f"
    done
done
# 门禁的 clean 层必须把编译产物 out/ 清掉：交付物里只留源码。
[ ! -d .tmp/java-a/out ] || fail "门禁编译产物 out/ 没被 clean 掉"
[ ! -d .tmp/java-multi/out ] || fail "多实体产物里残留 out/"

# 逐行溯源必须 100%
nlz audit --out .tmp/java-a --sample 8 | tee .tmp/java-audit.txt | grep -q "100.0%" \
    || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/java-multi --sample 8 | tee .tmp/java-multi-audit.txt | grep -q "100.0%" \
    || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 规则 / 用例都真的进了产物（不是只生成了第一个实体）
grep -q '"/products"' .tmp/java-multi/src/nlz/Models.java || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/java-multi/src/nlz/Models.java || fail "多实体缺少订单路由"
grep -q '商品名不能为空' .tmp/java-multi/src/nlz/Models.java || fail "多实体缺少商品规则"
grep -q '备注不能为空' .tmp/java-multi/src/nlz/Models.java || fail "多实体缺少订单规则"
grep -q 'check(422' .tmp/java-a/src/nlz/ApiTest.java || fail "单实体缺少 422 用例"
grep -q 'check(422' .tmp/java-multi/src/nlz/ApiTest.java || fail "多实体缺少 422 用例"

# 确定性：同一份说明书两次展开逐字节一致
hash_tree() { ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done ); }
[ "$(hash_tree .tmp/java-a)" = "$(hash_tree .tmp/java-b)" ] || fail "两次展开 sha256 不一致"

# 真跑产物自带用例（门禁已跑过一遍，这里再单独跑，排除「门禁没跑测试」）
javac -encoding UTF-8 -d .tmp/java-a/out .tmp/java-a/src/nlz/*.java || fail "javac 编译产物失败"
java -Dstdout.encoding=UTF-8 -cp .tmp/java-a/out nlz.ApiTest || fail "产物自带用例失败：java -cp out nlz.ApiTest"

# 真 HTTP：起真实服务，逐条检查状态码与响应体（catches Main 的请求解析/响应写出问题）
java -Dstdout.encoding=UTF-8 -cp .tmp/java-a/out nlz.Main "127.0.0.1:$PORT" >.tmp/java-server.log 2>&1 &
server=$!
cleanup() {
    kill "$server" 2>/dev/null
    wait "$server" 2>/dev/null
}
trap cleanup EXIT
for _ in 1 2 3 4 5 6 7 8 9 10; do
    curl -s -o /dev/null "http://127.0.0.1:$PORT/tasks" && break
    sleep 0.5
done
if ! kill -0 "$server" 2>/dev/null; then
    cat .tmp/java-server.log 2>/dev/null
    fail "HTTP 服务没起来（端口 $PORT 被占？见 .tmp/java-server.log）"
fi
code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
body() { curl -s "$@"; }
base="http://127.0.0.1:$PORT"

created=$(body -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/tasks")
case "$created" in
    *'"title":"买菜"'*) ;;
    *) fail "POST /tasks 响应体不含 title：$created" ;;
esac
case "$created" in
    *'"done":false'*) ;;
    *) fail "POST /tasks 没应用默认值 done=false：$created" ;;
esac
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/tasks")" = "201" ] || fail "POST /tasks 应 201"
[ "$(code "$base/tasks")" = "200" ] || fail "GET /tasks 应 200"
[ "$(code "$base/tasks/999")" = "404" ] || fail "GET /tasks/999 应 404"
case "$(body "$base/tasks/999")" in
    *'任务不存在'*) ;;
    *) fail "404 文案不是 missing_message" ;;
esac
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/tasks")" = "400" ] || fail "空标题应 400"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{}' "$base/tasks")" = "422" ] || fail "缺必填字段应 422"
[ "$(code "$base/tasks/1")" = "200" ] || fail "GET /tasks/1 应 200"
[ "$(code -X PATCH -H 'Content-Type: application/json' -d '{"title":""}' "$base/tasks/1")" = "400" ] || fail "PATCH 空标题应 400"
patched=$(curl -s -w '\n%{http_code}' -X PATCH -H 'Content-Type: application/json' -d '{"title":"买肉"}' "$base/tasks/1")
patch_code=${patched##*$'\n'}
patch_body=${patched%$'\n'*}
[ "$patch_code" = "200" ] || fail "PATCH /tasks/1 应 200（实际 $patch_code：$patch_body）"
case "$patch_body" in
    *'"title":"买肉"'*) ;;
    *) fail "PATCH 响应体没更新：$patch_body" ;;
esac
[ "$(code -X DELETE "$base/tasks/1")" = "204" ] || fail "DELETE /tasks/1 应 204"
[ "$(code -X DELETE "$base/tasks/1")" = "404" ] || fail "重复 DELETE 应 404"
[ "$(code -X PUT -H 'Content-Type: application/json' -d '{"title":"再买"}' "$base/tasks/777")" = "404" ] || fail "PUT 不存在应 404"
[ "$(code "$base/nope")" = "404" ] || fail "未知路径应 404"

trap - EXIT
cleanup
rm -rf .tmp/java-a/out

echo "accept java/httpserver ok"
