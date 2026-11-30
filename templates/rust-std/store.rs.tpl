// {{包}}：内存存储层（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//!
//! 多实体共用一层：表名、字段列表由调用方传进来，不在模板里写死。
//! 用 std 的 Mutex + BTreeMap 做进程内存储（零依赖、不落盘，进程退出即清空）。
use std::collections::BTreeMap;
use std::sync::Mutex;

use crate::json::Json;

/// 一行记录：自增 id + 该实体的可写字段（键是说明书里的字段名，允许中文）。
#[derive(Clone, Debug)]
pub struct Record {
    pub id: u64,
    pub values: BTreeMap<String, Json>,
}

impl Record {
    pub fn new(id: u64) -> Record {
        Record {
            id,
            values: BTreeMap::new(),
        }
    }

    pub fn get(&self, key: &str) -> Option<&Json> {
        self.values.get(key)
    }

    pub fn set(&mut self, key: &str, value: Json) {
        self.values.insert(key.to_string(), value);
    }

    /// 出参：id 在前，其余字段按键名排序（BTreeMap 保证顺序确定）。
    pub fn to_json(&self) -> Json {
        let mut map = BTreeMap::new();
        map.insert("id".to_string(), Json::Int(self.id as i64));
        for (key, value) in &self.values {
            map.insert(key.clone(), value.clone());
        }
        Json::Obj(map)
    }
}

pub struct Store {
    next_id: u64,
    rows: BTreeMap<String, Vec<Record>>,
}

impl Store {
    pub const fn new() -> Store {
        Store {
            next_id: 1,
            rows: BTreeMap::new(),
        }
    }

    pub fn insert(&mut self, table: &str, mut record: Record) -> Record {
        record.id = self.next_id;
        self.next_id += 1;
        self.rows
            .entry(table.to_string())
            .or_default()
            .push(record.clone());
        record
    }

    pub fn list(&self, table: &str) -> Vec<Record> {
        self.rows.get(table).cloned().unwrap_or_default()
    }

    pub fn get(&self, table: &str, id: u64) -> Option<Record> {
        self.rows
            .get(table)?
            .iter()
            .find(|record| record.id == id)
            .cloned()
    }

    /// 局部更新：只覆盖 payload 里真的出现的字段。
    pub fn update(
        &mut self,
        table: &str,
        id: u64,
        fields: &[&str],
        payload: &BTreeMap<String, Json>,
    ) -> Option<Record> {
        let rows = self.rows.get_mut(table)?;
        let record = rows.iter_mut().find(|record| record.id == id)?;
        for key in fields {
            if let Some(value) = payload.get(*key) {
                record.set(key, value.clone());
            }
        }
        Some(record.clone())
    }

    pub fn delete(&mut self, table: &str, id: u64) -> bool {
        let Some(rows) = self.rows.get_mut(table) else {
            return false;
        };
        let before = rows.len();
        rows.retain(|record| record.id != id);
        rows.len() < before
    }
}

static STORE: Mutex<Store> = Mutex::new(Store::new());

/// 进程内唯一存储入口；锁中毒（某个线程 panic）时继续用里面的数据，不把服务拖死。
pub fn with_store<T>(f: impl FnOnce(&mut Store) -> T) -> T {
    let mut guard = STORE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    f(&mut guard)
}

/// 清空全部表：给测试用，保证每条用例从干净状态出发（对应 py 栈每个用例一个新库）。
pub fn reset() {
    with_store(|store| *store = Store::new());
}
