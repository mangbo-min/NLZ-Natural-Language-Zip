# {{包}}：Rust 标准库实现（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
# 零第三方 crate：HTTP（std::net）、JSON、内存存储全部用标准库手写。
[package]
# Cargo 包名只允许 ASCII；说明书里的「包 {{包}}」写进 description / 源码常量，保证中文包名也能构建。
name = "nlz-app"
version = "0.1.0"
edition = "2021"
rust-version = "1.100"
description = "{{包}}：由 NLZ 生成的标准库 CRUD 服务"

[lib]
name = "nlz_app"
path = "src/lib.rs"

[[bin]]
name = "nlz-app"
path = "src/main.rs"

[dependencies]
