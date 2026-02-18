# Change: Add LangChain Embeddings and Async MCP Pooling

## Why
当前 Embedding 与 MCP 调用仍是自定义实现，未与 LangChain 体系统一。为了保持全链路一致性与扩展性，需要切换到 LangChain Embeddings，同时为 MCP 工具调用引入异步池化机制，降低高并发场景下的阻塞与进程开销。

## What Changes
- **BREAKING**：Embedding 生成路径从自定义 HTTP/OpenAI 客户端迁移为 LangChain Embeddings 接口。
- MCP 工具调用支持异步池化与并发限制（避免每次请求启动新进程）。
- 统一 LangChain LLM 与 Embeddings 的构建方式与配置解析。

## Impact
- Affected specs: `langchain-runtime` (new)
- Affected code: `service/common/embedding_provider.py`, `service/common/langchain_factory.py`, `service/common/langchain_tool_loader.py`, MCP stdio 调用逻辑
- External dependencies: `langchain-core`, `langchain-openai` (已存在), 可能新增 `langchain-community` 适配
