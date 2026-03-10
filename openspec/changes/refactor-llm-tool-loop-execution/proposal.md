# Change: Refactor Chat Tool Execution to Manual LLM Invoke Loop

## Why
当前 `generate_answer_with_tools()` 通过 LangChain `create_agent(...).invoke(...)` 隐式完成工具编排。该模式对工具错误反馈、重试语义、消息回灌顺序和终止条件的控制粒度不够，已经不满足当前对“显式重试 + 显式工具回放”的需求。

## What Changes
- **BREAKING**：将聊天生成执行层从 `create_agent` 切换为手写 `llm.invoke` 循环。
- 使用 `llm.bind_tools(tool_specs)` 让模型直接返回 `tool_calls`，由业务层显式执行工具并回灌 `ToolMessage`。
- 将工具不存在、参数校验失败、工具运行异常转成可回放的错误 `ToolMessage`，允许模型在限定轮数内修正并重试。
- 为模型直接调用异常增加有界重试策略，避免瞬时失败直接终止主链路。
- 保持现有 prompt 组装、RAG、Langfuse session 透传、返回值接口不变。

## Impact
- Affected specs: `agent-execution` (new)
- Affected code: `service/chat/llm_generation.py`, `service/chat/chat.py`, `manus/llm_client.py`, `manus/planner.py`, `test/service/llm_generation_test.py`
- Compatibility: `generate_answer_with_tools()` 继续返回 `str`，上层调用方无需改签名
