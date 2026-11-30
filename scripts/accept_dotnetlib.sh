#!/usr/bin/env bash
# 验收：dotnet/classlib（C# .NET 8 类库 DLL + 零 NuGet 测试宿主）
# 流程：lock → 两份 build（门禁里真跑：类库 build → 宿主 build → 宿主逐条断言 + 清理 bin/obj）
#       → 检查产物（App.dll 已被 clean 门禁删掉、源文件保留、零 PackageReference）
#       → 同一说明书两遍构建 sha256 一致 → audit 100%
#       → 重新构建，确认产出 App.dll / Host.dll 并真跑宿主用例，再清理干净。
# 任何一步失败打印 FAIL 并退出 1；不接受「看着像成功」。
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python}
# 本机 .NET 8 SDK 在 D:/tools/dotnet；系统 PATH 里的 C:\Program Files\dotnet 残破不可用。
export PATH="/d/tools/dotnet:$PATH"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
fail() { echo "FAIL: $*"; exit 1; }
nlz() { PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m nlz "$@"; }

rm -rf .tmp/dotnetlib-a .tmp/dotnetlib-b .tmp/dotnetlib-multi
mkdir -p .tmp

nlz lock >/dev/null || fail "lock"

# 两次构建同一份说明书：build 返回 0 = 门禁里类库/宿主 build + 宿主逐条断言全绿。
nlz build examples/dotnetlib.nlz -o .tmp/dotnetlib-a || fail "build examples/dotnetlib.nlz（第一次）"
nlz build examples/dotnetlib.nlz -o .tmp/dotnetlib-b || fail "build examples/dotnetlib.nlz（第二次）"
nlz build examples/dotnetlib-multi.nlz -o .tmp/dotnetlib-multi || fail "build examples/dotnetlib-multi.nlz（多实体）"

SOURCES="Nlz.csproj NuGet.config Models.cs Json.cs Store.cs Routes.cs tests/Host.csproj tests/Program.cs"
for out in .tmp/dotnetlib-a .tmp/dotnetlib-multi; do
    for file in $SOURCES; do
        [ -f "$out/$file" ] || fail "缺少产物 $out/$file"
    done
    # 契约：类库（OutputType=Library）+ 产物名 App.dll（AssemblyName=App）。
    grep -q '<OutputType>Library</OutputType>' "$out/Nlz.csproj" || fail "$out/Nlz.csproj 不是 classlib（缺 OutputType=Library）"
    grep -q '<AssemblyName>App</AssemblyName>' "$out/Nlz.csproj" || fail "$out/Nlz.csproj 的 AssemblyName 不是 App"
    # 宿主通过 ProjectReference 引用类库，不引 NuGet 包。
    grep -q 'ProjectReference Include="../Nlz.csproj"' "$out/tests/Host.csproj" || fail "$out/tests/Host.csproj 没有引用类库项目"
    if grep -q '<PackageReference' "$out/Nlz.csproj" "$out/tests/Host.csproj"; then
        fail "$out 里出现了 PackageReference（应零 NuGet）"
    fi
    # 门禁最后一步是 clean：bin/obj 全没了，App.dll 也随 bin 一起消失，只剩源码。
    for dir in bin obj tests/bin tests/obj; do
        [ -e "$out/$dir" ] && fail "$out/$dir 残留（clean 门禁没生效）"
    done
    [ -e "$out/bin/Debug/net8.0/App.dll" ] && fail "$out 里残留 App.dll（clean 门禁没生效）"
done

# 逐行溯源必须 100%
for out in .tmp/dotnetlib-a .tmp/dotnetlib-multi; do
    report=$(nlz audit --out "$out" --sample 8) || fail "audit $out"
    echo "$report" | grep -q "^ok:" || fail "audit $out 不是 ok：$report"
    echo "$report" | grep -q "100.0%" || fail "audit $out 没做到 100% 可追溯：$report"
done

# 多实体：两个资源的路由 / 字段 / 用例都真的进了产物（不是只有第一个实体）
grep -q '"/products"' .tmp/dotnetlib-multi/Models.cs || fail "多实体缺少商品路由"
grep -q '"/orders"' .tmp/dotnetlib-multi/Models.cs || fail "多实体缺少订单路由"
grep -q 'Name = "商品"' .tmp/dotnetlib-multi/Models.cs || fail "多实体缺少商品实体名（中文名应保留为字符串常量）"
grep -q 'Name = "订单"' .tmp/dotnetlib-multi/Models.cs || fail "多实体缺少订单实体名（中文名应保留为字符串常量）"
grep -q 'Status = 422' .tmp/dotnetlib-multi/tests/Program.cs || fail "多实体缺少 422 用例"

# 确定性：两次展开的 sha256 一致（bin/obj 已被 clean 门禁删掉，剩下全是模板展开的文件）
"$PY" - .tmp/dotnetlib-a .tmp/dotnetlib-b <<'PY' || fail "两次 build 产物的 sha256 不一致"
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

# 真跑产物自带测试：重新构建类库 → 确认 App.dll 是 Library 产物 → 构建宿主 → 跑全部 NLZ 用例。
( cd .tmp/dotnetlib-a && dotnet build Nlz.csproj --nologo -v q ) || fail "重新构建类库"
[ -f .tmp/dotnetlib-a/bin/Debug/net8.0/App.dll ] || fail "类库没产出 bin/Debug/net8.0/App.dll"
[ -f .tmp/dotnetlib-a/bin/Debug/net8.0/App.runtimeconfig.json ] && fail "App 是 exe 产物（有 runtimeconfig.json），不是 classlib"
( cd .tmp/dotnetlib-a && dotnet build tests/Host.csproj --nologo -v q ) || fail "重新构建宿主"
[ -f .tmp/dotnetlib-a/tests/bin/Debug/net8.0/Host.dll ] || fail "宿主没产出 tests/bin/Debug/net8.0/Host.dll"
run=$( ( cd .tmp/dotnetlib-a && dotnet exec tests/bin/Debug/net8.0/Host.dll --test ) 2>&1 ) || {
    echo "$run"
    fail "宿主用例没全绿"
}
echo "$run"
echo "$run" | grep -q "lib: App.dll" || fail "宿主没引用到 App.dll：$run"
expected=$(grep -c '^测试' examples/dotnetlib.nlz)
echo "$run" | grep -q "ok: $expected/$expected 条接口用例通过" || fail "宿主用例数不是 $expected：$run"
# 跑完再清一次，产物目录回到「只有模板展开的源文件」。
rm -rf .tmp/dotnetlib-a/bin .tmp/dotnetlib-a/obj .tmp/dotnetlib-a/tests/bin .tmp/dotnetlib-a/tests/obj
[ -e .tmp/dotnetlib-a/bin ] && fail "清理后仍有 bin"

echo "accept dotnet/classlib ok"
