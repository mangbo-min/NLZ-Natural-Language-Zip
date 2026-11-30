//! {{包}}：库入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//!
//! 装配四层：JSON 编解码（json）/ 内存存储（store）/ 路由与校验（routes）/ HTTP 服务（main）。
//! 零第三方 crate，只用 std。
pub const PACKAGE: &str = "{{包}}";

pub mod json;
pub mod routes;
pub mod store;

pub use routes::handle;
