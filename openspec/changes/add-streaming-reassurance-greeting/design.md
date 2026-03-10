## Context
当前 WS 链路只有 `assistant.final` 会真正生成 assistant 消息，前端在此之前仅显示思考动画。新需求要求在任务被接收后立即给用户一段“已收到并开始处理”的安抚性反馈，而且需要流式展示。

## Goals
- 在 `run.accepted` 之后尽快发出用户可感知的 assistant 文案
- 文案可根据用户最新输入做轻量润色
- 不破坏现有 reducer、事件回放和最终回答收口

## Non-Goals
- 不把整段正式回答改造成 token 级流式输出
- 不修改 HTTP `/api/chat` 为流式接口
- 不改变现有 `assistant.final` 作为正式回答收口事件的语义

## Design
### Event shape
- 新增非 canonical 的透传事件 `assistant.partial`
- 载荷包含：
  - `stage`: 固定为 `greeting`
  - `delta`: 本次新增文本
  - `done`: 是否完成当前 greeting 流

### Event ordering
1. `run.accepted`
2. `assistant.partial` 若干条，逐步组成 greeting
3. 现有 `plan.created` / `step.*` / `tool.*` / `assistant.final` / `run.completed`

### Greeting generation
- 从最新一条 user 消息抽取原始文本
- 先走小模型润色，限制输出为一句简短安抚性反馈
- 小模型失败或未配置时，回退到稳定模板，例如“已收到您的需求，正在为您整理并开始处理。”

### Frontend rendering
- 前端收到 `assistant.partial` 且 `stage=greeting` 时，创建或更新“当前流式 assistant 气泡”
- 收到 `done=true` 后停止该气泡的增量更新
- 收到 `assistant.final` 时，保留 greeting 气泡，并把正式回答作为新的 assistant 消息追加
