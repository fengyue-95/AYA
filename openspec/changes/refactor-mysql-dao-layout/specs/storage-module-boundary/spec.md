## ADDED Requirements
### Requirement: MySQL DAO 实现必须位于 storage 命名空间内
系统 SHALL 将 MySQL 的 SQLAlchemy Base、ORM model 与 DAO 实现组织在 storage 命名空间内，而不是仓库顶层目录，以体现其属于存储层内部实现。

#### Scenario: 业务层通过 storage 子层访问 DAO 实现
- **WHEN** 开发者查看 MySQL 存储相关代码目录
- **THEN** DAO/ORM 代码位于 `service/storage` 之下的专用子目录
- **AND** 业务层通过 storage 层模块访问这些能力，而不是依赖仓库顶层 `dao` 包
