# 变更：新增 Ask-User 控制信号并复用现有补充信息链路

## 为什么
当前 Manus 执行链路已经具备 `needs_user_input` 的补充信息方案，包括编排状态、WebSocket 事件以及用户补充后的续跑语义。现在缺失的是一个可被 LLM 显式选择的入口：当当前工具链无法在没有人工补充的情况下安全继续时，模型能够主动进入这条已有路径。

这次变更应当扩展原有 `needs_user_input` 方案，而不是再新建一套并行的 HITL 协议。运行时需要的是新的状态生产者，而不是第二套状态、事件或前端处理规则。

## 变更内容
- 增加一个可被 LLM 选择的 `ask-user` 控制型工具契约。
- 扩展工具 hook 的失败反馈与 observation 结构，使后续 LLM 轮次可以区分“重试工具”和“需要用户补充信息”。
- 在 Manus 单步执行中拦截 `ask-user`，并将其路由到现有的 `needs_user_input` 澄清路径，而不是按普通工具执行。
- 复用现有的 `awaiting_slots`、`clarification_questions`、`clarification.requested`、`run.error(code=NEEDS_USER_INPUT)` 以及 supplement 续跑行为，作为唯一的人机补充状态模型。
- 抽取或复用共享的运行时 helper，让旧的 clarification 逻辑与新的 `ask-user` 逻辑收敛到同一套 payload / 状态迁移实现。

## 影响范围
- 受影响 spec：`agent-execution`、`manus-orchestration`
- 受影响代码：
  - `manus/llm_client.py`
  - `manus/contracts.py`
  - `manus/cycle.py`
  - `manus/tool_method_hooks.py`
  - `manus/tool/hook/base.py`
  - `service/common/tool_loader.py`
  - `service/common/langchain_tool_loader.py`
  - `api/manus_ws.py`
  - `service/chat/chat.py`
  - `service/chat/turn_goal.py`
  - `test/manus/*`
  - `test/api/manus_ws_test.py`
