/* {{包}}：路由层接口（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 对外只导出一个 C ABI 函数 nlz_handle（见 dll.c）；本头里声明的是它调用的内部路由函数，
 * 只在 DLL 内部可见，不跨模块。响应缓冲由调用方提供，本层不返回堆指针。
 */
#ifndef NLZ_ROUTES_H
#define NLZ_ROUTES_H

#include <stddef.h>

/*
 * 处理一次请求：method 是 HTTP 方法，path 是请求目标（可带查询串），body 是请求体。
 * 返回 HTTP 语义状态码，并把 JSON 响应体写进 resp（保证以 '\0' 结尾；204 写空串）。
 * resp 为 NULL 或 cap 为 0 时只算状态码、不写响应体。
 */
int nlz_route(const char *method, const char *path, const char *body, char *resp, size_t cap);

#endif
