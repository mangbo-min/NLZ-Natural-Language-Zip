// {{包}}：动态库入口（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 产物是**动态库**，没有 main、也不监听端口；唯一的对外符号是：
//
//     int nlz_handle(const char *method, const char *path, const char *body,
//                    char *resp, int cap);
//
// 用 extern "C" + __declspec(dllexport) 导出：符号名不被 C++ 修饰，导出表里就是
// nlz_handle（不是 _Z11nlz_handlePKcS0_S0_Pci 之类），宿主用 GetProcAddress("nlz_handle")
// 就能拿到。内部照常用 std::string：跨边界只传 char *，所以宿主哪怕用纯 C 编译
// （本栈的 tests/host.c 就是 gcc 编的）也不会碰到 STL 的 ABI 问题。
//
// 约定：
//   - 返回 HTTP 语义状态码：201 新建 / 200 读取或修改 / 204 删除 / 400 规则命中 /
//     404 不存在 / 422 缺必填 / 405 方法不支持；
//   - resp 写入 JSON 响应体，永远以 '\0' 结尾；cap 是字节容量（含 '\0'），超长按 cap 截断；
//   - resp == NULL 或 cap <= 0 时只返回状态码，不写响应体；
//   - 不返回堆指针：std::string 在函数返回前析构，调用方不需要释放任何东西。
#include <cstddef>
#include <cstring>
#include <string>

#include "routes.hpp"

#if defined(_WIN32)
#define NLZ_EXPORT extern "C" __declspec(dllexport)
#elif defined(__GNUC__)
#define NLZ_EXPORT extern "C" __attribute__((visibility("default")))
#else
#define NLZ_EXPORT extern "C"
#endif

namespace {

/// 响应体 → 调用方的定长缓冲：超长按 cap 截断，永远以 '\0' 收尾。
void copy_response(const std::string& response, char* resp, int cap) {
  const std::size_t limit = static_cast<std::size_t>(cap) - 1u;
  const std::size_t length = response.size() < limit ? response.size() : limit;
  if (length != 0) {
    std::memcpy(resp, response.data(), length);
  }
  resp[length] = '\0';
}

}  // namespace

NLZ_EXPORT int nlz_handle(const char* method, const char* path, const char* body, char* resp,
                          int cap) {
  const std::string verb = method != nullptr ? method : "";
  const std::string target = path != nullptr ? path : "";
  const std::string payload = body != nullptr ? body : "";

  std::string response;
  int status = 0;
  try {
    status = nlz::handle(verb, target, payload, response);
  } catch (...) {
    // 库内部异常不能穿过 C ABI：折成 500（宿主拿到的是干净的状态码，不是崩溃）。
    if (resp != nullptr && cap > 0) {
      resp[0] = '\0';
    }
    return 500;
  }

  if (resp == nullptr || cap <= 0) {
    return status;
  }
  copy_response(response, resp, cap);
  return status;
}
