// {{包}}：最小 JSON 编解码（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 零第三方依赖：只实现 CRUD 需要的子集 —— 对象 / 数组 / 字符串 / 数字 /
// 布尔 / null。对象键按字典序输出（std::map），同一输入逐字节同输出。
//
// 与 cpp/socket 栈同源：库内部可以放心用 std::string / std::map，
// 但**跨 DLL 边界只走 C ABI**（const char * 进、char * 出），
// 所以宿主哪怕用 C 编译（tests/host.c 就是），也不会碰 STL 的 ABI 问题。
#pragma once

#include <cerrno>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace nlz {

class Json {
 public:
  using Array = std::vector<Json>;
  using Object = std::map<std::string, Json>;

  Json() : value_(std::monostate{}) {}

  static Json null() { return Json(); }

  static Json boolean(bool value) {
    Json json;
    json.value_ = value;
    return json;
  }

  static Json integer(long long value) {
    Json json;
    json.value_ = value;
    return json;
  }

  static Json number(double value) {
    Json json;
    json.value_ = value;
    return json;
  }

  static Json string(std::string value) {
    Json json;
    json.value_ = std::move(value);
    return json;
  }

  static Json array(Array value) {
    Json json;
    json.value_ = std::move(value);
    return json;
  }

  static Json object(Object value) {
    Json json;
    json.value_ = std::move(value);
    return json;
  }

  bool is_null() const { return std::holds_alternative<std::monostate>(value_); }
  bool is_bool() const { return std::holds_alternative<bool>(value_); }
  bool is_int() const { return std::holds_alternative<long long>(value_); }
  bool is_number() const { return std::holds_alternative<double>(value_); }
  bool is_string() const { return std::holds_alternative<std::string>(value_); }
  bool is_array() const { return std::holds_alternative<Array>(value_); }
  bool is_object() const { return std::holds_alternative<Object>(value_); }

  const bool* as_bool() const { return std::get_if<bool>(&value_); }
  const long long* as_int() const { return std::get_if<long long>(&value_); }
  const double* as_number() const { return std::get_if<double>(&value_); }
  const std::string* as_string() const { return std::get_if<std::string>(&value_); }
  const Array* as_array() const { return std::get_if<Array>(&value_); }
  const Object* as_object() const { return std::get_if<Object>(&value_); }

  /// 取对象字段；不是对象或没有这个键时返回 nullptr。
  const Json* find(const std::string& key) const {
    const Object* object = as_object();
    if (object == nullptr) {
      return nullptr;
    }
    const auto found = object->find(key);
    return found == object->end() ? nullptr : &found->second;
  }

  /// 序列化成一行 JSON 文本。
  std::string render() const {
    std::string out;
    write(out);
    return out;
  }

  /// 解析一段 JSON 文本；失败返回 false（错误细节不区分，路由层统一报 400）。
  static bool parse(const std::string& text, Json& out) {
    Parser parser{text, 0};
    if (!parser.parse_value(out, 0)) {
      return false;
    }
    parser.skip_whitespace();
    return parser.pos == text.size();
  }

 private:
  /// 嵌套深度上限：防恶意请求把递归解析打爆栈。
  static constexpr int kMaxDepth = 64;

  std::variant<std::monostate, bool, long long, double, std::string, Array, Object> value_;

  void write(std::string& out) const {
    if (is_null()) {
      out += "null";
      return;
    }
    if (const bool* flag = as_bool()) {
      out += *flag ? "true" : "false";
      return;
    }
    if (const long long* integer = as_int()) {
      out += std::to_string(*integer);
      return;
    }
    if (const double* number = as_number()) {
      write_number(out, *number);
      return;
    }
    if (const std::string* text = as_string()) {
      write_string(out, *text);
      return;
    }
    if (const Array* array = as_array()) {
      out.push_back('[');
      for (std::size_t index = 0; index < array->size(); ++index) {
        if (index > 0) {
          out.push_back(',');
        }
        (*array)[index].write(out);
      }
      out.push_back(']');
      return;
    }
    const Object* object = as_object();
    out.push_back('{');
    bool first = true;
    for (const auto& entry : *object) {
      if (!first) {
        out.push_back(',');
      }
      first = false;
      write_string(out, entry.first);
      out.push_back(':');
      entry.second.write(out);
    }
    out.push_back('}');
  }

