#!/usr/bin/env bash
# 验收：cpp/dll（C++17 动态库，`extern "C" __declspec(dllexport) int nlz_handle`）
# 流程：lock → 两份 build（门禁里真编译 DLL + 真跑 C 编译的宿主）→ 产物文件检查 → audit 100% →
#       两遍构建 sha256 一致（clean 后整棵树只比源码）→ 从产物源码重编 DLL/宿主并真跑 →
#       导出表检查 + 依赖链检查（不能依赖 libstdc++/libwinpthread DLL）+ 「缺 DLL 必须失败」负例。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
export PATH="/d/tools/mingw64/bin:$PATH"
PY=${PYTHON:-python}
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/cppdll-a .tmp/cppdll-b .tmp/cppdll-multi .tmp/cppdll-smoke .tmp/cppdll-multi-smoke
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 门禁（g++ 编 DLL + gcc 编 C 宿主 + 宿主逐条断言）全绿。
started=$SECONDS
nlz build examples/cppdll.nlz -o .tmp/cppdll-a || fail "build examples/cppdll.nlz（第一次）"
first=$((SECONDS - started))
started=$SECONDS
nlz build examples/cppdll.nlz -o .tmp/cppdll-b || fail "build examples/cppdll.nlz（第二次）"
second=$((SECONDS - started))
started=$SECONDS
nlz build examples/cppdll-multi.nlz -o .tmp/cppdll-multi || fail "build examples/cppdll-multi.nlz（多实体）"
multi=$((SECONDS - started))

for f in src/json.hpp src/models.hpp src/store.hpp src/routes.hpp src/routes.cpp src/dll.cpp tests/host.c; do
    [ -f ".tmp/cppdll-a/$f" ] || fail "缺少产物 $f"
done
[ ! -e .tmp/cppdll-a/nlz_cppcrud.dll ] || fail "clean 门禁没清掉 nlz_cppcrud.dll（会被 audit 当成来源不明）"
[ ! -e .tmp/cppdll-a/host.exe ] || fail "clean 门禁没清掉 host.exe"

nlz audit --out .tmp/cppdll-a --sample 8 | grep -q "100.0%" || fail "单实体 audit 没做到 100% 可追溯"
nlz audit --out .tmp/cppdll-multi --sample 8 | grep -q "100.0%" || fail "多实体 audit 没做到 100% 可追溯"

# 多实体：两个资源的路由 / 规则 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"/products"' .tmp/cppdll-multi/src/models.hpp || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/cppdll-multi/src/models.hpp || fail "多实体缺少订单路由"
grep -q '商品名不能为空' .tmp/cppdll-multi/src/models.hpp || fail "多实体缺少商品规则消息"
grep -q '备注不能为空' .tmp/cppdll-multi/src/models.hpp || fail "多实体缺少订单规则消息"
grep -q '"/orders", 201' .tmp/cppdll-multi/tests/host.c || fail "多实体缺少订单用例"

# 确定性：两次展开逐字节一致（编译产物已由门禁 clean 层删掉，整棵树直接比）
hash_tree() {
    ( cd "$1" && find . -type f | LC_ALL=C sort | while read -r path; do sha256sum "$path"; done )
}
[ "$(hash_tree .tmp/cppdll-a)" = "$(hash_tree .tmp/cppdll-b)" ] || fail "两次展开 sha256 不一致"

# 真跑：从产物源码重新编 DLL（g++）+ 宿主（gcc，C 编译），产物目录保持纯展开状态
mkdir -p .tmp/cppdll-smoke
( cd .tmp/cppdll-smoke \
    && g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../cppdll-a/src -shared -static \
           -o nlz_cppcrud.dll ../cppdll-a/src/routes.cpp ../cppdll-a/src/dll.cpp \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -o host.exe ../cppdll-a/tests/host.c ) \
    || fail "从产物源码重编 DLL / 宿主失败"
( cd .tmp/cppdll-smoke && ./host.exe ) || fail "宿主用例没通过（C 宿主动态加载 C++ DLL）"

# 导出表：必须是未经 C++ 修饰的 nlz_handle；宿主不能静态导入这个 DLL
objdump -p .tmp/cppdll-smoke/nlz_cppcrud.dll | grep -q "nlz_handle" || fail "DLL 导出表里没有 nlz_handle"
if objdump -p .tmp/cppdll-smoke/nlz_cppcrud.dll | grep -q "_Z[0-9]"; then
    fail "DLL 导出表里有 C++ 修饰符号（extern \"C\" 没生效）"
fi
if objdump -p .tmp/cppdll-smoke/host.exe | grep -qi "nlz_cppcrud"; then
    fail "host.exe 的导入表里有 nlz_cppcrud.dll（说明是静态链接，不是动态加载）"
fi
# 依赖链：只允许系统 DLL；出现 MinGW 运行时 DLL 就意味着换台机器跑不起来
deps=$(objdump -p .tmp/cppdll-smoke/nlz_cppcrud.dll | sed -n 's/.*DLL Name: //p' | tr -d '\r')
for dep in $deps; do
    case "$dep" in
        KERNEL32.dll|api-ms-win-crt-*.dll) ;;
        *) fail "DLL 运行时依赖 $dep（应该是 -static，只依赖系统 UCRT/KERNEL32）" ;;
    esac
done

# 负例：把 DLL 拿走，宿主必须失败（真在运行时解析符号）
( cd .tmp/cppdll-smoke \
    && mv nlz_cppcrud.dll nlz_cppcrud.dll.bak \
    && ./host.exe >/dev/null 2>&1; code=$?; mv nlz_cppcrud.dll.bak nlz_cppcrud.dll; exit "$code" ) \
    && fail "DLL 缺失时宿主居然成功了（说明没有真的动态加载）"

# 响应体语义：说明书没写的 done=false 必须由 POST 默认值补上（状态码断言看不见这一点）
mkdir -p .tmp/cppdll-probe
cat > .tmp/cppdll-probe/probe.c <<'PROBE'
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
gcc -std=c11 -O1 -Wall -Wextra -Werror -o .tmp/cppdll-probe/probe.exe .tmp/cppdll-probe/probe.c \
    || fail "probe 编译失败"
.tmp/cppdll-probe/probe.exe .tmp/cppdll-smoke/nlz_cppcrud.dll \
    || fail "POST 没应用说明书里的默认值 done=false（响应体见上）"

# 多实体也真跑一遍
mkdir -p .tmp/cppdll-multi-smoke
( cd .tmp/cppdll-multi-smoke \
    && g++ -std=c++17 -O1 -Wall -Wextra -Werror -I../cppdll-multi/src -shared -static \
           -o nlz_cppcrud.dll ../cppdll-multi/src/routes.cpp ../cppdll-multi/src/dll.cpp \
    && gcc -std=c11 -O1 -Wall -Wextra -Werror -o host.exe ../cppdll-multi/tests/host.c \
    && ./host.exe ) || fail "多实体宿主用例没通过"

echo "accept cpp/dll ok（构建耗时：第 1 遍 ${first}s / 第 2 遍 ${second}s / 多实体 ${multi}s）"
