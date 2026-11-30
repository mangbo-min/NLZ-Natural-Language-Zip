#!/usr/bin/env bash
# 验收：go/net-http（Go 1.27 + 标准库 net/http，零第三方依赖）
# 流程：lock → build 两份（门禁里 go test / go vet 真跑产物用例）→ audit 100%
#       → 两遍构建 sha256 逐字节一致 → 真 HTTP 冒烟（curl 优先，没有就用 python）。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
ROOT=$(pwd)
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

# 工具链：优先用本机装好的 Go（D:/tools/go1.27.4），保证门禁版本确定。
GO_HOME=${GO_HOME:-/d/tools/go1.27.4}
if [ -x "$GO_HOME/bin/go.exe" ] || [ -x "$GO_HOME/bin/go" ]; then
    PATH="$GO_HOME/bin:$PATH"
fi
export PATH
command -v go >/dev/null 2>&1 || fail "找不到 go（把 $GO_HOME/bin 加进 PATH）"
echo "go: $(go version)"

rm -rf .tmp/go-a .tmp/go-b .tmp/go-multi .tmp/go-server .tmp/go-server.exe .tmp/go-server.log
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 产物里的 go test / go vet 门禁全绿。
nlz build examples/go.nlz -o .tmp/go-a || fail "build examples/go.nlz（第一次）"
nlz build examples/go.nlz -o .tmp/go-b || fail "build examples/go.nlz（第二次）"
nlz build examples/go-multi.nlz -o .tmp/go-multi || fail "build examples/go-multi.nlz（多实体）"

for f in go.mod models.go store.go routes.go main.go api_test.go map.json manifest.json; do
    [ -f ".tmp/go-a/$f" ] || fail "缺少产物 $f"
done

nlz audit --out .tmp/go-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/go-multi --sample 8 | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 用例都真的进了产物（不是只有第一个实体）
grep -q 'Route:   "/products"' .tmp/go-multi/models.go || fail "多实体缺少商品路由"
grep -q 'Route:   "/orders"' .tmp/go-multi/models.go || fail "多实体缺少订单路由"
grep -q 'func Test_test_商品_1' .tmp/go-multi/api_test.go || fail "多实体缺少商品用例"
grep -q 'func Test_test_订单_1' .tmp/go-multi/api_test.go || fail "多实体缺少订单用例"
# 中文实体/字段名不许变成 Go 标识符：只应以字符串出现
grep -q 'Name: "名称"' .tmp/go-multi/models.go || fail "多实体中文字段没进字符串表"
grep -q 'Ident:   "商品"' .tmp/go-multi/models.go || fail "多实体中文实体名没进字符串表"

# 确定性：两次展开逐字节一致（go test / go vet 不在产物目录留文件）
hash_tree() { ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done ); }
[ "$(hash_tree .tmp/go-a)" = "$(hash_tree .tmp/go-b)" ] || fail "两次展开 sha256 不一致"

# 真实 HTTP：产物自带服务器能起，把 201/200/400/404/422/204 全打一遍
# （catches main.go 的请求解析与 state 累积；直接调 Handle 的用例抓不到这些）
( cd .tmp/go-a && go build -o "$ROOT/.tmp/go-server.exe" . ) || fail "go build 产物服务"
[ -x .tmp/go-server.exe ] || fail "找不到产物二进制：.tmp/go-server.exe"

CURL=""
command -v curl >/dev/null 2>&1 && CURL=$(command -v curl)
[ -n "$CURL" ] || echo "note: 没有 curl，改用 python 内置 urllib 冒烟"

"./.tmp/go-server.exe" "127.0.0.1:$PORT" >.tmp/go-server.log 2>&1 &
server=$!
cleanup() {
    kill "$server" 2>/dev/null
    wait "$server" 2>/dev/null
    rm -f .tmp/go-server.exe
}
trap cleanup EXIT

BASE="http://127.0.0.1:$PORT"
request() {
    # request METHOD PATH [BODY] → 打印状态码
    local method=$1 path=$2 body=${3-}
    if [ -n "$CURL" ]; then
        if [ -n "$body" ]; then
            "$CURL" -s -o /dev/null -w '%{http_code}' -X "$method" \
                -H 'Content-Type: application/json' -d "$body" "$BASE$path"
        else
            "$CURL" -s -o /dev/null -w '%{http_code}' -X "$method" "$BASE$path"
        fi
        return
    fi
    "$PY" -c '
import sys, urllib.request, urllib.error

method, url, body = sys.argv[1], sys.argv[2], sys.argv[3]
data = body.encode("utf-8") if body else None
request = urllib.request.Request(url, data=data, method=method)
if data is not None:
    request.add_header("Content-Type", "application/json")
try:
    with urllib.request.urlopen(request) as response:
        sys.stdout.write(str(response.status))
except urllib.error.HTTPError as error:
    sys.stdout.write(str(error.code))
except urllib.error.URLError:
    sys.stdout.write("000")
' "$method" "$BASE$path" "$body"
}

ready=no
for _ in $(seq 1 50); do
    if [ "$(request GET /tasks)" = "200" ]; then ready=yes; break; fi
    sleep 0.1
done
[ "$ready" = yes ] || fail "服务没起来（见 .tmp/go-server.log）"

[ "$(request POST /tasks '{"title":"买菜"}')" = "201" ] || fail "POST /tasks 应 201"
[ "$(request GET /tasks)" = "200" ] || fail "GET /tasks 应 200"
[ "$(request GET /tasks/999)" = "404" ] || fail "GET /tasks/999 应 404"
[ "$(request POST /tasks '{"title":""}')" = "400" ] || fail "空标题应 400"
[ "$(request POST /tasks '{}')" = "422" ] || fail "缺必填字段应 422"
[ "$(request DELETE /tasks/1)" = "204" ] || fail "DELETE /tasks/1 应 204"
[ "$(request GET /tasks)" = "200" ] || fail "DELETE 后列表应 200"

cleanup
trap - EXIT

echo "accept go/net-http ok"