  static void write_number(std::string& out, double value) {
    if (!std::isfinite(value)) {
      out += "null";
      return;
    }
    char buffer[40];
    std::snprintf(buffer, sizeof(buffer), "%.17g", value);
    out += buffer;
  }

  static void write_string(std::string& out, const std::string& text) {
    out.push_back('"');
    for (const char raw : text) {
      const unsigned char ch = static_cast<unsigned char>(raw);
      switch (ch) {
        case '"':
          out += "\\\"";
          break;
        case '\\':
          out += "\\\\";
          break;
        case '\b':
          out += "\\b";
          break;
        case '\f':
          out += "\\f";
          break;
        case '\n':
          out += "\\n";
          break;
        case '\r':
          out += "\\r";
          break;
        case '\t':
          out += "\\t";
          break;
        default:
          if (ch < 0x20) {
            char escape[8];
            std::snprintf(escape, sizeof(escape), "\\u%04x", static_cast<unsigned int>(ch));
            out += escape;
          } else {
            out.push_back(raw);
          }
          break;
      }
    }
    out.push_back('"');
  }

  struct Parser {
    const std::string& text;
    std::size_t pos;

    bool at_end() const { return pos >= text.size(); }

    char peek() const { return at_end() ? '\0' : text[pos]; }

    void skip_whitespace() {
      while (!at_end()) {
        const char ch = text[pos];
        if (ch != ' ' && ch != '\t' && ch != '\n' && ch != '\r') {
          break;
        }
        ++pos;
      }
    }

    bool parse_value(Json& out, int depth) {
      if (depth > kMaxDepth) {
        return false;
      }
      skip_whitespace();
      if (at_end()) {
        return false;
      }
      switch (text[pos]) {
        case '{':
          return parse_object(out, depth);
        case '[':
          return parse_array(out, depth);
        case '"': {
          std::string value;
          if (!parse_string(value)) {
            return false;
          }
          out = Json::string(std::move(value));
          return true;
        }
        case 't':
          if (!parse_literal("true")) {
            return false;
          }
          out = Json::boolean(true);
          return true;
        case 'f':
          if (!parse_literal("false")) {
            return false;
          }
          out = Json::boolean(false);
          return true;
        case 'n':
          if (!parse_literal("null")) {
            return false;
          }
          out = Json::null();
          return true;
        default:
          return parse_number(out);
      }
    }

    bool parse_literal(const char* word) {
      const std::size_t length = std::char_traits<char>::length(word);
      if (text.compare(pos, length, word) != 0) {
        return false;
      }
      pos += length;
      return true;
    }

    bool parse_object(Json& out, int depth) {
      ++pos;  // '{'
      Object object;
      skip_whitespace();
      if (peek() == '}') {
        ++pos;
        out = Json::object(std::move(object));
        return true;
      }
      while (true) {
        skip_whitespace();
        std::string key;
        if (!parse_string(key)) {
          return false;
        }
        skip_whitespace();
        if (peek() != ':') {
          return false;
        }
        ++pos;
        Json value;
        if (!parse_value(value, depth + 1)) {
          return false;
        }
        object[std::move(key)] = std::move(value);
        skip_whitespace();
        if (peek() == ',') {
          ++pos;
          continue;
        }
        if (peek() == '}') {
          ++pos;
          out = Json::object(std::move(object));
          return true;
        }
        return false;
      }
    }

    bool parse_array(Json& out, int depth) {
      ++pos;  // '['
      Array array;
      skip_whitespace();
      if (peek() == ']') {
        ++pos;
        out = Json::array(std::move(array));
        return true;
      }
      while (true) {
        Json value;
        if (!parse_value(value, depth + 1)) {
          return false;
        }
        array.push_back(std::move(value));
        skip_whitespace();
        if (peek() == ',') {
          ++pos;
          continue;
        }
        if (peek() == ']') {
          ++pos;
          out = Json::array(std::move(array));
          return true;
        }
        return false;
      }
    }

