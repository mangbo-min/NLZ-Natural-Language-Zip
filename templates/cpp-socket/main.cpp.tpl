// {{包}}：HTTP 入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 用 WinSock2 起真实 HTTP 服务：解析最小请求行 / 头 / body，交给 routes::handle，
// 再把 (状态码, JSON) 写回。用法：app.exe 127.0.0.1:8080
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>

#include <cstddef>
#include <cstdlib>
#include <iostream>
#include <string>

#include "routes.hpp"

namespace {

constexpr std::size_t kMaxRequestBytes = 1u << 20;

const char* reason_phrase(int status) {
  switch (status) {
    case 200:
      return "OK";
    case 201:
      return "Created";
    case 204:
      return "No Content";
    case 400:
      return "Bad Request";
    case 404:
      return "Not Found";
    case 405:
      return "Method Not Allowed";
    case 422:
      return "Unprocessable Entity";
    default:
      return "Internal Server Error";
  }
}

bool send_all(SOCKET socket, const std::string& data) {
  std::size_t sent = 0;
  while (sent < data.size()) {
    const int chunk =
        send(socket, data.data() + sent, static_cast<int>(data.size() - sent), 0);
    if (chunk <= 0) {
      return false;
    }
    sent += static_cast<std::size_t>(chunk);
  }
  return true;
}

std::string trim(const std::string& text) {
  const std::size_t begin = text.find_first_not_of(" \t\r\n");
  if (begin == std::string::npos) {
    return "";
  }
  const std::size_t end = text.find_last_not_of(" \t\r\n");
  return text.substr(begin, end - begin + 1);
}

std::string lower_ascii(std::string text) {
  for (char& symbol : text) {
    if (symbol >= 'A' && symbol <= 'Z') {
      symbol = static_cast<char>(symbol - 'A' + 'a');
    }
  }
  return text;
}

/// 读一次请求：请求行 / 头 / body（按 Content-Length）。只支持一个请求一条连接。
bool read_request(SOCKET client, std::string& method, std::string& target, std::string& body) {
  std::string raw;
  char buffer[4096];
  std::size_t header_end = std::string::npos;
  while (true) {
    const int received = recv(client, buffer, static_cast<int>(sizeof(buffer)), 0);
    if (received <= 0) {
      return false;
    }
    raw.append(buffer, static_cast<std::size_t>(received));
    header_end = raw.find("\r\n\r\n");
    if (header_end != std::string::npos) {
      break;
    }
    if (raw.size() > kMaxRequestBytes) {
      return false;
    }
  }

  const std::string head = raw.substr(0, header_end);
  std::string rest = raw.substr(header_end + 4);
  const std::size_t line_end = head.find("\r\n");
  const std::string request_line =
      head.substr(0, line_end == std::string::npos ? head.size() : line_end);
  const std::size_t first_space = request_line.find(' ');
  if (first_space == std::string::npos) {
    return false;
  }
  const std::size_t second_space = request_line.find(' ', first_space + 1);
  method = request_line.substr(0, first_space);
  if (second_space == std::string::npos) {
    target = request_line.substr(first_space + 1);
  } else {
    target = request_line.substr(first_space + 1, second_space - first_space - 1);
  }

  std::size_t content_length = 0;
  std::size_t position = line_end == std::string::npos ? head.size() : line_end + 2;
  while (position < head.size()) {
    const std::size_t end = head.find("\r\n", position);
    const std::string line = head.substr(
        position, end == std::string::npos ? std::string::npos : end - position);
    if (end == std::string::npos) {
      position = head.size();
    } else {
      position = end + 2;
    }
    const std::size_t colon = line.find(':');
    if (colon == std::string::npos) {
      continue;
    }
    if (lower_ascii(trim(line.substr(0, colon))) == "content-length") {
      const std::string value = trim(line.substr(colon + 1));
      char* parsed_end = nullptr;
      const unsigned long long parsed = std::strtoull(value.c_str(), &parsed_end, 10);
      if (parsed_end != value.c_str() && *parsed_end == '\0') {
        content_length = static_cast<std::size_t>(parsed);
      }
    }
  }
  if (content_length > kMaxRequestBytes) {
    return false;
  }

  while (rest.size() < content_length) {
    const int received = recv(client, buffer, static_cast<int>(sizeof(buffer)), 0);
    if (received <= 0) {
      return false;
    }
    rest.append(buffer, static_cast<std::size_t>(received));
  }
  body = rest.substr(0, content_length);
  return true;
}

void serve(SOCKET client) {
  std::string method;
  std::string target;
  std::string body;
  if (read_request(client, method, target, body)) {
    std::string response_body;
    const int status = nlz::handle(method, target, body, response_body);
    std::string output = "HTTP/1.1 " + std::to_string(status) + " " + reason_phrase(status) + "\r\n";
    output += "Content-Type: application/json; charset=utf-8\r\n";
    output += "Content-Length: " + std::to_string(response_body.size()) + "\r\n";
    output += "Connection: close\r\n\r\n";
    if (status != 204) {
      output += response_body;
    }
    send_all(client, output);
  }
  closesocket(client);
}

}  // namespace

int main(int argc, char** argv) {
  const std::string address = argc > 1 ? argv[1] : "127.0.0.1:8080";
  const std::size_t colon = address.rfind(':');
  if (colon == std::string::npos) {
    std::cerr << "地址必须写成 host:port，例如 127.0.0.1:8080\n";
    return 1;
  }
  const std::string host = address.substr(0, colon);
  const std::string port_text = address.substr(colon + 1);
  char* port_end = nullptr;
  const long port = std::strtol(port_text.c_str(), &port_end, 10);
  if (port_end == port_text.c_str() || *port_end != '\0' || port < 1 || port > 65535) {
    std::cerr << "端口不合法：" << port_text << "\n";
    return 1;
  }

  WSADATA wsa_data;
  if (WSAStartup(MAKEWORD(2, 2), &wsa_data) != 0) {
    std::cerr << "WSAStartup 失败\n";
    return 1;
  }

  SOCKET server = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
  if (server == INVALID_SOCKET) {
    std::cerr << "socket 失败：" << WSAGetLastError() << "\n";
    WSACleanup();
    return 1;
  }

  sockaddr_in address_info{};
  address_info.sin_family = AF_INET;
  address_info.sin_port = htons(static_cast<unsigned short>(port));
  if (inet_pton(AF_INET, host.c_str(), &address_info.sin_addr) != 1) {
    std::cerr << "IPv4 地址不合法：" << host << "\n";
    closesocket(server);
    WSACleanup();
    return 1;
  }

  if (bind(server, reinterpret_cast<sockaddr*>(&address_info), sizeof(address_info)) ==
      SOCKET_ERROR) {
    std::cerr << "bind 失败：" << WSAGetLastError() << "\n";
    closesocket(server);
    WSACleanup();
    return 1;
  }
  if (listen(server, SOMAXCONN) == SOCKET_ERROR) {
    std::cerr << "listen 失败：" << WSAGetLastError() << "\n";
    closesocket(server);
    WSACleanup();
    return 1;
  }

  std::cout << "listening on http://" << host << ":" << port << std::endl;
  for (;;) {
    SOCKET client = accept(server, nullptr, nullptr);
    if (client == INVALID_SOCKET) {
      std::cerr << "accept 失败：" << WSAGetLastError() << "\n";
      continue;
    }
    serve(client);
  }
}
