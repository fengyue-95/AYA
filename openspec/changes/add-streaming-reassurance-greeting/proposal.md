# Change: Add Streaming Reassurance Greeting

## Why
当前用户发送问题后，前端主要展示“思考中”和后续任务计划，缺少一段立即可见的安抚性反馈。对于较长任务，这会让首屏显得生硬，也无法表达“系统已经理解并开始处理需求”。

## What Changes
- 在 WebSocket `run.start` 被接收后，先输出一段面向用户的安抚性 assistant 文案，并以流式事件逐步推送到前端。
- 该安抚文案优先使用小模型基于用户最新问题做简短润色；若小模型不可用或失败，则回退到稳定模板。
- 前端将这段流式文案渲染为首条 assistant 气泡，并在后续 `assistant.final` 到达时保留该气泡，再追加正式回答。

## Impact
- Affected specs: `assistant-streaming-feedback`
- Affected code: `api/manus_ws.py`, `service/chat/llm_generation.py`, `frontend/src/App.logic.ts`, `test/api/manus_ws_test.py`, `test/llm/frontend_answer_summarizer_test.py`