    bool parse_number(Json& out) {
      const std::size_t start = pos;
      if (peek() == '-') {
        ++pos;
      }
      const std::size_t integer_start = pos;
      while (!at_end() && text[pos] >= '0' && text[pos] <= '9') {
        ++pos;
      }
      if (pos == integer_start) {
        return false;
      }
      bool is_float = false;
      if (peek() == '.') {
        is_float = true;
        ++pos;
        const std::size_t fraction_start = pos;
        while (!at_end() && text[pos] >= '0' && text[pos] <= '9') {
          ++pos;
        }
        if (pos == fraction_start) {
          return false;
        }
      }
      if (peek() == 'e' || peek() == 'E') {
        is_float = true;
        ++pos;
        if (peek() == '+' || peek() == '-') {
          ++pos;
        }
        const std::size_t exponent_start = pos;
        while (!at_end() && text[pos] >= '0' && text[pos] <= '9') {
          ++pos;
        }
        if (pos == exponent_start) {
          return false;
        }
      }
      const std::string raw = text.substr(start, pos - start);
      if (!is_float) {
        errno = 0;
        char* end = nullptr;
        const long long value = std::strtoll(raw.c_str(), &end, 10);
        if (errno != ERANGE && end == raw.c_str() + raw.size()) {
          out = Json::integer(value);
          return true;
        }
      }
      errno = 0;
      char* end = nullptr;
      const double value = std::strtod(raw.c_str(), &end);
      if (errno == ERANGE || end != raw.c_str() + raw.size() || !std::isfinite(value)) {
        return false;
      }
      out = Json::number(value);
      return true;
    }

    bool parse_string(std::string& out) {
      if (peek() != '"') {
        return false;
      }
      ++pos;
      out.clear();
      while (!at_end()) {
        const unsigned char ch = static_cast<unsigned char>(text[pos]);
        if (ch == '"') {
          ++pos;
          return true;
        }
        if (ch == '\\') {
          ++pos;
          if (!parse_escape(out)) {
            return false;
          }
          continue;
        }
        if (ch < 0x20) {
          return false;
        }
        out.push_back(static_cast<char>(ch));
        ++pos;
      }
      return false;
    }

    bool parse_escape(std::string& out) {
      if (at_end()) {
        return false;
      }
      switch (text[pos]) {
        case '"':
          out.push_back('"');
          break;
        case '\\':
          out.push_back('\\');
          break;
        case '/':
          out.push_back('/');
          break;
        case 'b':
          out.push_back('\b');
          break;
        case 'f':
          out.push_back('\f');
          break;
        case 'n':
          out.push_back('\n');
          break;
        case 'r':
          out.push_back('\r');
          break;
        case 't':
          out.push_back('\t');
          break;
        case 'u': {
          ++pos;
          unsigned int code = 0;
          if (!parse_hex4(code)) {
            return false;
          }
          if (code >= 0xD800 && code <= 0xDBFF) {
            if (pos + 2 > text.size() || text[pos] != '\\' || text[pos + 1] != 'u') {
              return false;
            }
            pos += 2;
            unsigned int low = 0;
            if (!parse_hex4(low) || low < 0xDC00 || low > 0xDFFF) {
              return false;
            }
            code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
          } else if (code >= 0xDC00 && code <= 0xDFFF) {
            return false;
          }
          append_utf8(out, code);
          return true;
        }
        default:
          return false;
      }
      ++pos;
      return true;
    }

    bool parse_hex4(unsigned int& code) {
      if (pos + 4 > text.size()) {
        return false;
      }
      unsigned int value = 0;
      for (std::size_t index = 0; index < 4; ++index) {
        const char ch = text[pos + index];
        value <<= 4;
        if (ch >= '0' && ch <= '9') {
          value |= static_cast<unsigned int>(ch - '0');
        } else if (ch >= 'a' && ch <= 'f') {
          value |= static_cast<unsigned int>(ch - 'a' + 10);
        } else if (ch >= 'A' && ch <= 'F') {
          value |= static_cast<unsigned int>(ch - 'A' + 10);
        } else {
          return false;
        }
      }
      pos += 4;
      code = value;
      return true;
    }

    static void append_utf8(std::string& out, unsigned int code) {
      if (code <= 0x7F) {
        out.push_back(static_cast<char>(code));
      } else if (code <= 0x7FF) {
        out.push_back(static_cast<char>(0xC0 | (code >> 6)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
      } else if (code <= 0xFFFF) {
        out.push_back(static_cast<char>(0xE0 | (code >> 12)));
        out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
      } else {
        out.push_back(static_cast<char>(0xF0 | (code >> 18)));
        out.push_back(static_cast<char>(0x80 | ((code >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
      }
    }
  };
};

}  // namespace nlz
