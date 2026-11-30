// {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个用例。
//
// 只断言状态码：handle(方法, 路径, body, response) -> 状态码。
// 用例按说明书顺序串行执行、共享同一个内存存储（等同真实服务的一次会话）；
// 任何一条不符就打印期望值与实际值，进程最终 return 1。
#include <iostream>
#include <string>

#include "routes.hpp"
#include "store.hpp"

namespace {

int failures = 0;

void check(const std::string& name, const std::string& method, const std::string& path,
           const std::string& body, int expected) {
  std::string response;
  const int status = nlz::handle(method, path, body, response);
  if (status == expected) {
    std::cout << "[ok] " << name << " -> " << status << "\n";
    return;
  }
  ++failures;
  std::cout << "[FAIL] " << name << " 期望 " << expected << "，实际 " << status
            << "，响应体 " << response << "\n";
}

}  // namespace

int main() {
  nlz::reset_store();
{{#entities}}
{{#tests}}  check("{{func}}", "{{method}}", "{{path}}", R"nlzjson({{body_json}})nlzjson", {{status}});
{{/tests}}
{{/entities}}
  if (failures != 0) {
    std::cout << failures << " 条用例失败\n";
    return 1;
  }
  std::cout << "全部用例通过\n";
  return 0;
}
