#!/usr/bin/env bash
# Flask + sqlite3 栈验收：lock → build 两例 → 槽 路由 = ? 委托 → audit 100% →
# 两遍构建逐字节一致（python 比 sha256）→ 产物 pytest。任何一步失败都 FAIL 退出 1。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
fail() { echo "FAIL: $*"; exit 1; }

rm -rf .tmp/flask-out .tmp/flask-out2 .tmp/flask-multi-out .tmp/flask-multi-out2 \
    .tmp/flask-slot .tmp/flask-slot-out .tmp/flask-required .tmp/flask-required-out \
    .tmp/flask-audit.txt .tmp/flask-multi-audit.txt
mkdir -p .tmp

$PY -m nlz lock >/dev/null || fail "lock"
$PY -m nlz build examples/flask.nlz -o .tmp/flask-out || fail "build examples/flask.nlz"
$PY -m nlz build examples/flask-multi.nlz -o .tmp/flask-multi-out || fail "build examples/flask-multi.nlz"

# 产物的模块边界与两份示例的关键内容
[ -f .tmp/flask-out/app/main.py ] || fail "缺少 app/main.py"
[ -f .tmp/flask-out/app/store.py ] || fail "缺少 app/store.py"
[ -f .tmp/flask-out/tests/test_api.py ] || fail "缺少 tests/test_api.py"
grep -q '@api.post("/todos")' .tmp/flask-out/app/routes.py || fail "缺少 /todos 路由"
grep -q '标题不能为空' .tmp/flask-out/app/models.py || fail "中文规则消息没进产物"
grep -q 'def test_case_1' .tmp/flask-out/tests/test_api.py || fail "缺少单实体用例"
grep -q 'status_code == 422' .tmp/flask-out/tests/test_api.py || fail "缺少必填字段 422 用例"
grep -q '@api.post("/products")' .tmp/flask-multi-out/app/routes.py || fail "缺少 /products 路由"
grep -q '@api.post("/orders")' .tmp/flask-multi-out/app/routes.py || fail "缺少 /orders 路由"
grep -q 'not found' .tmp/flask-multi-out/app/routes.py || fail "英文 404 文案没进产物"
grep -q 'def test_商品_1' .tmp/flask-multi-out/tests/test_api.py || fail "缺少商品用例"
grep -q 'def test_订单_1' .tmp/flask-multi-out/tests/test_api.py || fail "缺少订单用例"

# 单实体的 槽 路由 = ? 必须由 decisions 决定（示例本身用具体值，保证可直接 build）
mkdir -p .tmp/flask-slot
cat > .tmp/flask-slot/flask-slot.nlz <<'NLZ'
包 flask_slot
栈 py/flask/sqlite
实体 条目: id:int, name:str
槽 路由 = ?
规则 name为空 -> 400 "名称不能为空"
测试 POST /items 带 name="" 期望 400
测试 POST /items 带 name="x" 期望 201
测试 GET /items 期望 200
测试 GET /items/999 期望 404
NLZ
cat > .tmp/flask-slot/decisions.json <<'JSON'
{"路由": "/items"}
JSON
$PY -m nlz build .tmp/flask-slot/flask-slot.nlz -o .tmp/flask-slot-out \
    --decisions .tmp/flask-slot/decisions.json || fail "build 槽 路由 = ?"
grep -q '@api.post("/items")' .tmp/flask-slot-out/app/routes.py || fail "槽 路由 决策没进产物"

# 缺必填字段 -> 422（独立说明书）：title 无默认值必填；done 有默认值，省略仍可 201。
mkdir -p .tmp/flask-required
cat > .tmp/flask-required/required.nlz <<'NLZ'
包 flask_required
栈 py/flask/sqlite
实体 任务: id:int, title:str, done:bool=false
测试 POST /tasks 带 done=true 期望 422
测试 PATCH /tasks/1 带 done=true 期望 422
测试 POST /tasks 带 title="x" 期望 201
NLZ
$PY -m nlz build .tmp/flask-required/required.nlz -o .tmp/flask-required-out \
    || fail "build 缺必填字段 422"
grep -q 'status_code == 422' .tmp/flask-required-out/tests/test_api.py || fail "缺少 422 用例"
( cd .tmp/flask-required-out && PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -q -p no:cacheprovider ) \
    || fail "缺必填字段 422 用例没通过"

# audit 必须在跑产物 pytest 之前做：pytest 会在产物目录留下缓存，audit 会判“来源不明”
$PY -m nlz audit --out .tmp/flask-out --sample 8 > .tmp/flask-audit.txt || fail "audit flask"
cat .tmp/flask-audit.txt
grep -q "100.0%" .tmp/flask-audit.txt || fail "flask audit 不是 100%"
$PY -m nlz audit --out .tmp/flask-multi-out --sample 8 > .tmp/flask-multi-audit.txt \
    || fail "audit flask-multi"
cat .tmp/flask-multi-audit.txt
grep -q "100.0%" .tmp/flask-multi-audit.txt || fail "flask-multi audit 不是 100%"

# 确定性：第二次全新构建，逐文件 sha256 必须一致
$PY -m nlz build examples/flask.nlz -o .tmp/flask-out2 >/dev/null || fail "第二次 build flask"
$PY -m nlz build examples/flask-multi.nlz -o .tmp/flask-multi-out2 >/dev/null \
    || fail "第二次 build flask-multi"
if ! $PY - <<'PY'
import hashlib
import sys
from pathlib import Path


def tree(root):
    base = Path(root)
    return {
        path.relative_to(base).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }


pairs = [
    (".tmp/flask-out", ".tmp/flask-out2"),
    (".tmp/flask-multi-out", ".tmp/flask-multi-out2"),
]
ok = True
for left, right in pairs:
    first, second = tree(left), tree(right)
    if first != second:
        ok = False
        only_left = sorted(set(first) - set(second))
        only_right = sorted(set(second) - set(first))
        changed = sorted(name for name in set(first) & set(second) if first[name] != second[name])
        print(f"FAIL: {left} != {right}")
        print(f"  only-left={only_left}")
        print(f"  only-right={only_right}")
        print(f"  changed={changed}")
if not ok:
    sys.exit(1)
print("sha256 identical: .tmp/flask-out vs .tmp/flask-out2")
print("sha256 identical: .tmp/flask-multi-out vs .tmp/flask-multi-out2")
PY
then
    fail "两遍构建不是逐字节一致"
fi

# 真跑产物测试（构建门禁已跑过；这里独立再跑，并避免留下缓存）
( cd .tmp/flask-out && PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -q -p no:cacheprovider ) \
    || fail "flask 产物 pytest"
( cd .tmp/flask-multi-out && PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -q -p no:cacheprovider ) \
    || fail "flask-multi 产物 pytest"

echo "accept flask ok"
