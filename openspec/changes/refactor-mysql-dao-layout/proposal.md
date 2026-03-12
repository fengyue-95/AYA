# Change: 收口 MySQL DAO 目录层级

## Why
当前项目将 MySQL ORM/DAO 代码放在仓库顶层 `dao/` 目录下，而业务侧实际已经通过 `service/storage/mysql_chat_service.py` 做了一层存储服务封装。继续保留顶层 `dao/` 会带来两个问题：
- 模块边界不清晰，容易让 API/业务层直接穿透到 DAO/DB 基础设施；
- 目录语义与现有 `service/storage/` 分层不一致，增加维护成本。

## What Changes
- 将顶层 `dao/` 收口到 `service/storage/mysql_dao/` 命名空间。
- 保留现有 ORM/DAO 能力与表结构不变，仅调整目录与 import 路径。
- 更新 `service/storage/mysql_chat_service.py`、API、测试、文档中的引用。
- 清理 `dao/.DS_Store` 等无效文件。

## Impact
- Affected specs: `prompt-storage`，新增 `storage-module-boundary`
- Affected code:
  - `dao/db.py`
  - `dao/chat_dao.py`
  - `dao/agent_domains_dao.py`
  - `dao/prompt_templates_dao.py`
  - `service/storage/mysql_chat_service.py`
  - `api/message.py`
  - `test/mysql/*`
  - 相关文档与说明
