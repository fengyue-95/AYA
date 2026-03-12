## 1. 实施
- [x] 1.1 定义 `ask-user` 本地控制工具契约，并将其暴露到 Manus / tool catalog 中。
- [x] 1.2 扩展 hook 失败反馈与 observation 结构，增加面向 `needs_user_input` 的中断提示。
- [x] 1.3 在 Manus 单步执行中拦截 `ask-user`，并通过现有 `needs_user_input` 状态迁移 helper 收敛，而不是引入新协议。
- [x] 1.4 复用当前 websocket / state payload 流程，让 `clarification.requested` 与 `run.error(code=NEEDS_USER_INPUT)` 承载 ask-user 的追问内容，而不新增事件类型。
- [x] 1.5 补充回归测试，覆盖 hook 中断提示、ask-user 拦截、clarification 事件发射，以及用户补充后的续跑行为。
