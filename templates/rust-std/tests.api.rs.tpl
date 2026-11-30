// {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个用例。
//!
//! 只断言状态码：handle(方法, 路径, body) -> (状态码, 响应体)。
//! 每条用例先 reset()，从干净存储出发（对应 py 栈每个用例一个新数据库）。
use nlz_app::routes::handle;

{{#entities}}
{{#tests}}
#[test]
fn {{func}}() {
    nlz_app::store::reset();
    let response = handle("{{method}}", "{{path}}", r##"{{body_json}}"##);
    assert_eq!(response.0, {{status}}, "{}", response.1);
}

{{/tests}}
{{/entities}}
