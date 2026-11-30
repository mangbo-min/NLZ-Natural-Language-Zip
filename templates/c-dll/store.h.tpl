/* {{包}}：内存存储声明（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 存储是 DLL 内的进程级单例：宿主 LoadLibrary 之后多次调用 nlz_handle 共享同一份数据，
 * 所以验收用例必须按说明书顺序串行执行（先 POST 建行，再 GET / PATCH / DELETE 它）。
 */
#ifndef NLZ_STORE_H
#define NLZ_STORE_H

#include <stddef.h>

#include "json.h"

/*
 * 进程内存储：按表名分桶，每张表自己的自增 id（和 SQLite 的 AUTOINCREMENT 语义一致）。
 * 行是 Json 对象，插入时把 "id" 写进行里；行归 store 所有，调用方不要 free。
 */
void store_reset(void);

/* 接管 row 的所有权，补上 "id" 后返回同一对象；失败返回 NULL。 */
Json *store_insert(const char *table, Json *row);

/* 取一行（返回的行归 store 所有）；没有返回 NULL。 */
Json *store_get(const char *table, unsigned long long id);

/* 按插入顺序取第 index 行；越界返回 NULL。 */
Json *store_at(const char *table, size_t index);

size_t store_count(const char *table);

/* 删除成功返回 1，不存在返回 0。 */
int store_remove(const char *table, unsigned long long id);

#endif
