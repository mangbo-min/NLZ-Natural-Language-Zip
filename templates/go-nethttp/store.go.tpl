// {{包}}：内存存储层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 多实体共用一层：表名与字段顺序由调用方（实体元数据）传进来，不在模板里写死。
// 进程内 map[string][]Record + 自增 id，零第三方依赖、不落盘；进程退出即清空。
package main

import (
	"encoding/json"
	"strconv"
	"strings"
	"sync"
)

// Record 是一行数据：自增 id + 说明书里的字段值（键是字段名，允许中文）。
type Record struct {
	ID     int
	Values map[string]any
}

// Render 出参：id 在前，其余字段按实体声明顺序。手写 JSON 是为了保序
// （encoding/json 对 map 按键名排序，和 py 栈的字段顺序对不上）。
func (record Record) Render(entity *Entity) string {
	var builder strings.Builder
	builder.WriteString(`{"id":`)
	builder.WriteString(strconv.Itoa(record.ID))
	for _, field := range entity.Fields {
		value, present := record.Values[field.Name]
		if !present {
			continue
		}
		builder.WriteString(",")
		builder.WriteString(jsonOf(field.Name))
		builder.WriteString(":")
		builder.WriteString(jsonOf(value))
	}
	builder.WriteString("}")
	return builder.String()
}

// jsonOf 把任意值编码成 JSON；字符串会被正确转义（中文原样保留）。
func jsonOf(value any) string {
	raw, err := json.Marshal(value)
	if err != nil {
		return "null"
	}
	return string(raw)
}

// Store 是进程内存储：表名 → 记录切片（插入顺序），外加全局自增 id。
// 一把锁管全部读写：net/http 每个请求一个 goroutine，跨实体共用同一份存储。
type Store struct {
	mutex  sync.Mutex
	nextID int
	rows   map[string][]Record
}

// NewStore 建一个空存储；id 从 1 开始。
func NewStore() *Store {
	return &Store{nextID: 1, rows: make(map[string][]Record)}
}

// store 是进程内唯一实例；测试用 Reset 换成新的空存储。
var store = NewStore()

// Reset 清空全部表：给测试用，保证用例从干净状态出发。
// 用例串行执行（generated api_test.go 不开 t.Parallel），所以不需要额外加锁。
func Reset() {
	store = NewStore()
}

// Insert 追加一行并分配自增 id（payload 会被复制，避免记录与请求体共享状态）。
func (current *Store) Insert(table string, payload map[string]any) Record {
	current.mutex.Lock()
	defer current.mutex.Unlock()
	record := Record{ID: current.nextID, Values: copyValues(payload)}
	current.nextID++
	current.rows[table] = append(current.rows[table], record)
	return record
}

// List 按插入顺序返回某张表的所有行。
func (current *Store) List(table string) []Record {
	current.mutex.Lock()
	defer current.mutex.Unlock()
	rows := current.rows[table]
	out := make([]Record, 0, len(rows))
	for _, record := range rows {
		out = append(out, Record{ID: record.ID, Values: copyValues(record.Values)})
	}
	return out
}

// Get 查一行；没有返回 false。
func (current *Store) Get(table string, id int) (Record, bool) {
	current.mutex.Lock()
	defer current.mutex.Unlock()
	for _, record := range current.rows[table] {
		if record.ID == id {
			return Record{ID: record.ID, Values: copyValues(record.Values)}, true
		}
	}
	return Record{}, false
}

// Update 局部更新：只覆盖 payload 里真的出现的字段；行不存在返回 false。
func (current *Store) Update(table string, id int, payload map[string]any) (Record, bool) {
	current.mutex.Lock()
	defer current.mutex.Unlock()
	rows := current.rows[table]
	for index := range rows {
		if rows[index].ID != id {
			continue
		}
		merged := copyValues(rows[index].Values)
		for name, value := range payload {
			merged[name] = value
		}
		rows[index].Values = merged
		return Record{ID: id, Values: copyValues(merged)}, true
	}
	return Record{}, false
}

// Delete 删一行；没删到返回 false。
func (current *Store) Delete(table string, id int) bool {
	current.mutex.Lock()
	defer current.mutex.Unlock()
	rows := current.rows[table]
	for index := range rows {
		if rows[index].ID != id {
			continue
		}
		current.rows[table] = append(rows[:index:index], rows[index+1:]...)
		return true
	}
	return false
}

// copyValues 复制一层 map：记录内部状态不与其它人共享。
func copyValues(values map[string]any) map[string]any {
	out := make(map[string]any, len(values))
	for name, value := range values {
		out[name] = value
	}
	return out
}
