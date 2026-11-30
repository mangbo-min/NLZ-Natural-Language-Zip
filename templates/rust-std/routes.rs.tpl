// {{包}}：路由层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//!
//! 每个实体一组 CRUD：POST 201 / GET 列表 200 / GET 单项 200|404 /
//! PATCH（及 PUT）200|400|404 / DELETE 204|404。规则校验在 validate 里。
//! handle(method, path, body) -> (状态码, 响应体) 是唯一入口，main.rs 的 HTTP 服务调它。
use std::collections::BTreeMap;

use crate::json::Json;
use crate::store::{with_store, Record};

/// 一个实体的静态元数据：路由前缀 / 表名 / 可写字段 / 404 文案。
pub struct Entity {
    pub route: &'static str,
    pub table: &'static str,
    pub fields: &'static [&'static str],
    pub missing: &'static str,
}

pub const ENTITIES: &[Entity] = &[
{{#entities}}
    Entity {
        route: "{{route}}",
        table: "{{table}}",
        fields: &{{fields_list}},
        missing: {{missing_message_json}},
    },
{{/entities}}
];

/// 字段默认值：`默认值` 语句生成。缺省字段在插入时补上（有默认值才补）。
macro_rules! set_default {
    ($record:expr, $name:literal) => {};
    ($record:expr, $name:literal = $value:expr) => {
        $record.set($name, Json::from($value));
    };
}

pub fn handle(method: &str, path: &str, body: &str) -> (u16, String) {
    let path = path.split('?').next().unwrap_or(path);
    let path = if path.len() > 1 {
        path.trim_end_matches('/')
    } else {
        path
    };
    match resolve(path) {
        Some((entity, Some(id))) => item(entity, method, id, body),
        Some((entity, None)) => collection(entity, method, body),
        None => (404, error_body("not found")),
    }
}

/// 路径 → (实体, 单项 id)。最长路由前缀优先，避免 /a 吃掉 /a/b。
fn resolve(path: &str) -> Option<(&'static Entity, Option<u64>)> {
    let mut found = None;
    let mut best = 0;
    for entity in ENTITIES {
        let route = entity.route;
        let rest = match path.strip_prefix(route) {
            Some(rest) => rest,
            None => continue,
        };
        let matched = if rest.is_empty() {
            Some(None)
        } else if let Some(id_part) = rest.strip_prefix('/') {
            if !id_part.is_empty() && id_part.bytes().all(|byte| byte.is_ascii_digit()) {
                id_part.parse::<u64>().ok().map(Some)
            } else {
                None
            }
        } else {
            None
        };
        if let Some(id) = matched {
            if route.len() >= best {
                best = route.len();
                found = Some((entity, id));
            }
        }
    }
    found
}

fn collection(entity: &'static Entity, method: &str, body: &str) -> (u16, String) {
    match method.to_ascii_uppercase().as_str() {
        "GET" => (200, list_body(entity)),
        "POST" => create(entity, body),
        _ => (405, error_body("method not allowed")),
    }
}

fn item(entity: &'static Entity, method: &str, id: u64, body: &str) -> (u16, String) {
    match method.to_ascii_uppercase().as_str() {
        "GET" => match with_store(|store| store.get(entity.table, id)) {
            Some(record) => (200, record.to_json().render()),
            None => (404, error_body(entity.missing)),
        },
        "PATCH" | "PUT" => update(entity, id, body),
        "DELETE" => {
            if with_store(|store| store.delete(entity.table, id)) {
                (204, String::new())
            } else {
                (404, error_body(entity.missing))
            }
        }
        _ => (405, error_body("method not allowed")),
    }
}

fn create(entity: &'static Entity, body: &str) -> (u16, String) {
    let payload = match payload_of(body) {
        Ok(payload) => payload,
        Err(message) => return (400, error_body(&message)),
    };
    if let Some((status, message)) = validate(entity.table, &payload) {
        return (status, error_body(message));
    }
    let mut record = Record::new(0);
    for key in entity.fields {
        if let Some(value) = payload.get(*key) {
            record.set(key, value.clone());
        }
    }
    apply_defaults(entity.table, &mut record);
    let stored = with_store(|store| store.insert(entity.table, record));
    (201, stored.to_json().render())
}

fn update(entity: &'static Entity, id: u64, body: &str) -> (u16, String) {
    let payload = match payload_of(body) {
        Ok(payload) => payload,
        Err(message) => return (400, error_body(&message)),
    };
    if let Some((status, message)) = validate(entity.table, &payload) {
        return (status, error_body(message));
    }
    match with_store(|store| store.update(entity.table, id, entity.fields, &payload)) {
        Some(record) => (200, record.to_json().render()),
        None => (404, error_body(entity.missing)),
    }
}

fn list_body(entity: &'static Entity) -> String {
    let records = with_store(|store| store.list(entity.table));
    let items: Vec<Json> = records.iter().map(|record| record.to_json()).collect();
    Json::Arr(items).render()
}

fn payload_of(body: &str) -> Result<BTreeMap<String, Json>, String> {
    let trimmed = body.trim();
    if trimmed.is_empty() {
        return Ok(BTreeMap::new());
    }
    match Json::parse(trimmed)? {
        Json::Obj(map) => Ok(map),
        _ => Err("请求体必须是 JSON 对象".to_string()),
    }
}

/// 规则校验：`规则 字段为空 -> 4xx "消息"`。没带这个字段不算空（PATCH 局部更新语义）。
fn validate(table: &str, payload: &BTreeMap<String, Json>) -> Option<(u16, &'static str)> {
{{#entities}}
    if table == "{{table}}" {
{{#rules}}        if is_blank(payload, "{{field}}") {
            return Some(({{status}}, {{message_json}}));
        }
{{/rules}}
        return None;
    }
{{/entities}}
    None
}

fn is_blank(payload: &BTreeMap<String, Json>, key: &str) -> bool {
    match payload.get(key) {
        None => false,
        Some(Json::Null) => true,
        Some(Json::Str(text)) => text.trim().is_empty(),
        Some(_) => false,
    }
}

fn apply_defaults(table: &str, record: &mut Record) {
{{#entities}}
    if table == "{{table}}" {
{{#fields}}        set_default!(record, "{{name}}"{{default_json}});
{{/fields}}
        return;
    }
{{/entities}}
}

fn error_body(message: &str) -> String {
    let mut map = BTreeMap::new();
    map.insert("detail".to_string(), Json::Str(message.to_string()));
    Json::Obj(map).render()
}
