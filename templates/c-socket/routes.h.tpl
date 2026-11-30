/* {{包}}：路由入口声明（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。 */
#ifndef NLZ_ROUTES_H
#define NLZ_ROUTES_H

#include <stddef.h>

/*
 * 唯一入口：method 是 HTTP 方法，path 是请求目标（可带查询串），body 是请求体。
 * 返回 HTTP 状态码，并把 JSON 响应体写进 resp（cap 是容量，保证以 '\0' 结尾）。
 */
int handle(const char *method, const char *path, const char *body, char *resp, size_t cap);

#endif
