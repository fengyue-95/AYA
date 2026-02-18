# Change: Migrate Chat Execution to LangChain Agents

## Why
当前聊天执行链路基于自定义 ToolSpec + OpenAI tool-calling，难以与 LangChain 生态深度集成（MCP 工具、Agent、回调观测）。为了全项目统一到 LangChain 体系，需要将工具加载与调用、Agent 执行链路整体迁移。

## What Changes
- **BREAKING**：LLM 生成链路从自定义 OpenAI tool-calling 切换为 LangChain Agent 执行。
- MCP 工具通过 `MultiServerMCPClient` 加载，统一产出 LangChain Tool。
- 本地工具改为 `StructuredTool`/`Tool` 并与 MCP 工具合并。
- Langfuse 通过 LangChain callbacks 全链路挂载（含工具调用）。
- 继续保留现有 prompt 组装流程与 RAG 输出结构，只替换“生成/工具调用”执行层。

## Impact
- Affected specs: `agent-execution` (new)
- Affected code: `service/chat/chat.py`, `service/chat/llm_generation.py`, `service/common/tool_loader.py`, `service/common/langfuse_integration.py`, `tool/local/*`, MCP 配置加载逻辑
- External dependencies: `langchain`, `langchain-openai`(或对应模型适配), `langchain-mcp-adapters`
