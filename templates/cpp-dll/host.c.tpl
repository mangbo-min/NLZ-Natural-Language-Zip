/* {{包}}：动态库验收宿主（动态库版，模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成。
 *
 * 注意：这是 **C** 源文件，用 gcc 编译，不是 g++。它能加载并调用 C++ 写的 DLL，
 * 正说明导出的 nlz_handle 是真的 C ABI —— 没有 name mangling、没有 std::string 布局、
 * 也没有链接 libstdc++ 的导入库。host.exe 里没有任何路由 / 存储代码，也没有导入库：
 *
 *   1) LoadLibraryA 打开 nlz_cppcrud.dll（默认在 host.exe 同目录，argv[1] 可覆盖）；
 *   2) GetProcAddress 取 "nlz_handle"，取不到就 exit 1（不静默跳过）；
 *   3) 按说明书顺序用 CASES[] 逐条调用，比较返回的状态码。
 *
 * 用例共享 DLL 内的进程级存储，所以顺序就是说明书的顺序（先 POST 建行，再读改删）。
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <stdio.h>
#include <string.h>

#define NLZ_DLL_NAME "nlz_cppcrud.dll"
#define NLZ_SYMBOL "nlz_handle"
#define NLZ_RESPONSE_CAP 4096

/* C ABI：与 dll.cpp 里 extern "C" __declspec(dllexport) 的那条声明逐字对应。 */
typedef int (*nlz_handle_fn)(const char *method, const char *path, const char *body, char *resp, int cap);

/* C 没有 raw string：`NLZ_TEXT({"title": ""})` 在编译期变成 C 字符串 `{"title": ""}`。 */
#define NLZ_TEXT(...) #__VA_ARGS__

typedef struct Case {
    const char *label;
    const char *method;
    const char *path;
    int expected;
    const char *body;
} Case;

static const Case CASES[] = {
{{#entities}}
{{#tests}}
    { "{{func}}", "{{method}}", "{{path}}", {{status}}, NLZ_TEXT({{body_json}}) },
{{/tests}}
{{/entities}}
};

/* 解析 DLL 路径：显式参数优先，否则取 host.exe 自己所在目录 + 固定文件名。 */
static int resolve_dll_path(char *out, size_t cap, const char *override_path) {
    if (cap == 0) {
        return 0;
    }
    if (override_path != NULL && override_path[0] != '\0') {
        size_t length = strlen(override_path);
        if (length >= cap) {
            return 0;
        }
        memcpy(out, override_path, length + 1);
        return 1;
    }
    char module[MAX_PATH];
    DWORD length = GetModuleFileNameA(NULL, module, (DWORD)sizeof module);
    if (length == 0 || length >= (DWORD)sizeof module) {
        return 0;
    }
    char *slash = strrchr(module, '\\');
    if (slash == NULL) {
        module[0] = '\0';
    } else {
        slash[1] = '\0';
    }
    /* 用相对路径（.\host.exe）启动时 GetModuleFileNameA 会带 ".\"：去掉它，日志更干净。 */
    size_t dir_length = strlen(module);
    if (dir_length >= 2 && module[dir_length - 1] == '\\' && module[dir_length - 2] == '.') {
        module[dir_length - 2] = '\0';
    }
    int written = snprintf(out, cap, "%s%s", module, NLZ_DLL_NAME);
    return written > 0 && (size_t)written < cap;
}

int main(int argc, char **argv) {
    char path[MAX_PATH * 2];
    if (!resolve_dll_path(path, sizeof path, argc > 1 ? argv[1] : NULL)) {
        fprintf(stderr, "宿主：解析 DLL 路径失败\n");
        return 1;
    }

    HMODULE module = LoadLibraryA(path);
    if (module == NULL) {
        fprintf(stderr, "宿主：LoadLibraryA 失败（错误码 %lu）：%s\n",
                (unsigned long)GetLastError(), path);
        return 1;
    }
    printf("宿主（C 编译）：已加载 %s\n", path);

    FARPROC symbol = GetProcAddress(module, NLZ_SYMBOL);
    if (symbol == NULL) {
        fprintf(stderr, "宿主：导出表里没有 %s（错误码 %lu）\n",
                NLZ_SYMBOL, (unsigned long)GetLastError());
        FreeLibrary(module);
        return 1;
    }
    /* 函数指针转类型：走 memcpy 而不是强制转换，MSVC/GCC 都不会报 cast-function-type。 */
    _Static_assert(sizeof(nlz_handle_fn) == sizeof(FARPROC), "函数指针与 FARPROC 尺寸不一致");
    nlz_handle_fn nlz_handle = NULL;
    memcpy(&nlz_handle, &symbol, sizeof nlz_handle);
    printf("宿主（C 编译）：已取得 C ABI 符号 %s\n", NLZ_SYMBOL);

    size_t total = sizeof(CASES) / sizeof(CASES[0]);
    size_t failures = 0;
    for (size_t index = 0; index < total; index++) {
        char response[NLZ_RESPONSE_CAP];
        int status = nlz_handle(CASES[index].method, CASES[index].path, CASES[index].body,
                                response, (int)sizeof response);
        if (status == CASES[index].expected) {
            printf("  [ok] %s -> %d\n", CASES[index].label, status);
            continue;
        }
        failures++;
        fprintf(stderr, "  [FAIL] %s：%s %s 期望 %d，实际 %d，响应 %s\n",
                CASES[index].label, CASES[index].method, CASES[index].path,
                CASES[index].expected, status, response);
    }

    FreeLibrary(module);
    if (failures != 0) {
        fprintf(stderr, "%lu/%lu 条用例失败\n",
                (unsigned long)failures, (unsigned long)total);
        return 1;
    }
    printf("%lu 条用例通过（C 宿主动态加载 C++ DLL）\n", (unsigned long)total);
    return 0;
}
