// {{包}}：内存存储层（动态库版，模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 多实体共用一层：表名、字段列表由调用方传进来，不在模板里写死。
// 用 std::map + std::vector 做进程内存储（零依赖、不落盘，DLL 卸载或宿主退出即清空）。
// 每个实体一张表、各自自增 id；验收宿主是单线程顺序调用，所以不加锁。
#pragma once

#include <map>
#include <string>
#include <utility>
#include <vector>

#include "json.hpp"

namespace nlz {

/// 一行记录：自增 id + 该实体的可写字段（键是说明书里的字段名，允许中文）。
struct Record {
  long long id = 0;
  std::map<std::string, Json> values;

  const Json* find(const std::string& key) const {
    const auto found = values.find(key);
    return found == values.end() ? nullptr : &found->second;
  }
};

struct TableState {
  long long next_id = 1;
  std::vector<Record> rows;
};

class Store {
 public:
  Record insert(const std::string& table, Record record) {
    TableState& state = tables_[table];
    record.id = state.next_id;
    ++state.next_id;
    state.rows.push_back(record);
    return record;
  }

  std::vector<Record> list(const std::string& table) const {
    const auto found = tables_.find(table);
    return found == tables_.end() ? std::vector<Record>() : found->second.rows;
  }

  bool get(const std::string& table, long long id, Record& out) const {
    const auto found = tables_.find(table);
    if (found == tables_.end()) {
      return false;
    }
    for (const Record& record : found->second.rows) {
      if (record.id == id) {
        out = record;
        return true;
      }
    }
    return false;
  }

  /// 局部更新：只覆盖 patch 里真的出现的字段（patch 已由路由层筛成可写字段）。
  bool update(const std::string& table, long long id,
              const std::map<std::string, Json>& patch, Record& out) {
    const auto found = tables_.find(table);
    if (found == tables_.end()) {
      return false;
    }
    for (Record& record : found->second.rows) {
      if (record.id != id) {
        continue;
      }
      for (const auto& entry : patch) {
        record.values[entry.first] = entry.second;
      }
      out = record;
      return true;
    }
    return false;
  }

  bool remove(const std::string& table, long long id) {
    const auto found = tables_.find(table);
    if (found == tables_.end()) {
      return false;
    }
    std::vector<Record>& rows = found->second.rows;
    for (auto row = rows.begin(); row != rows.end(); ++row) {
      if (row->id == id) {
        rows.erase(row);
        return true;
      }
    }
    return false;
  }

  void reset() { tables_.clear(); }

 private:
  std::map<std::string, TableState> tables_;
};

/// 进程内唯一存储入口。
inline Store& store() {
  static Store instance;
  return instance;
}

/// 清空全部表：给测试用，保证从干净状态出发（对应 py 栈每个用例一个新库）。
inline void reset_store() { store().reset(); }

}  // namespace nlz
