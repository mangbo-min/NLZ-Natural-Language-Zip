/* {{包}}：HTTP 入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * WinSock2 最小 HTTP/1.1 服务器：解析请求行 / 头 / Content-Length body，
 * 调 routes.h 的 handle()，把状态码和 JSON 写回。用法：app.exe 127.0.0.1:8080
 */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "routes.h"

#define REQUEST_LIMIT (1024 * 1024)
#define RESPONSE_LIMIT (64 * 1024)

static const char *reason_phrase(int status) {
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

static int send_all(SOCKET client, const char *data, size_t length) {
    size_t sent = 0;
    while (sent < length) {
        int chunk = send(client, data + sent, (int)(length - sent), 0);
        if (chunk <= 0) {
            return -1;
        }
        sent += (size_t)chunk;
    }
    return 0;
}

/* 头里找 Content-Length；找不到返回 0。header 到 header_end 为止。 */
static size_t content_length_of(const char *request, size_t header_end) {
    const char *cursor = request;
    while (cursor < request + header_end) {
        const char *line_end = strstr(cursor, "\r\n");
        if (line_end == NULL || line_end > request + header_end) {
            line_end = strchr(cursor, '\n');
        }
        if (line_end == NULL || line_end > request + header_end) {
            break;
        }
        size_t line_length = (size_t)(line_end - cursor);
        const char *colon = memchr(cursor, ':', line_length);
        if (colon != NULL) {
            size_t name_length = (size_t)(colon - cursor);
            const char *name = cursor;
            const char *wanted = "content-length";
            size_t wanted_length = strlen(wanted);
            if (name_length == wanted_length) {
                size_t index = 0;
                while (index < name_length) {
                    char left = name[index];
                    if (left >= 'A' && left <= 'Z') {
                        left = (char)(left - 'A' + 'a');
                    }
                    if (left != wanted[index]) {
                        break;
                    }
                    index++;
                }
                if (index == name_length) {
                    const char *value = colon + 1;
                    while (value < line_end && (*value == ' ' || *value == '\t')) {
                        value++;
                    }
                    size_t length = 0;
                    int seen = 0;
                    while (value < line_end && *value >= '0' && *value <= '9') {
                        length = length * 10 + (size_t)(*value - '0');
                        value++;
                        seen = 1;
                    }
                    if (seen) {
                        return length;
                    }
                }
            }
        }
        cursor = line_end + 1;
        if (cursor < request + header_end && *cursor == '\n') {
            cursor++;
        }
    }
    return 0;
}

static int serve(SOCKET client) {
    char *request = malloc(REQUEST_LIMIT + 1);
    char *response = malloc(RESPONSE_LIMIT + 1024);
    if (request == NULL || response == NULL) {
        free(request);
        free(response);
        return -1;
    }
    size_t used = 0;
    size_t header_end = 0;
    while (header_end == 0) {
        if (used >= REQUEST_LIMIT) {
            free(request);
            free(response);
            return -1;
        }
        int got = recv(client, request + used, (int)(REQUEST_LIMIT - used), 0);
        if (got <= 0) {
            free(request);
            free(response);
            return -1;
        }
        used += (size_t)got;
        request[used] = '\0';
        char *end = strstr(request, "\r\n\r\n");
        if (end != NULL) {
            header_end = (size_t)(end - request) + 4;
        } else {
            end = strstr(request, "\n\n");
            if (end != NULL) {
                header_end = (size_t)(end - request) + 2;
            }
        }
    }

    char method[16];
    char target[1024];
    if (sscanf(request, "%15s %1023s", method, target) != 2) {
        free(request);
        free(response);
        return -1;
    }

    size_t content_length = content_length_of(request, header_end);
    if (content_length > REQUEST_LIMIT - header_end) {
        free(request);
        free(response);
        return -1;
    }
    while (used - header_end < content_length) {
        if (used >= REQUEST_LIMIT) {
            free(request);
            free(response);
            return -1;
        }
        int got = recv(client, request + used, (int)(REQUEST_LIMIT - used), 0);
        if (got <= 0) {
            free(request);
            free(response);
            return -1;
        }
        used += (size_t)got;
    }
    request[header_end + content_length] = '\0';
    const char *body = request + header_end;

    char json[RESPONSE_LIMIT];
    int status = handle(method, target, body, json, sizeof json);
    size_t json_length = status == 204 ? 0 : strlen(json);
    int header = snprintf(response, RESPONSE_LIMIT + 1024,
                          "HTTP/1.1 %d %s\r\n"
                          "Content-Type: application/json; charset=utf-8\r\n"
                          "Content-Length: %lu\r\n"
                          "Connection: close\r\n"
                          "\r\n",
                          status, reason_phrase(status), (unsigned long)json_length);
    if (header < 0) {
        free(request);
        free(response);
        return -1;
    }
    if (send_all(client, response, (size_t)header) != 0) {
        free(request);
        free(response);
        return -1;
    }
    if (json_length > 0 && send_all(client, json, json_length) != 0) {
        free(request);
        free(response);
        return -1;
    }
    free(request);
    free(response);
    return 0;
}

static int parse_address(const char *address, char *host, size_t host_cap, unsigned short *port) {
    const char *colon = strrchr(address, ':');
    const char *port_text = NULL;
    if (colon != NULL) {
        size_t host_length = (size_t)(colon - address);
        if (host_length >= host_cap) {
            return 0;
        }
        memcpy(host, address, host_length);
        host[host_length] = '\0';
        port_text = colon + 1;
    } else {
        if (strlen("127.0.0.1") >= host_cap) {
            return 0;
        }
        strcpy(host, "127.0.0.1");
        port_text = address;
    }
    if (host[0] == '\0') {
        strcpy(host, "0.0.0.0");
    }
    int value = atoi(port_text);
    if (value <= 0 || value > 65535) {
        return 0;
    }
    *port = (unsigned short)value;
    return 1;
}

int main(int argc, char **argv) {
    const char *address = argc > 1 ? argv[1] : "127.0.0.1:8080";
    char host[64];
    unsigned short port = 0;
    if (!parse_address(address, host, sizeof host, &port)) {
        fprintf(stderr, "地址不合法：%s（应写成 127.0.0.1:8080）\n", address);
        return 1;
    }

    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data) != 0) {
        fprintf(stderr, "WSAStartup 失败\n");
        return 1;
    }
    SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (listener == INVALID_SOCKET) {
        fprintf(stderr, "socket 失败：%d\n", WSAGetLastError());
        WSACleanup();
        return 1;
    }
    struct sockaddr_in local;
    memset(&local, 0, sizeof local);
    local.sin_family = AF_INET;
    local.sin_port = htons(port);
    if (inet_pton(AF_INET, host, &local.sin_addr) != 1) {
        fprintf(stderr, "地址不合法：%s\n", host);
        closesocket(listener);
        WSACleanup();
        return 1;
    }
    if (bind(listener, (const struct sockaddr *)&local, (int)sizeof local) == SOCKET_ERROR) {
        fprintf(stderr, "bind 失败：%d\n", WSAGetLastError());
        closesocket(listener);
        WSACleanup();
        return 1;
    }
    if (listen(listener, SOMAXCONN) == SOCKET_ERROR) {
        fprintf(stderr, "listen 失败：%d\n", WSAGetLastError());
        closesocket(listener);
        WSACleanup();
        return 1;
    }
    fprintf(stderr, "listening on http://%s:%u\n", host, (unsigned)port);
    for (;;) {
        SOCKET client = accept(listener, NULL, NULL);
        if (client == INVALID_SOCKET) {
            continue;
        }
        serve(client);
        closesocket(client);
    }
}
