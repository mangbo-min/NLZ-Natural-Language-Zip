/* {{包}}：动态库入口（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 产物是**动态库**，没有 main、也不监听端口；唯一的对外符号是：
 *
 *     int nlz_handle(const char *method, const char *path, const char *body,
 *                    char *resp, int cap);
 *
 * 宿主（C / C++ / C# / Python ctypes 都行）LoadLibrary + GetProcAddress("nlz_handle")
 * 取得函数指针后逐次调用。约定：
 *
 *   - 返回 HTTP 语义状态码：201 新建 / 200 读取或修改 / 204 删除 / 400 规则命中 /
 *     404 不存在 / 422 缺必填 / 405 方法不支持；
 *   - resp 写入 JSON 响应体，永远以 '\0' 结尾；cap 是字节容量（含 '\0'），超长按 cap 截断；
 *   - resp == NULL 或 cap <= 0 时只返回状态码，不写响应体（调用方只要成功/失败时用）；
 *   - 不返回堆指针、不要求调用方释放任何东西：本次调用内分配的内存都在返回前释放。
 *
 * 为什么必须是 C ABI：C++ 的名字修饰（name mangling）和 std::string 的内存布局都不是
 * 跨编译器的契约。只传 const char * / char * / int，宿主编译器是什么都不影响。
 */
#include "routes.h"

#if defined(_WIN32)
#define NLZ_EXPORT __declspec(dllexport)
#elif defined(__GNUC__)
#define NLZ_EXPORT __attribute__((visibility("default")))
#else
#define NLZ_EXPORT
#endif

NLZ_EXPORT int nlz_handle(const char *method, const char *path, const char *body, char *resp, int cap) {
    if (resp == NULL || cap <= 0) {
        return nlz_route(method, path, body, NULL, 0);
    }
    resp[0] = '\0';
    return nlz_route(method, path, body, resp, (size_t)cap);
}
