## Context
当前聊天和 Manus step 执行都复用 `generate_answer_with_tools()`。该函数内部依赖 LangChain agent runtime 自动完成工具调用。新需求要求把执行路径改成显式的 `llm.invoke` 循环，以便精确控制失败重试、工具消息回灌和终止逻辑。

## Goals / Non-Goals
- Goals:
  - 用显式消息循环替换 `create_agent`。
  - 允许模型基于工具错误反馈自行修正参数并重试。
  - 保持现有 `generate_answer_with_tools()` 对上层的接口不变。
  - 保留 Langfuse callback 和 `session_id` 透传能力。
- Non-Goals:
  - 不修改 prompt 组装与 RAG 检索逻辑。
  - 不修改工具注册与加载协议。
  - 不在本次变更中引入并行工具执行。

## Decisions
- Decision: 使用 `llm.bind_tools(tool_specs)` + 手写 invoke loop
  - Why: 直接拿到 `AIMessage.tool_calls`，可显式决定何时执行工具、何时重试、何时终止。

- Decision: 工具调用按模型返回顺序串行执行
  - Why: 当前链路未提供稳定的并发工具编排与结果合并语义，串行执行更容易保证上下文与调试一致性。

- Decision: 工具错误通过 `ToolMessage(status="error")` 回灌
  - Why: 这是最贴近 tool-calling 协议的反馈方式，模型可在下一轮直接读取错误并修正调用。

- Decision: 区分“工具语义错误”和“模型调用异常”
  - Why: 工具错误适合反馈给模型进行自修复；网络超时、SDK 异常等模型调用异常不适合注入提示词，应走本地有限重试。

- Decision: 保留有界轮数与有界重试
  - Why: 避免模型和工具在异常场景下无限循环，同时兼容当前调用方仅接受字符串返回的约束。

## Execution Model
1. 构造初始消息：`SystemMessage(system_prompt)` + `HumanMessage(user_prompt)`。
2. 若存在工具，则对模型执行 `bind_tools(tool_specs)`；否则直接调用原始 `llm`。
3. 调用 `model.invoke(messages, config=...)`，拿到 `AIMessage`。
4. 若 `AIMessage.tool_calls` 为空，则提取文本内容并返回。
5. 若存在 `tool_calls`，按顺序逐个执行对应工具：
   - 成功：追加 `ToolMessage(status="success")`
   - 失败：追加 `ToolMessage(status="error")`
6. 携带新增消息再次进入下一轮 `invoke`。
7. 超过最大轮数或最大调用重试次数后，以兼容方式返回空字符串。

## Risks / Trade-offs
- 风险: 手写循环后需要自己维护消息类型兼容与终止条件
  - 缓解: 将消息构建、工具执行、错误格式化拆成独立 helper，并补齐单测。
- 风险: `max_rounds` 在新语义下可能不足
  - 缓解: 明确“轮数”定义为一次模型回合，评估并调整默认值。
- 风险: MCP / StructuredTool 返回值形态不统一
  - 缓解: 统一增加工具输出字符串规整函数，所有工具回灌前先转成文本。

## Migration Plan
1. 在 `service/chat/llm_generation.py` 中抽出手写执行循环和 helper。
2. 删除 `create_agent` 依赖，改为 `llm.bind_tools(...)`。
3. 保持 `generate_answer()` 与上层调用方不变。
4. 更新并补充 `test/service/llm_generation_test.py`。
5. 回归 `service/chat/chat.py`、`manus/llm_client.py` 和 `manus/planner.py` 的调用路径。

## Open Questions
- `max_rounds` 默认值是否需要从 `2` 上调，以覆盖“失败修正后再次调用”的场景？
- 当模型返回多个 `tool_calls` 时，是否允许后续引入并行执行优化？
