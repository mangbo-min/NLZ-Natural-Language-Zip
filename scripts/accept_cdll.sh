#!/usr/bin/env bash
# 验收：c/dll（C11 动态库，导出 C ABI `nlz_handle`；宿主动态加载，不是静态链接）
# 流程：lock → 两份 build（门禁里真编译 DLL + 真跑宿主）→ 产物文件检查 → audit 100% →
#       两遍构建 sha256 一致（clean 后整棵树只比源码）→ 从产物源码重编 DLL/宿主并真跑 →
#       导出表检查 + 「缺 DLL 必须失败」负例。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
export PATH="/d/tools/mingw64/bin:$PATH"
PY=${PYTHON:-python}
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/cdll-a .tmp/cdll-b .tmp/cdll-multi .tmp/cdll-smoke .tmp/cdll-multi-smoke
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 门禁（gcc 编 DLL + gcc 编宿主 + 宿主逐条断言）全绿。
started=$SECONDS
nlz build examples/cdll.nlz -o .tmp/cdll-a || fail "build examples/cdll.nlz（第一次）"
first=$((SECONDS - started))
started=$SECONDS
nlz build examples/cdll.nlz -o .tmp/cdll-b || fail "build examples/cdll.nlz（第二次）"
second=$((SECONDS - started))
started=$SECONDS
nlz build examples/cdll-multi.nlz -o .tmp/cdll-multi || fail "build examples/cdll-multi.nlz（多实体）"
multi=$((SECONDS - started))

for f in src/json.h src/json.c src/models.h src/models.c src/store.h src/store.c \
         src/routes.h src/routes.c src/dll.c tests/host.c; do
    [ -f ".tmp/cdll-a/$f" ] || fail "缺少产物 $f"
done
[ ! -e .tmp/cdll-a/nlz_crud.dll ] || fail "clean 门禁没清掉 nlz_crud.dll（会被 audit 当成来源不明）"
[ ! -e .tmp/cdll-a/host.exe ] || fail "clean 门禁没清掉 host.exe"

nlz audit --out .tmp/cdll-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/cdll-multi --sample 8 | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 规则 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"/products"' .tmp/cdll-multi/src/models.c || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/cdll-multi/src/models.c || fail "多实体缺少订单路由"
grep -q '商品名不能为空' .tmp/cdll-multi/src/models.c || fail "多实体缺少商品规则消息"
grep -q '备注不能为空' .tmp/cdll-multi/src/models.c || fail "多实体缺少订单规则消息"
grep -q '"/orders", 201' .tmp/cdll-multi/tests/host.c || fail "多实体缺少订单用例"

# 确定性：两次展开逐字节一致（编译产物已由门禁 clean 层删掉，整棵树直接比）
hash_tree() {
    ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done )
}
[ "$(hash_tree .tmp/cdll-a)" = "$(hash_tree .tmp/cdll-b)" ] || fail "两次展开 sha256 不一致"

# 真跑：从产物源码重新编 DLL + 宿主（产物目录本身保持纯展开状态）
mkdir -p .tmp/cdll-smoke
( cd .tmp/cdll-smoke \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -I../cdll-a/src -shared -o nlz_crud.dll \
           ../cdll-a/src/json.c ../cdll-a/src/models.c ../cdll-a/src/store.c \
           ../cdll-a/src/routes.c ../cdll-a/src/dll.c \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -o host.exe ../cdll-a/tests/host.c ) \
    || fail "从产物源码重编 DLL / 宿主失败"
( cd .tmp/cdll-smoke && ./host.exe ) || fail "宿主用例没通过（动态加载 + 跨模块调用）"

# 导出表：必须有 nlz_handle；宿主的导入表里不能出现这个 DLL（否则就不是动态加载）
objdump -p .tmp/cdll-smoke/nlz_crud.dll | grep -q "nlz_handle" || fail "DLL 导出表里没有 nlz_handle"
objdump -p .tmp/cdll-smoke/nlz_crud.dll | grep -q "_Z.*nlz_handle" && fail "导出符号被 C++ 修饰了"
if objdump -p .tmp/cdll-smoke/host.exe | grep -qi "nlz_crud"; then
    fail "host.exe 的导入表里有 nlz_crud.dll（说明是静态链接，不是动态加载）"
fi
[ "$(objdump -p .tmp/cdll-smoke/nlz_crud.dll | grep -c '+base\[')" -ge 1 ] || fail "DLL 导出表是空的"

# 负例：把 DLL 拿走，宿主必须失败（真在运行时解析符号）
( cd .tmp/cdll-smoke \
    && mv nlz_crud.dll nlz_crud.dll.bak \
    && ./host.exe >/dev/null 2>&1; code=$?; mv nlz_crud.dll.bak nlz_crud.dll; exit "$code" ) \
    && fail "DLL 缺失时宿主居然成功了（说明没有真的动态加载）"

# 响应体语义：说明书没写的 done=false 必须由 POST 默认值补上（状态码断言看不见这一点）
mkdir -p .tmp/cdll-probe
cat > .tmp/cdll-probe/probe.c <<'PROBE'
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef int (*nlz_handle_fn)(const char *, const char *, const char *, char *, int);

int main(int argc, char **argv) {
    HMODULE module = NULL;
    FARPROC symbol = NULL;
    nlz_handle_fn nlz_handle = NULL;
    char response[4096];
    int status = 0;
    int ok = 0;
    if (argc < 2) {
        fprintf(stderr, "用法：probe <dll>\n");
        return 2;
    }
    module = LoadLibraryA(argv[1]);
    if (module == NULL) {
        fprintf(stderr, "probe：LoadLibraryA 失败（%lu）\n", (unsigned long)GetLastError());
        return 2;
    }
    symbol = GetProcAddress(module, "nlz_handle");
    if (symbol == NULL) {
        fprintf(stderr, "probe：没有导出 nlz_handle\n");
        FreeLibrary(module);
        return 2;
    }
    memcpy(&nlz_handle, &symbol, sizeof nlz_handle);
    status = nlz_handle("POST", "/tasks", "{\"title\":\"带默认值\"}", response, (int)sizeof response);
    printf("probe：POST /tasks -> %d %s\n", status, response);
    ok = status == 201 && strstr(response, "\"done\":false") != NULL;
    FreeLibrary(module);
    return ok ? 0 : 1;
}
PROBE
gcc -std=c11 -O1 -Wall -Wextra -Werror -o .tmp/cdll-probe/probe.exe .tmp/cdll-probe/probe.c \
    || fail "probe 编译失败"
.tmp/cdll-probe/probe.exe .tmp/cdll-smoke/nlz_crud.dll \
    || fail "POST 没应用说明书里的默认值 done=false（响应体见上）"

# 多实体也真跑一遍
mkdir -p .tmp/cdll-multi-smoke
( cd .tmp/cdll-multi-smoke \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -I../cdll-multi/src -shared -o nlz_crud.dll \
           ../cdll-multi/src/json.c ../cdll-multi/src/models.c ../cdll-multi/src/store.c \
           ../cdll-multi/src/routes.c ../cdll-multi/src/dll.c \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -o host.exe ../cdll-multi/tests/host.c \
    && ./host.exe ) || fail "多实体宿主用例没通过"

echo "accept c/dll ok（构建耗时：第 1 遍 ${first}s / 第 2 遍 ${second}s / 多实体 ${multi}s）"
