## Context
当前聊天链路使用自定义 ToolSpec 与 OpenAI tool-calling。项目计划全面迁移到 LangChain 体系，以便统一工具生态（MCP/本地工具）、Agent 运行机制与可观测性回调。

## Goals / Non-Goals
- Goals:
  - 用 LangChain Agent 执行所有工具调用与生成。
  - MCP 工具通过 `MultiServerMCPClient` 标准化加载。
  - 本地工具使用 LangChain `StructuredTool` 统一封装。
  - 保留现有 prompt 组装/RAG/decision_meta 逻辑。
- Non-Goals:
  - 不改变现有域路由与 RAG 检索逻辑。
  - 不重写存量数据库结构。

## Decisions
- Decision: 用 LangChain Agent 取代自定义 tool-calling
  - Why: 统一工具生态与回调机制，减少自维护协议成本。
- Decision: MCP 工具由 `MultiServerMCPClient` 拉取
  - Why: 直接复用官方 MCP 适配器，减少协议层重复实现。
- Decision: 本地工具全部转换为 `StructuredTool`
  - Why: 工具类型统一，便于 Agent 与回调处理。

## Risks / Trade-offs
- 风险: 依赖增多（langchain + adapters）
  - 缓解: 版本锁定与兼容性测试
- 风险: Agent 执行链路调试复杂度上升
  - 缓解: 引入更完整的 Langfuse callback 记录

## Migration Plan
1. 引入 LangChain MCP 工具加载器与本地工具封装
2. 替换聊天生成路径为 AgentExecutor
3. 验证工具调用与 Langfuse 链路
4. 补齐单测与回归验证

## Open Questions
- MCP 工具是否需要缓存策略（按会话或全局）？
- Agent 策略选型：`openai-tools` 还是 `react`？
