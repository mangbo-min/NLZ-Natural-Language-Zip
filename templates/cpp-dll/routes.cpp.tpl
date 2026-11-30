// {{包}}：路由与校验（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 每个实体一组 CRUD：POST 201 / GET 列表 200 / GET 单项 200|404 /
// PATCH（及 PUT）200|400|422|404 / DELETE 204|404；未匹配路由 404、方法不对 405。
// 实体元数据（路由 / 表名 / 字段 / 默认值 / 规则）在 models.hpp，存储层在 store.hpp。
//
// 本层只认「方法 / 路径 / body」三样东西，不碰 HTTP、不碰 socket：
// DLL 版由 dll.cpp 的 nlz_handle 把宿主的 C 字符串转成 std::string 再进来。
#include "routes.hpp"

#include <cstddef>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include "json.hpp"
#include "models.hpp"
#include "store.hpp"

namespace nlz {
namespace {

std::string trim(const std::string& text) {
  const std::size_t begin = text.find_first_not_of(" \t\r\n");
  if (begin == std::string::npos) {
    return "";
  }
  const std::size_t end = text.find_last_not_of(" \t\r\n");
  return text.substr(begin, end - begin + 1);
}

std::string upper_ascii(std::string text) {
  for (char& symbol : text) {
    if (symbol >= 'a' && symbol <= 'z') {
      symbol = static_cast<char>(symbol - 'a' + 'A');
    }
  }
  return text;
}

std::string error_body(const std::string& message) {
  Json::Object object;
  object["detail"] = Json::string(message);
  return Json::object(std::move(object)).render();
}

Json record_json(const Record& record) {
  Json::Object object;
  object["id"] = Json::integer(record.id);
  for (const auto& entry : record.values) {
    object[entry.first] = entry.second;
  }
  return Json::object(std::move(object));
}

/// 请求体：空 → 空对象；非法 JSON 或不是对象 → false（调用方统一回 400）。
bool parse_payload(const std::string& body, Json& out) {
  const std::string trimmed = trim(body);
  if (trimmed.empty()) {
    out = Json::object(Json::Object());
    return true;
  }
  if (!Json::parse(trimmed, out)) {
    return false;
  }
  return out.is_object();
}

/// 规则里的「空」：null 或去空白后为空的字符串。
bool is_blank(const Json& value) {
  if (value.is_null()) {
    return true;
  }
  const std::string* text = value.as_string();
  return text != nullptr && trim(*text).empty();
}

/// 必填 = 没有默认值的可写字段；缺一个就 422（对应 pydantic 的 422）。
const FieldMeta* missing_required(const EntityMeta& entity, const Json& payload) {
  for (const FieldMeta& field : entity.fields) {
    if (field.has_default) {
      continue;
    }
    if (payload.find(field.name) == nullptr) {
      return &field;
    }
  }
  return nullptr;
}

const RuleMeta* first_violation(const EntityMeta& entity, const Json& payload) {
  for (const RuleMeta& rule : entity.rules) {
    const Json* value = payload.find(rule.field);
    if (value == nullptr) {
      continue;
    }
    if (is_blank(*value)) {
      return &rule;
    }
  }
  return nullptr;
}

/// 必填校验在前、规则校验在后（与 py 栈 pydantic 先于路由校验的顺序一致）。
bool validate(const EntityMeta& entity, const Json& payload, int& status, std::string& message) {
  if (const FieldMeta* missing = missing_required(entity, payload)) {
    status = 422;
    message = "字段 " + std::string(missing->name) + " 为必填";
    return false;
  }
  if (const RuleMeta* rule = first_violation(entity, payload)) {
    status = rule->status;
    message = rule->message;
    return false;
  }
  return true;
}

/// 只保留实体可写字段，未知键直接忽略（pydantic 的默认行为）。
std::map<std::string, Json> writable_fields(const EntityMeta& entity, const Json& payload) {
  std::map<std::string, Json> values;
  for (const FieldMeta& field : entity.fields) {
    const Json* value = payload.find(field.name);
    if (value != nullptr) {
      values[field.name] = *value;
    }
  }
  return values;
}

/// POST 时补默认值：只补请求里没带的可选字段。
void apply_defaults(const EntityMeta& entity, std::map<std::string, Json>& values) {
  for (const FieldMeta& field : entity.fields) {
    if (!field.has_default) {
      continue;
    }
    if (values.find(field.name) == values.end()) {
      values[field.name] = field.default_value;
    }
  }
}

std::string normalize_path(const std::string& path) {
  std::string result = path;
  const std::size_t query = result.find('?');
  if (query != std::string::npos) {
    result.resize(query);
  }
  while (result.size() > 1 && result.back() == '/') {
    result.pop_back();
  }
  return result;
}

bool parse_id(const std::string& text, long long& id) {
  if (text.empty() || text.size() > 18) {
    return false;
  }
  long long value = 0;
  for (const char symbol : text) {
    if (symbol < '0' || symbol > '9') {
      return false;
    }
    value = value * 10 + (symbol - '0');
  }
  if (value <= 0) {
    return false;
  }
  id = value;
  return true;
}

struct Target {
  const EntityMeta* entity = nullptr;
  bool item = false;
  long long id = 0;
};

/// 路径 → 实体（最长路由前缀优先，避免 /a 吃掉 /a/b）；单项多一段数字 id。
Target resolve(const std::string& path) {
  Target target;
  std::size_t best_length = 0;
  for (const EntityMeta& entity : ENTITIES) {
    const std::string route(entity.route);
    if (path == route) {
      if (route.size() >= best_length) {
        best_length = route.size();
        target.entity = &entity;
        target.item = false;
        target.id = 0;
      }
      continue;
    }
    if (path.size() <= route.size() + 1) {
      continue;
    }
    if (path.compare(0, route.size(), route) != 0 || path[route.size()] != '/') {
      continue;
    }
    long long id = 0;
    if (!parse_id(path.substr(route.size() + 1), id)) {
      continue;
    }
    if (route.size() >= best_length) {
      best_length = route.size();
      target.entity = &entity;
      target.item = true;
      target.id = id;
    }
  }
  return target;
}

int create(const EntityMeta& entity, const std::string& body, std::string& response) {
  Json payload;
  if (!parse_payload(body, payload)) {
    response = error_body("请求体不是合法 JSON 对象");
    return 400;
  }
  int status = 0;
  std::string message;
  if (!validate(entity, payload, status, message)) {
    response = error_body(message);
    return status;
  }
  std::map<std::string, Json> values = writable_fields(entity, payload);
  apply_defaults(entity, values);
  Record record;
  record.values = std::move(values);
  const Record stored = store().insert(entity.table, std::move(record));
  response = record_json(stored).render();
  return 201;
}

int update(const EntityMeta& entity, long long id, const std::string& body, std::string& response) {
  Json payload;
  if (!parse_payload(body, payload)) {
    response = error_body("请求体不是合法 JSON 对象");
    return 400;
  }
  int status = 0;
  std::string message;
  if (!validate(entity, payload, status, message)) {
    response = error_body(message);
    return status;
  }
  std::map<std::string, Json> patch = writable_fields(entity, payload);
  Record updated;
  if (!store().update(entity.table, id, patch, updated)) {
    response = error_body(entity.missing_message);
    return 404;
  }
  response = record_json(updated).render();
  return 200;
}

int collection(const EntityMeta& entity, const std::string& method, const std::string& body,
               std::string& response) {
  if (method == "GET") {
    const std::vector<Record> records = store().list(entity.table);
    Json::Array items;
    items.reserve(records.size());
    for (const Record& record : records) {
      items.push_back(record_json(record));
    }
    response = Json::array(std::move(items)).render();
    return 200;
  }
  if (method == "POST") {
    return create(entity, body, response);
  }
  response = error_body("method not allowed");
  return 405;
}

int item_route(const EntityMeta& entity, const std::string& method, long long id,
               const std::string& body, std::string& response) {
  if (method == "GET") {
    Record record;
    if (!store().get(entity.table, id, record)) {
      response = error_body(entity.missing_message);
      return 404;
    }
    response = record_json(record).render();
    return 200;
  }
  if (method == "PATCH" || method == "PUT") {
    return update(entity, id, body, response);
  }
  if (method == "DELETE") {
    if (!store().remove(entity.table, id)) {
      response = error_body(entity.missing_message);
      return 404;
    }
    response.clear();
    return 204;
  }
  response = error_body("method not allowed");
  return 405;
}

}  // namespace

int handle(const std::string& method, const std::string& path, const std::string& body,
           std::string& response) {
  const Target target = resolve(normalize_path(path));
  if (target.entity == nullptr) {
    response = error_body("not found");
    return 404;
  }
  const std::string verb = upper_ascii(method);
  if (target.item) {
    return item_route(*target.entity, verb, target.id, body, response);
  }
  return collection(*target.entity, verb, body, response);
}

}  // namespace nlz
