// {{包}}：路由层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// Handle(方法, 路径, 请求体) → (状态码, 响应体) 是唯一入口：
// main.go 的真实 net/http 服务调它，api_test.go 也直接调它 —— 测的就是线上跑的那条路。
// 状态码对齐 py 栈：POST 201 / GET 200 / PATCH、PUT 200 / DELETE 204 /
// 行不存在 404 / 规则不过用规则自带状态码 / 缺必填 422 / 请求体不是 JSON 对象 400。
package main

import (
	"encoding/json"
	"strconv"
	"strings"
)

// Handle 处理一次请求；不碰 net/http，方便测试直接断言状态码。
func Handle(method, rawPath, body string) (int, string) {
	entity, rest, matched := FindByRoute(normalizePath(rawPath))
	if !matched {
		return 404, errorBody("路由不存在")
	}
	switch strings.ToUpper(method) {
	case "GET":
		if rest == "" {
			return 200, listBody(entity)
		}
		id, ok := parseID(rest)
		if !ok {
			return 404, errorBody(entity.Missing)
		}
		record, found := store.Get(entity.Table, id)
		if !found {
			return 404, errorBody(entity.Missing)
		}
		return 200, record.Render(entity)
	case "POST":
		if rest != "" {
			return 405, errorBody("方法不支持")
		}
		return create(entity, body)
	case "PATCH", "PUT":
		if rest == "" {
			return 405, errorBody("方法不支持")
		}
		id, ok := parseID(rest)
		if !ok {
			return 404, errorBody(entity.Missing)
		}
		return update(entity, id, body)
	case "DELETE":
		if rest == "" {
			return 405, errorBody("方法不支持")
		}
		id, ok := parseID(rest)
		if !ok {
			return 404, errorBody(entity.Missing)
		}
		if !store.Delete(entity.Table, id) {
			return 404, errorBody(entity.Missing)
		}
		return 204, ""
	}
	return 405, errorBody("方法不支持")
}

// normalizePath 去掉 query 与末尾斜杠：/tasks?x=1 与 /tasks/ 都当集合。
func normalizePath(raw string) string {
	path := raw
	if cut := strings.IndexByte(path, '?'); cut >= 0 {
		path = path[:cut]
	}
	path = strings.TrimSpace(path)
	if path == "" {
		return "/"
	}
	trimmed := strings.TrimRight(path, "/")
	if trimmed == "" {
		return "/"
	}
	return trimmed
}

// parseID 把 "/12" 解成 12；不是正整数就当「这条不存在」。
func parseID(rest string) (int, bool) {
	id, err := strconv.Atoi(strings.TrimPrefix(rest, "/"))
	if err != nil || id <= 0 {
		return 0, false
	}
	return id, true
}

// listBody 出参是实体记录的 JSON 数组，按插入顺序。
func listBody(entity *Entity) string {
	records := store.List(entity.Table)
	parts := make([]string, 0, len(records))
	for _, record := range records {
		parts = append(parts, record.Render(entity))
	}
	return "[" + strings.Join(parts, ",") + "]"
}

// create：POST 集合。顺序对齐 pydantic：解析 → 补默认值 → 必填 422 → 规则 4xx → 201。
func create(entity *Entity, body string) (int, string) {
	payload, status, message := payloadOf(body)
	if status != 0 {
		return status, errorBody(message)
	}
	entity.ApplyDefaults(payload)
	if missing := entity.MissingRequired(payload); missing != "" {
		return 422, errorBody("字段 " + missing + " 为必填")
	}
	if rule := entity.FirstBrokenRule(payload); rule != nil {
		return rule.Status, errorBody(rule.Message)
	}
	return 201, store.Insert(entity.Table, payload).Render(entity)
}

// update：PATCH/PUT 单条。必填照样要齐（pydantic 是同一套入参模型），但不补默认值。
func update(entity *Entity, id int, body string) (int, string) {
	payload, status, message := payloadOf(body)
	if status != 0 {
		return status, errorBody(message)
	}
	if missing := entity.MissingRequired(payload); missing != "" {
		return 422, errorBody("字段 " + missing + " 为必填")
	}
	if rule := entity.FirstBrokenRule(payload); rule != nil {
		return rule.Status, errorBody(rule.Message)
	}
	record, found := store.Update(entity.Table, id, payload)
	if !found {
		return 404, errorBody(entity.Missing)
	}
	return 200, record.Render(entity)
}

// payloadOf 读请求体：空 body 当一个空对象（和 py 栈一致）；不是 JSON 对象 → 400。
func payloadOf(body string) (map[string]any, int, string) {
	trimmed := strings.TrimSpace(body)
	if trimmed == "" {
		return map[string]any{}, 0, ""
	}
	decoder := json.NewDecoder(strings.NewReader(trimmed))
	decoder.UseNumber()
	var value any
	if err := decoder.Decode(&value); err != nil {
		return nil, 400, "请求体不是合法 JSON"
	}
	object, ok := value.(map[string]any)
	if !ok {
		return nil, 400, "请求体必须是 JSON 对象"
	}
	return object, 0, ""
}

// errorBody 错误响应体：{"detail": "..."}，和 py 栈的 HTTPException 形状一致。
func errorBody(message string) string {
	raw, err := json.Marshal(map[string]string{"detail": message})
	if err != nil {
		return `{"detail":"error"}`
	}
	return string(raw)
}
