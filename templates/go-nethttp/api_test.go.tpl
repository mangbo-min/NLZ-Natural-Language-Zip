// {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个用例。
//
// 只断言状态码：Handle(方法, 路径, 请求体) → (状态码, 响应体)。
// 用例按说明书顺序执行、共用同一个进程内存储（真服务里状态也会累积），
// 所以「先 201 建出来、再 DELETE 它 204」这类用例能过；别加 t.Parallel。
package main

import "testing"

{{#entities}}
{{#tests}}
func Test_{{func}}(t *testing.T) {
	status, payload := Handle("{{method}}", "{{path}}", `{{body_json}}`)
	if status != {{status}} {
		t.Fatalf("{{method}} {{path}} 期望 {{status}}，实际 %d：%s", status, payload)
	}
}

{{/tests}}
{{/entities}}
