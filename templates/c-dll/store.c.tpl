/* {{包}}：内存存储层（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
 *
 * 零依赖、不落盘：DLL 卸载或宿主进程退出即清空。每张表有独立的 next_id，
 * 所以两个实体各自从 1 开始，和 SQLite 每表 AUTOINCREMENT 的行为一致。
 * 行是 Json 对象（含 "id" 键）；表在第一次写入时按需创建，说明书里不用声明。
 */
#include "store.h"

#include <stdlib.h>
#include <string.h>

typedef struct Table {
    char *name;
    Json **rows;
    size_t count;
    size_t capacity;
    unsigned long long next_id;
} Table;

static Table *tables = NULL;
static size_t table_count = 0;
static size_t table_capacity = 0;

static void table_clear(Table *table) {
    for (size_t index = 0; index < table->count; index++) {
        json_free(table->rows[index]);
    }
    free(table->rows);
    free(table->name);
    table->name = NULL;
    table->rows = NULL;
    table->count = 0;
    table->capacity = 0;
}

void store_reset(void) {
    for (size_t index = 0; index < table_count; index++) {
        table_clear(&tables[index]);
    }
    free(tables);
    tables = NULL;
    table_count = 0;
    table_capacity = 0;
}

static Table *find_table(const char *name) {
    for (size_t index = 0; index < table_count; index++) {
        if (strcmp(tables[index].name, name) == 0) {
            return &tables[index];
        }
    }
    return NULL;
}

static Table *find_or_create_table(const char *name) {
    Table *table = find_table(name);
    if (table != NULL) {
        return table;
    }
    if (table_count == table_capacity) {
        size_t capacity = table_capacity ? table_capacity * 2 : 8;
        Table *grown = realloc(tables, capacity * sizeof(Table));
        if (grown == NULL) {
            return NULL;
        }
        tables = grown;
        table_capacity = capacity;
    }
    table = &tables[table_count];
    memset(table, 0, sizeof(*table));
    size_t length = strlen(name) + 1;
    table->name = malloc(length);
    if (table->name == NULL) {
        return NULL;
    }
    memcpy(table->name, name, length);
    table->next_id = 1;
    table_count++;
    return table;
}

static int table_reserve(Table *table, size_t extra) {
    size_t need = table->count + extra;
    if (need <= table->capacity) {
        return 0;
    }
    size_t capacity = table->capacity ? table->capacity * 2 : 8;
    while (capacity < need) {
        capacity *= 2;
    }
    Json **rows = realloc(table->rows, capacity * sizeof(Json *));
    if (rows == NULL) {
        return -1;
    }
    table->rows = rows;
    table->capacity = capacity;
    return 0;
}

static unsigned long long row_id(const Json *row) {
    const Json *id = json_object_get(row, "id");
    if (id == NULL || id->type != JSON_NUMBER) {
        return 0;
    }
    return (unsigned long long)id->as.number;
}

Json *store_insert(const char *table_name, Json *row) {
    if (table_name == NULL || row == NULL || row->type != JSON_OBJECT) {
        return NULL;
    }
    Table *table = find_or_create_table(table_name);
    if (table == NULL || table_reserve(table, 1) != 0) {
        return NULL;
    }
    if (json_object_set(row, "id", json_number((double)table->next_id)) != 0) {
        return NULL;
    }
    table->next_id++;
    table->rows[table->count++] = row;
    return row;
}

Json *store_get(const char *table_name, unsigned long long id) {
    Table *table = find_table(table_name);
    if (table == NULL) {
        return NULL;
    }
    for (size_t index = 0; index < table->count; index++) {
        if (row_id(table->rows[index]) == id) {
            return table->rows[index];
        }
    }
    return NULL;
}

Json *store_at(const char *table_name, size_t index) {
    Table *table = find_table(table_name);
    if (table == NULL || index >= table->count) {
        return NULL;
    }
    return table->rows[index];
}

size_t store_count(const char *table_name) {
    Table *table = find_table(table_name);
    return table == NULL ? 0 : table->count;
}

int store_remove(const char *table_name, unsigned long long id) {
    Table *table = find_table(table_name);
    if (table == NULL) {
        return 0;
    }
    for (size_t index = 0; index < table->count; index++) {
        if (row_id(table->rows[index]) == id) {
            json_free(table->rows[index]);
            memmove(&table->rows[index], &table->rows[index + 1],
                    (table->count - index - 1) * sizeof(Json *));
            table->count--;
            return 1;
        }
    }
    return 0;
}
