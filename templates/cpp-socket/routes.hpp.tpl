// {{包}}：路由层接口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 唯一入口：handle(方法, 路径, 请求体, 响应体) -> 状态码。
// 服务入口（main.cpp）与验收用例（tests.cpp）都只依赖这个函数。
#pragma once

#include <string>

namespace nlz {

/// 处理一次请求：返回 HTTP 状态码，响应体写进 response。
/// 状态码：POST 201 / GET 列表 200 / GET 单项 200|404 /
/// PATCH（及 PUT）200|400|422|404 / DELETE 204|404。
int handle(const std::string& method, const std::string& path, const std::string& body,
           std::string& response);

}  // namespace nlz
