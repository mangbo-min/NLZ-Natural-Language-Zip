/* {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成。
 *
 * 一条 NLZ 测试 = 一条断言：handle(方法, 路径, body, resp, cap) 的返回值与期望状态码比较。
 * 用例按说明书顺序在同一个进程里跑、共享内存存储（DELETE 204 需要前面 POST 建出来的行），
 * 因此说明书里的顺序就是执行顺序；任一用例不符就打印详情并 exit 1。
 */
#include <stdio.h>
#include <stddef.h>

#include "routes.h"
#include "store.h"

/*
 * C 没有 raw string：用 `#__VA_ARGS__` 把 JSON 原文原样字符串化。
 * `NLZ_TEXT({"title": ""})` 会在编译期变成 C 字符串 `{"title": ""}`（JSON 转义与 C
 * 转义在这里一致），所以模板不用手工为请求体加反斜杠。
 */
#define NLZ_TEXT(...) #__VA_ARGS__

typedef struct Case {
    const char *method;
    const char *path;
    int expected;
    const char *body;
} Case;

static const Case CASES[] = {
{{#entities}}
{{#tests}}
    { "{{method}}", "{{path}}", {{status}}, NLZ_TEXT({{body_json}}) },
{{/tests}}
{{/entities}}
};

int main(void) {
    store_reset();
    size_t total = sizeof(CASES) / sizeof(CASES[0]);
    size_t failures = 0;
    for (size_t index = 0; index < total; index++) {
        char response[4096];
        int status = handle(CASES[index].method, CASES[index].path, CASES[index].body,
                            response, sizeof response);
        if (status != CASES[index].expected) {
            fprintf(stderr, "用例 %lu 失败：%s %s 期望 %d，实际 %d，响应 %s\n",
                    (unsigned long)(index + 1), CASES[index].method, CASES[index].path,
                    CASES[index].expected, status, response);
            failures++;
        }
    }
    if (failures != 0) {
        fprintf(stderr, "%lu/%lu 条用例失败\n",
                (unsigned long)failures, (unsigned long)total);
        return 1;
    }
    printf("%lu 条用例全部通过\n", (unsigned long)total);
    return 0;
}
