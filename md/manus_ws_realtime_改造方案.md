# Manus 实时子任务执行改造方案（WebSocket）

## 1. 改造目标
把当前“后端全部执行完再一次性返回”的模式改成“先展示计划，再逐步执行并实时更新”。

目标：
1. 计划拆分后立即展示在页面任务进度区。
2. 子任务按顺序执行，实时更新状态：`pending/active/done/failed`。
3. 每个子任务可查看执行明细：调用工具、请求参数、响应结果、是否成功。
4. 最终答案单独通过事件返回，避免阻塞前端展示过程。
5. 保留现有同步接口作为兜底链路。

## 2. 通信方案选择
采用 WebSocket（已确认）。

选择理由：
1. 低延迟、长连接，更适合高频状态事件推送。
2. 支持双向通信，后续可扩展取消、重试、暂停等控制指令。
3. 与当前工程已有 WS 基础能力兼容，可复用现有连接管理思路。

## 3. 后端改造点
1. 新增实时运行 WS 路由（建议：`/api/ws/manus-run`）。
2. `manus/cycle.py` 增加统一 `event_sink`，在关键阶段抛出事件。
3. `manus/planner.py` 规划完成后输出 `plan.created`（全量步骤快照）。
4. `manus/executor.py` 执行工具前后输出 `tool.request/tool.response`。
5. LLM 调用后输出步骤级状态事件：`step.started/step.updated`。
6. 执行结束输出 `assistant.final` 与 `run.completed`（或 `run.error`）。

## 4. 前端改造点
1. 发送任务后立刻渲染用户消息，并显示“思考中...”动画。
2. 接收 `plan.created` 后立即渲染任务进度区，不等待最终回答。
3. 任务进度内展示：
   - 当前任务状态（进行中/已完成/失败）
   - 步骤列表（可折叠）
   - 每一步工具调用请求/响应明细（可折叠）
4. 仅在 `assistant.final` 事件到达时渲染最终回答气泡。

## 5. 事件协议

### 5.1 客户端首包
```json
{
  "type": "run.start",
  "session_id": "uuid",
  "user_id": 19950617,
  "messages": [
    {
      "role": "user",
      "content": "帮我规划从南京出发到杭州的行程"
    }
  ]
}
```

### 5.2 通用事件信封
```json
{
  "type": "step.updated",
  "run_id": "uuid",
  "session_id": "uuid",
  "seq": 12,
  "ts": "2026-02-24T10:00:00Z",
  "payload": {}
}
```

字段定义：
1. `type`: 事件类型
2. `run_id`: 单次执行唯一标识
3. `session_id`: 会话 ID
4. `seq`: 递增序号，前端用于乱序保护
5. `ts`: 事件时间
6. `payload`: 业务数据

### 5.3 服务端事件类型
1. `run.accepted`
2. `plan.created`
3. `step.started`
4. `tool.request`
5. `tool.response`
6. `step.updated`
7. `assistant.final`
8. `run.completed`
9. `run.error`

## 6. 关键 payload 示例

### 6.1 plan.created
```json
{
  "goal": "规划南京到杭州行程",
  "steps": [
    {
      "step_id": "s1",
      "objective": "查询南京到杭州高铁信息",
      "completion_criteria": "产出班次、时长、价格信息",
      "tool_name": "web_search",
      "tool_args": {
        "q": "南京 杭州 高铁 时刻 票价"
      },
      "status": "pending"
    }
  ]
}
```

### 6.2 step.started
```json
{
  "step_id": "s1",
  "status": "active"
}
```

### 6.3 tool.request
```json
{
  "step_id": "s1",
  "tool_name": "web_search",
  "request": {
    "q": "南京 杭州 高铁 时刻 票价"
  }
}
```

### 6.4 tool.response
```json
{
  "step_id": "s1",
  "tool_name": "web_search",
  "success": true,
  "duration_ms": 236,
  "response": {
    "items": []
  }
}
```

### 6.5 step.updated
```json
{
  "step_id": "s1",
  "status": "done",
  "result_summary": "已获得 3 条高铁备选班次",
  "error": null
}
```

### 6.6 assistant.final
```json
{
  "text": "这是整合后的最终答案"
}
```

## 7. 执行时序
```mermaid
sequenceDiagram
participant FE as Frontend
participant WS as WS /api/ws/manus-run
participant CYCLE as ManusCycle
participant EXEC as Executor

FE->>WS: run.start
WS-->>FE: run.accepted
CYCLE-->>FE: plan.created
loop 每个步骤
  CYCLE-->>FE: step.started
  EXEC-->>FE: tool.request
  EXEC-->>FE: tool.response
  CYCLE-->>FE: step.updated
end
CYCLE-->>FE: assistant.final
CYCLE-->>FE: run.completed
```

## 8. 分期落地

### Phase 1（MVP）
1. 打通 WS 通道。
2. 支持 `plan.created/step.started/step.updated/assistant.final/run.completed`。
3. 前端可看到计划与步骤状态实时变化。

### Phase 2
1. 增加 `tool.request/tool.response`。
2. 步骤详情支持查看工具请求/响应明细。

### Phase 3
1. 增加 `run.cancel`、`run.retry_step` 控制事件。
2. 增加断线重连与 `seq` 补齐能力。
3. 增加执行轨迹持久化与历史回放能力。

## 9. 验收标准
1. 用户发送任务后，计划应在 500ms 内出现在页面任务进度区。
2. 每个步骤状态随执行实时变化，不依赖最终答案返回。
3. 每步可查看工具调用 `tool_name/request/response/success`。
4. 最终答案与步骤轨迹可对齐回溯。
5. WS 失败时可回退同步链路，不影响基本可用性。
