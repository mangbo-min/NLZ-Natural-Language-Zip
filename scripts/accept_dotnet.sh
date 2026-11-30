#!/usr/bin/env bash
# 验收：dotnet/http（C# + .NET 8 System.Net.HttpListener，零 NuGet）
# 流程：lock → 两份 build（门禁里真跑 dotnet build + dotnet exec --test + 清理）→ audit 100%
#       → 同一说明书两遍构建 sha256 一致 → 真 HTTP 冒烟（HttpListener + curl，按说明书用例顺序）。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
# 本机 .NET 8 SDK 在 D:/tools/dotnet；系统 PATH 里的 C:\Program Files\dotnet 残破不可用。
export PATH="/d/tools/dotnet:$PATH"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/dotnet-a .tmp/dotnet-b .tmp/dotnet-multi .tmp/dotnet-server.log
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = gate 里 dotnet build + 逐条 --test 全绿。
nlz build examples/dotnet.nlz -o .tmp/dotnet-a || fail "build examples/dotnet.nlz（第一次）"
nlz build examples/dotnet.nlz -o .tmp/dotnet-b || fail "build examples/dotnet.nlz（第二次）"
nlz build examples/dotnet-multi.nlz -o .tmp/dotnet-multi || fail "build examples/dotnet-multi.nlz（多实体）"

for out in .tmp/dotnet-a .tmp/dotnet-multi; do
    for file in App.csproj NuGet.config Models.cs Json.cs Store.cs Routes.cs ApiTest.cs Program.cs; do
        [ -f "$out/$file" ] || fail "缺少产物 $out/$file"
    done
    # 零 NuGet：项目里不许出现 PackageReference；也不生成工作区里的 apphost exe。
    grep -q "PackageReference" "$out/App.csproj" && fail "$out/App.csproj 里出现了 PackageReference（应零依赖）"
    grep -q "<UseAppHost>false</UseAppHost>" "$out/App.csproj" || fail "$out/App.csproj 没关掉 apphost"
    [ -e "$out/bin" ] && fail "$out 里残留 bin（clean 门禁没生效）"
    [ -e "$out/obj" ] && fail "$out 里残留 obj（clean 门禁没生效）"
done

# 逐行溯源必须 100%
for out in .tmp/dotnet-a .tmp/dotnet-multi; do
    report=$(nlz audit --out "$out" --sample 8) || fail "audit $out"
    echo "$report" | grep -q "^ok:" || fail "audit $out 不是 ok：$report"
    echo "$report" | grep -q "100.0%" || fail "audit $out 没做到 100% 可追溯：$report"
done

# 多实体：两个资源的路由 / 字段 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"/products"' .tmp/dotnet-multi/Models.cs || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/dotnet-multi/Models.cs || fail "多实体缺少订单路由"
grep -q 'Name = "商品"' .tmp/dotnet-multi/Models.cs || fail "多实体缺少商品实体名（中文名应保留为字符串常量）"
grep -q 'Name = "订单"' .tmp/dotnet-multi/Models.cs || fail "多实体缺少订单实体名（中文名应保留为字符串常量）"
grep -q 'Status = 422' .tmp/dotnet-multi/ApiTest.cs || fail "多实体缺少 422 用例"

# 确定性：两次展开的 sha256 一致（bin/obj 已被 clean 门禁删掉，剩下全是模板展开的文件）
"$PY" - .tmp/dotnet-a .tmp/dotnet-b <<'PY' || fail "两次 build 产物的 sha256 不一致"
"""逐文件 sha256 比较两次展开：文件集合一致，且每个文件哈希相同。"""
import hashlib
import sys
from pathlib import Path


def digest_tree(root):
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    return {relative: hashlib.sha256((root / relative).read_bytes()).hexdigest() for relative in files}


left, right = (Path(arg) for arg in sys.argv[1:3])
left_digests, right_digests = digest_tree(left), digest_tree(right)
if left_digests.keys() != right_digests.keys():
    print(f"file sets differ: {sorted(left_digests)} != {sorted(right_digests)}")
    raise SystemExit(1)
for relative in left_digests:
    if left_digests[relative] != right_digests[relative]:
        print(f"sha256 differ: {relative}")
        raise SystemExit(1)
print(f"sha256-identical: {len(left_digests)} files")
PY

# 真 HTTP 冒烟：重新构建产物（gate 已清 bin/obj），用 HttpListener 起服务，curl 按用例顺序打。
# 注意：必须用 `dotnet exec`（工作区外宿主进程）。工作区里的 apphost exe 会被沙箱禁掉 HTTP.sys。
( cd .tmp/dotnet-a && dotnet build --nologo -v q ) || fail "冒烟前的 dotnet build"
DLL=".tmp/dotnet-a/bin/Debug/net8.0/App.dll"
[ -f "$DLL" ] || fail "找不到产物 $DLL"
dotnet exec "$DLL" --port "$PORT" >.tmp/dotnet-server.log 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do
    grep -q "listening on" .tmp/dotnet-server.log 2>/dev/null && break
    kill -0 "$server" 2>/dev/null || break
    sleep 0.2
done
grep -q "listening on" .tmp/dotnet-server.log || fail "HttpListener 没起来：$(tail -3 .tmp/dotnet-server.log)"

code() { curl -s -o /dev/null -w "%{http_code}" "$@"; }
base="http://127.0.0.1:$PORT"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/todos")" = "201" ] || fail "POST /todos 应 201"
[ "$(code "$base/todos")" = "200" ] || fail "GET /todos 应 200"
[ "$(code "$base/todos/1")" = "200" ] || fail "GET /todos/1 应 200"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/todos")" = "400" ] || fail "空标题应 400"
[ "$(code -X POST -H 'Content-Type: application/json' -d '{"done":true}' "$base/todos")" = "422" ] || fail "缺必填 title 应 422"
[ "$(code -X PATCH -H 'Content-Type: application/json' -d '{"title":"买牛奶"}' "$base/todos/1")" = "200" ] || fail "PATCH /todos/1 应 200"
[ "$(code -X PATCH -H 'Content-Type: application/json' -d '{"title":""}' "$base/todos/1")" = "400" ] || fail "PATCH 空标题应 400"
[ "$(code -X DELETE "$base/todos/1")" = "204" ] || fail "DELETE /todos/1 应 204"
[ "$(code -X DELETE "$base/todos/999")" = "404" ] || fail "DELETE /todos/999 应 404"

kill "$server" 2>/dev/null
wait "$server" 2>/dev/null
trap - EXIT
# 冒烟用的 bin/obj 也清掉，产物目录回到「只有模板展开的文件」。
rm -rf .tmp/dotnet-a/bin .tmp/dotnet-a/obj

echo "accept dotnet/http ok"
