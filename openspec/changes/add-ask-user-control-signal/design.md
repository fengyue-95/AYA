## 背景
Manus 已经具备一套补充信息状态模型：
- 编排状态里有 `awaiting_slots` 和 `clarification_questions`
- websocket / event reducer 已经理解 `clarification.requested`
- 当前 run 以 `needs_user_input` 结束后，后续用户输入已经会以 supplement 方式并回原始目标继续执行

当前缺少的是一个对模型可见的控制动作：当当前工具和可替代工具都无法在没有人工补充的前提下继续时，模型可以明确地进入这条已有路径。

## 目标 / 非目标
- 目标：
  - 让 LLM 可以显式选择 `ask-user` 作为控制动作
  - 让工具 / 方法 hook 能以结构化反馈表达“需要用户补充信息”，而不是只返回不透明错误
  - 基于原有 `needs_user_input` 语义保持唯一的人机补充状态路径
  - 保持续跑连续性，使用户下一条回复被视为中断目标的 supplement
- 非目标：
  - 不在单次工具调用内部实现同步阻塞式用户交互
  - 不新增第二套暂停协议或第二套 clarification payload 结构
  - 不要求前端增加超出现有 clarification 事件之外的专用业务逻辑

## 决策
- 决策：将 `ask-user` 建模成 tool catalog 中的本地工具，但运行时按控制信号而不是普通副作用工具执行
  - 原因：LLM 需要一个可选择动作，但运行时不能在同一调用栈里同步等待用户输入

- 决策：`ask-user` 的参数保持完全结构化
  - 必填字段：
    - `reason`
    - `missing_slots`
    - `questions`
  - 可选字段：
    - `resume_goal`
    - `context_note`
  - 原因：后续状态写入、事件发射、去重和续跑逻辑都不应该依赖解析自由文本

- 决策：hook 失败先通过 observation 元数据表达中断意图，而不是直接篡改编排状态
  - 原因：这样 LLM 仍然保留一次决策机会，可以在“换工具重试”和“调用 ask-user”之间做选择

- 决策：拦截 `ask-user` 时写入与现有 clarification 路径相同的编排字段，并尽量复用同一 helper / 同一路径
  - 写入：
    - `state.status = NEEDS_USER_INPUT`
    - `state.awaiting_slots`
    - `state.clarification_questions`
    - `state.failure_reason`
  - 发射：
    - `clarification.requested`
  - 原因：一条状态机路径更容易续跑、调试和测试，也能避免旧 HITL 流程和新流程逐渐漂移

- 决策：`ask-user` 的 payload 同时要生成当前 run 内可直接展示给用户的追问句
  - 原因：前端需要在 run 结束为 `NEEDS_USER_INPUT` 之前拿到一个具体追问文本

## 风险 / 取舍
- 风险：LLM 可能过度使用 `ask-user`，而不是先尝试其他工具
  - 缓解：prompt 契约里应优先要求模型在 hook 反馈标记 `can_retry_with_other_tool=true` 时先尝试重试或换工具

- 风险：tool hook 可能把普通的参数构造错误误判成用户信息缺失
  - 缓解：在 hook 反馈里明确区分 `invalid_method_usage` 与 `missing_user_input`，只有后者才标记 `interrupt_type=needs_user_input`

- 风险：旧 clarifier 路径与新 ask-user 路径出现重复实现
  - 缓解：两条路径通过同一个 helper 或同一个 payload builder 收敛，而不是分别维护两套实现

## 迁移计划
1. 增加 `ask-user` 工具契约和执行拦截，但不移除现有 clarification 处理
2. 扩展 hook observation，使其能够表达中断提示
3. 更新白盒执行逻辑，让 LLM 在接收到工具侧中断提示后可选择 `ask-user`
4. 让 `ask-user` 调用已有的 clarification 状态 / payload 路径，而不是新建协议
5. 保持现有 resume 和 websocket 语义不变，仅在问题来源为 `ask-user` 时复用它提供的追问内容

## 未决问题
- `ask-user` 是否必须至少包含一条 `required=true` 的问题，还是允许只携带信息型追问？
- planner 生成的 clarifier 步骤，与 LLM 主动触发的 `ask-user`，最终是否要收敛成同一个内部 helper，还是保留两个入口但共享一套 payload schema？
