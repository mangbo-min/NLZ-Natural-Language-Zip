// {{包}}：路由层接口（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 内部入口：nlz::handle(方法, 路径, 请求体, 响应体) -> 状态码。
// 对外的 C ABI 入口是 dll.cpp 里的 nlz_handle（extern "C" __declspec(dllexport)），
// 它只做两件事：C 字符串 ↔ std::string 转换、把响应体截断进调用方的定长缓冲。
#pragma once

#include <string>

namespace nlz {

/// 处理一次请求：返回 HTTP 语义状态码，响应体写进 response（204 时为空串）。
/// 状态码：POST 201 / GET 列表 200 / GET 单项 200|404 /
/// PATCH（及 PUT）200|400|422|404 / DELETE 204|404。
int handle(const std::string& method, const std::string& path, const std::string& body,
           std::string& response);

}  // namespace nlz
