## Context
当前 MySQL 相关代码分成两层：
- 顶层 `dao/`：SQLAlchemy Base、ORM model、DAO 方法
- `service/storage/mysql_chat_service.py`：对外暴露的存储服务封装

运行时主链路基本通过 `mysql_chat_service.py` 间接使用 DAO，但仍存在 API/测试直接引用 `dao.db` 或 `dao.*` 的情况。

## Goals / Non-Goals
- Goals:
  - 将 MySQL ORM/DAO 代码迁入 `service/storage/` 语义空间。
  - 让目录结构体现“DAO 是 storage 内部实现层”。
  - 不改变表结构、SQL 行为和业务对外接口。
- Non-Goals:
  - 不将 DAO 重写为 repository 模式。
  - 不调整 MySQL schema。
  - 不改动 Redis/Mongo 存储层布局。

## Decisions
- Decision: 顶层 `dao/` 迁移到 `service/storage/mysql_dao/`。
  - Rationale: 保留 `dao` 术语，同时明确它属于 MySQL 存储子层。
- Decision: 现有 DAO 类名与 ORM model 名保持不变，仅改 import 路径。
  - Rationale: 降低本次重构风险。
- Decision: `api` 层不再直接引用旧顶层 `dao` 路径。
  - Rationale: 避免继续扩大顶层目录耦合。

## Risks / Trade-offs
- 风险：存在遗漏 import，导致运行时或测试导入失败。
  - Mitigation: 全局引用扫描、py_compile、MySQL 定点测试回归。
- 风险：文档仍保留旧目录路径。
  - Mitigation: 更新仓库内直接引用 `dao/` 的说明文档。

## Migration Plan
1. 创建 `service/storage/mysql_dao/` 目录并迁移文件。
2. 更新所有仓库内 import。
3. 删除顶层 `dao/` 与无效文件。
4. 回归 MySQL 相关测试与直接引用路径。
