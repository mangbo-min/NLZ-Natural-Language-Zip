#!/usr/bin/env bash
# ts/node 验收：锁 → 两份样例真构建（门禁含 tsc 类型检查 / tsc 编译 / node --test）
# → 结构断言 → 逐行溯源 100% → 真跑产物自带测试 → 两遍构建 sha256 一致 → 真 HTTP 冒烟。
# 任何一步失败：打印 FAIL 并以 1 退出。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
PORT=${PORT:-$(${PY:-python} -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()' 2>/dev/null)}
[ -n "$PORT" ] || { echo "FAIL: 拿不到空闲端口"; exit 1; }
fail() { echo "FAIL: $*"; exit 1; }
server=""
cleanup() { [ -n "$server" ] && kill "$server" 2>/dev/null; }
trap cleanup EXIT

rm -rf .tmp/tsnode-a .tmp/tsnode-b .tmp/tsnode-multi
mkdir -p .tmp

# 1) 模板锁：改了模板必须重锁（templates.lock 共享，主代理统一重锁）
$PY -m nlz lock >/dev/null || fail "lock"

# 2) 两份说明书真构建：build 自带门禁（离线，tsc 与 node --test 都在里面）
$PY -m nlz build examples/tsnode.nlz -o .tmp/tsnode-a || fail "build tsnode"
$PY -m nlz build examples/tsnode.nlz -o .tmp/tsnode-b || fail "build tsnode（第二遍）"
$PY -m nlz build examples/tsnode-multi.nlz -o .tmp/tsnode-multi || fail "build tsnode-multi"

# 3) 结构断言：单实体与多实体都要落到正确的类型 / 路由 / 用例
grep -q "export interface 任务" .tmp/tsnode-a/src/types.ts || fail "缺少任务类型"
grep -q 'const 任务_ROUTE = "/tasks"' .tmp/tsnode-a/src/routes.ts || fail "缺少任务路由"
grep -q 'test("test_case_1"' .tmp/tsnode-a/tests/api.test.mjs || fail "缺少单实体用例"
grep -q "export interface 商品" .tmp/tsnode-multi/src/types.ts || fail "缺少商品类型"
grep -q "export interface 订单" .tmp/tsnode-multi/src/types.ts || fail "缺少订单类型"
grep -q 'const 商品_ROUTE = "/products"' .tmp/tsnode-multi/src/routes.ts || fail "缺少商品路由"
grep -q 'const 订单_ROUTE = "/orders"' .tmp/tsnode-multi/src/routes.ts || fail "缺少订单路由"
grep -q 'test("test_订单_1"' .tmp/tsnode-multi/tests/api.test.mjs || fail "缺少订单用例"

# 4) 逐行溯源 100%
$PY -m nlz audit --out .tmp/tsnode-a --sample 8 | grep -q "100.0%" || fail "单实体产物没做到 100% 可追溯"
$PY -m nlz audit --out .tmp/tsnode-multi --sample 8 | grep -q "100.0%" || fail "多实体产物没做到 100% 可追溯"

# 5) 真跑产物自带测试（不只看门禁返回 0）
( cd .tmp/tsnode-a && node --test tests/api.test.mjs ) || fail "单实体产物 node --test"
( cd .tmp/tsnode-multi && node --test tests/api.test.mjs ) || fail "多实体产物 node --test"

# 5.5) 语义对齐 py/pydantic：必填缺失 → 422（用例已在上面的 node --test 里真跑），
#      说明书里的默认值要真的落库（状态码测不出来，只能直接查响应体）
cat > .tmp/tsnode-semantics.mjs <<'JS'
import assert from "node:assert/strict";

import { handle as task, reset as resetTasks } from "./tsnode-a/dist/routes.js";
import { handle as product, reset as resetProducts } from "./tsnode-multi/dist/routes.js";

// 必填 = 没有默认值的可写字段：title 缺了就该 422，POST / PATCH 一致
resetTasks();
assert.equal(task("POST", "/tasks", { done: true }).status, 422, "缺必填字段应 422");
assert.equal(task("PATCH", "/tasks/1", { done: true }).status, 422, "PATCH 缺必填字段应 422");
assert.equal(task("POST", "/tasks", {}).status, 422, "空请求体应 422");

// done:bool=false 的默认值：POST 不带它也要落成 false，GET 回来还是 false
const created = task("POST", "/tasks", { title: "买菜" });
assert.equal(created.status, 201);
assert.equal(created.body.done, false, "done 默认值应为 false");
assert.equal(task("GET", "/tasks").body[0].done, false, "GET 回来 done 仍应为 false");

// 非中性默认值：price:int=0、stock:int=3、featured:bool=true
resetProducts();
const made = product("POST", "/products", { name: "铅笔" });
assert.equal(made.status, 201);
assert.deepEqual(
  { price: made.body.price, stock: made.body.stock, featured: made.body.featured },
  { price: 0, stock: 3, featured: true },
  "说明书的字段默认值没生效",
);
const listed = product("GET", "/products").body[0];
assert.deepEqual({ stock: listed.stock, featured: listed.featured }, { stock: 3, featured: true });
console.log("semantics ok: 必填缺失 422；price=0 stock=3 featured=true 落库生效");
JS
node .tmp/tsnode-semantics.mjs || fail "必填 422 或字段默认值没生效"

# 6) 确定性：两遍展开（含 tsc 编译产物）逐字节一致，用 python 比 sha256（Windows 的 diff 不可靠）
$PY - .tmp/tsnode-a .tmp/tsnode-b <<'PY' || fail "两遍构建 sha256 不一致"
import hashlib
import pathlib
import sys


def snapshot(root: str) -> dict:
    base = pathlib.Path(root)
    return {
        path.relative_to(base).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }


left, right = snapshot(sys.argv[1]), snapshot(sys.argv[2])
if left != right:
    for name in sorted(set(left) | set(right)):
        if left.get(name) != right.get(name):
            print(f"  差异: {name}: {left.get(name)} != {right.get(name)}")
    sys.exit(1)
print(f"determinism ok: {len(left)} files sha256 match")
PY

# 7) 真 HTTP：用编译后的 dist/server.js 起进程，五个状态码都验一遍
if command -v curl >/dev/null 2>&1; then
    ( cd .tmp/tsnode-a && exec env PORT="$PORT" node dist/server.js ) >.tmp/tsnode-server.log 2>&1 &
    server=$!
    ready=""
    for _ in $(seq 1 50); do
        if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 1 "http://127.0.0.1:$PORT/tasks")" = "200" ]; then
            ready=1
            break
        fi
        sleep 0.1
    done
    if [ -z "$ready" ]; then
        kill "$server" 2>/dev/null
        wait "$server" 2>/dev/null
        fail "dist/server.js 没起来（见 .tmp/tsnode-server.log）"
    fi
    code() { curl -s -o /dev/null -w "%{http_code}" --max-time 2 "$@"; }
    base="http://127.0.0.1:$PORT"
    [ "$(code "$base/tasks")" = "200" ] || fail "GET /tasks 应 200"
    [ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":"买菜"}' "$base/tasks")" = "201" ] \
        || fail "POST /tasks 应 201"
    [ "$(code -X POST -H 'Content-Type: application/json' -d '{"title":""}' "$base/tasks")" = "400" ] \
        || fail "空标题应 400"
    [ "$(code "$base/tasks/999")" = "404" ] || fail "GET /tasks/999 应 404"
    [ "$(code -X DELETE "$base/tasks/999")" = "404" ] || fail "DELETE /tasks/999 应 404"
    json=$(curl -s --max-time 2 "$base/tasks")
    case "$json" in
        *'"done":false'*) ;;
        *) fail "默认值没落库：GET /tasks 应含 done:false（实际：$json）" ;;
    esac
    kill "$server" 2>/dev/null
    wait "$server" 2>/dev/null
    echo "HTTP 冒烟 ok：200 / 201 / 400 / 404 / 404"
else
    echo "skip: 没有 curl，跳过 HTTP 冒烟"
fi

echo "accept ok"
