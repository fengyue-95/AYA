## ADDED Requirements

### Requirement: Agent Runtime 必须暴露可选择的 Ask-User 控制工具
系统 SHALL 在运行时 tool catalog 中暴露 `ask-user` 工具，使 LLM 能在需要人工澄清时显式请求用户补充，而不是继续猜测或返回泛化失败。

#### Scenario: 模型在需要澄清后选择 ask-user
- **GIVEN** 一个 Manus 步骤正在通过白盒 step decision 执行
- **WHEN** 模型判断在没有用户澄清的情况下不存在安全可继续的工具动作
- **THEN** 它必须能够产出结构化的 `ask-user` tool call
- **AND** 该 tool call 参数必须包含 `reason`、`missing_slots` 和 `questions`

### Requirement: 工具中断提示必须对后续 LLM 轮次可见
系统 SHALL 把 hook 检测到的“需要用户补充信息”条件转换成结构化 observation，使下一轮模型能区分人工澄清与普通可重试工具错误。

#### Scenario: Hook 检测到缺少用户输入
- **GIVEN** 一个 tool method hook 判断当前用户输入不足，导致必要数据缺失
- **WHEN** 该 hook 返回失败结果
- **THEN** 运行时必须追加一条带有 `interrupt_type="needs_user_input"` 的 observation
- **AND** 该 observation 必须包含 `missing_slots`、`questions` 和简明 `reason`

#### Scenario: Hook 检测到方法调用错误而不是用户信息缺失
- **GIVEN** 一个 tool method hook 判断当前 tool call 构造错误，但缺失数据暂时不应向用户追问
- **WHEN** 该 hook 返回失败结果
- **THEN** 运行时不得把该 observation 标记为 `interrupt_type="needs_user_input"`
- **AND** 下一轮模型仍然必须能够选择重试或切换工具
