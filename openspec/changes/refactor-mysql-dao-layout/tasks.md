## 1. 目录迁移
- [x] 1.1 创建 `service/storage/mysql_dao/` 并迁移 `db.py`、`chat_dao.py`、`agent_domains_dao.py`、`prompt_templates_dao.py`。
- [x] 1.2 删除顶层 `dao/` 中的无效文件与空目录。

## 2. 引用更新
- [x] 2.1 更新 `service/storage/mysql_chat_service.py`、API、测试中的 DAO import。
- [x] 2.2 更新仓库内直接引用旧 `dao/` 路径的文档说明。
- [x] 2.3 确保 `api` 层不再依赖旧顶层 `dao` 命名空间。

## 3. 验证
- [x] 3.1 运行语法检查与 MySQL 定点测试。
- [x] 3.2 回归依赖 `mysql_chat_service` 的关键路径导入。
- [x] 3.3 执行 OpenSpec 校验。
