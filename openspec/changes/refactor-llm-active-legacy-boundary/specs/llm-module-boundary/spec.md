## ADDED Requirements
### Requirement: LLM 现役与 legacy 模块必须分层隔离
代码库 SHALL 将当前业务主链路依赖的 LLM 模块与历史/实验性质的 LLM 封装模块分开组织，避免 legacy 模块继续以顶层现役入口的形式暴露给业务代码。

#### Scenario: 现役模块保持顶层可见，legacy 模块迁入独立命名空间
- **WHEN** 开发者查看 `llm/` 目录与其公开导出
- **THEN** 现役主链路使用的模块仍位于清晰的现役位置
- **AND** `AgentFactory`、OpenAI/DeepSeek 旧 Agent 封装及其 JSON guard/schema 辅助模块位于独立的 legacy 命名空间
- **AND** 顶层 `llm` 包默认导出不再把 legacy 工厂作为现役入口暴露

#### Scenario: 仓库内 legacy 引用迁移到新路径
- **WHEN** 仓库内测试、示例或文档引用 legacy LLM 封装
- **THEN** 它们使用 legacy 命名空间路径
- **AND** 现役聊天主链路不依赖 legacy 命名空间中的模块
