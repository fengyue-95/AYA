## Context
当前 Embedding 使用自定义 HTTP/OpenAI 客户端实现，MCP stdio 调用在部分路径中需要重复启动进程。项目已迁移到 LangChain Agent 体系，需要进一步统一 Embedding 与 MCP 调用的运行时策略。

## Goals / Non-Goals
- Goals:
  - 使用 LangChain Embeddings 统一构建 OpenAI / Ollama / 其他后端。
  - MCP 工具调用具备异步池化与并发限制，降低启动开销。
  - 观测链路覆盖 embeddings 与 MCP 调用。
- Non-Goals:
  - 不改动现有 RAG/路由业务逻辑。
  - 不引入新的向量数据库或存储结构。

## Decisions
- Decision: Embedding 统一通过 LangChain embeddings factory
  - Why: 与 LangChain LLM/Agent 体系一致，减少自定义逻辑。
- Decision: MCP 调用引入异步池化
  - Why: stdio 启动成本高，池化降低延迟并可控资源占用。

## Risks / Trade-offs
- 风险: 依赖增加（langchain-community 或对应 embedding provider）
  - 缓解: 限制版本并补充兼容性测试
- 风险: MCP 池化导致资源泄露或并发争用
  - 缓解: 明确超时、回收与并发上限，并加入监控日志

## Migration Plan
1. 新增 LangChain embedding factory，并在 embedding_provider 中切换调用
2. 引入 MCP async pool 并接入调用链路
3. 补充测试与观测
4. 灰度验证与回滚策略

## Open Questions
- Embedding provider 是否需要缓存策略（请求级 / 进程级）？
- MCP pool 维度：按 server_id 还是按 tool？
