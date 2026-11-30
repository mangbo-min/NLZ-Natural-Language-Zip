// {{包}}：实体元数据层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 中文实体名 / 字段名只作为「数据」存在：字符串表 + 下标命名，不生成 Go 标识符。
// 说明书里写 `实体 商品: 名称:str` 时，这些名字只出现在字符串字面量与 JSON 键里，
// 不会变成 Go 的变量/类型名，所以中文名不会让 go build 面对奇怪的标识符。
package main

import (
	"encoding/json"
	"strings"
)

// Field 是实体里的一个可写字段（id 是自增主键，不在这里）。
// DefaultJSON 为 JSON 文本；空串表示「没有默认值」= 必填（pydantic 语义）。
type Field struct {
	Name        string
	Kind        string
	DefaultJSON string
}

// Rule 是说明书里的一条规则：某个 str 字段为空 → 状态码 + 文案。
type Rule struct {
	Field   string
	Status  int
	Message string
}

// Entity 是一个实体的静态元数据：路由前缀 / 表名 / 字段 / 规则 / 404 文案。
type Entity struct {
	Ident   string
	Route   string
	Table   string
	Missing string
	Fields  []Field
	Rules   []Rule
}

// Entities 按说明书顺序列出所有实体；路由匹配与校验都查这张表。
var Entities = []Entity{
{{#entities}}	{
		Ident:   "{{ident}}",
		Route:   {{route_json}},
		Table:   "{{table}}",
		Missing: {{missing_message_json}},
		Fields: []Field{
{{#fields}}			{Name: "{{name}}", Kind: "{{kind}}", DefaultJSON: `{{default_value_json}}`},
{{/fields}}		},
		Rules: []Rule{
{{#rules}}			{Field: "{{field}}", Status: {{status}}, Message: {{message_json}}},
{{/rules}}		},
	},
{{/entities}}}

// Required 列出必填字段：没有默认值的可写字段。
func (entity *Entity) Required() []string {
	names := make([]string, 0, len(entity.Fields))
	for _, field := range entity.Fields {
		if field.DefaultJSON == "" {
			names = append(names, field.Name)
		}
	}
	return names
}

// ApplyDefaults 给 POST 的请求体补齐默认值；PATCH/PUT 不调用（保持「只改传进来的字段」）。
// 默认值以 JSON 文本形式生成，这里 decode 一次——空串（没有默认值）在编译期就跳过了，
// 所以模板不需要为「有没有默认值」写两个分支。
func (entity *Entity) ApplyDefaults(payload map[string]any) {
	for _, field := range entity.Fields {
		if field.DefaultJSON == "" {
			continue
		}
		if _, present := payload[field.Name]; present {
			continue
		}
		var value any
		if err := json.Unmarshal([]byte(field.DefaultJSON), &value); err != nil {
			// 默认值由模板从说明书生成，理论上一定合法；真不合法也不让请求 500。
			continue
		}
		payload[field.Name] = value
	}
}

// MissingRequired 返回第一个缺失的必填字段名；都齐了返回空串。
func (entity *Entity) MissingRequired(payload map[string]any) string {
	for _, name := range entity.Required() {
		if _, present := payload[name]; !present {
			return name
		}
	}
	return ""
}

// FirstBrokenRule 返回第一条被违反的规则；只在请求真的带上该字段时才校验。
func (entity *Entity) FirstBrokenRule(payload map[string]any) *Rule {
	for index := range entity.Rules {
		rule := &entity.Rules[index]
		value, present := payload[rule.Field]
		if !present {
			continue
		}
		if value == nil {
			return rule
		}
		if text, isText := value.(string); isText && strings.TrimSpace(text) == "" {
			return rule
		}
	}
	return nil
}

// FindByRoute 按最长路由前缀匹配：/a 与 /a/b 并存时，/a/b 下的请求归 /a/b。
// 返回命中的实体、去掉前缀后剩下的部分（"" = 集合，"/<id>" = 单条）。
func FindByRoute(path string) (*Entity, string, bool) {
	best := -1
	var found *Entity
	var rest string
	for index := range Entities {
		entity := &Entities[index]
		if path != entity.Route && !strings.HasPrefix(path, entity.Route+"/") {
			continue
		}
		if len(entity.Route) <= best {
			continue
		}
		best = len(entity.Route)
		found = entity
		rest = path[len(entity.Route):]
	}
	return found, rest, found != nil
}
