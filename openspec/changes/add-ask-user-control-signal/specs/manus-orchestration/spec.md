## ADDED Requirements

### Requirement: Ask-User 调用必须将 Run 切换到 Needs-User-Input 状态
编排运行时 SHALL 把 `ask-user` 视为控制信号而不是普通副作用工具调用，并且 SHALL 将它路由到现有的 `needs_user_input` 澄清状态路径。

#### Scenario: ask-user 在步骤执行中被拦截
- **GIVEN** 当前 Manus 步骤返回了一个结构化的 `ask-user` tool call
- **WHEN** 运行时执行这个 decision
- **THEN** 它不得调用任何外部工具实现
- **AND** 它必须把 cycle status 设置为 `needs_user_input`
- **AND** 它必须持久化 `awaiting_slots`、`clarification_questions` 以及用户可见的追问原因 / 问句
- **AND** 它不得引入第二套 HITL 状态模型或另一种 clarification payload schema

### Requirement: Ask-User 状态必须复用现有 Clarification 事件流
运行时 SHALL 发射与现有 clarification 路径相同的事件及 payload 结构。

#### Scenario: ask-user 触发 clarification 事件
- **WHEN** `ask-user` 被拦截
- **THEN** 运行时必须发射 `clarification.requested`
- **AND** payload 必须包含 `needs_input`、`reason`、`missing_slots` 和 `questions`
- **AND** websocket 消费方必须能够在不增加新事件类型的前提下渲染追问内容

### Requirement: 用户补充信息后必须基于 Ask-User 中断目标继续续跑
chat / orchestration 的恢复路径 SHALL 把 `ask-user` 之后用户发来的下一条回复视为被中断目标的 supplement，除非运行时明确将其判定为新意图。

#### Scenario: 用户回答澄清问题
- **GIVEN** 上一个 run 以 `needs_user_input` 结束，并且已经存储了 `awaiting_slots`
- **WHEN** 用户在同一 session 中发送了所请求的缺失信息
- **THEN** 下一次运行必须把该输入合并回被中断的目标 / 上下文
- **AND** LLM 必须接收到包含原始 base goal 和补充后上下文的恢复态
