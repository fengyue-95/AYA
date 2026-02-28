已看完这个文档和关联页，核心结论如下：

1. `ag_ui.core` 是一个“强类型 + 事件流”协议层，核心是把 Agent 与前端通信标准化为事件。
2. Python 侧核心输入是 `RunAgentInput(thread_id, run_id, state, messages, tools, context, ...)`。
3. 事件分组很清晰：
- 生命周期：`RUN_STARTED / RUN_FINISHED / RUN_ERROR / STEP_STARTED / STEP_FINISHED`
- 文本流：`TEXT_MESSAGE_START / CONTENT / END`
- 工具调用：`TOOL_CALL_START / ARGS / END / RESULT`
- 状态同步：`STATE_SNAPSHOT / STATE_DELTA / MESSAGES_SNAPSHOT / ACTIVITY_SNAPSHOT / ACTIVITY_DELTA`
- 推理相关：`REASONING_*`（包含 start/content/end/chunk/encrypted）
- 扩展：`RAW / CUSTOM`
4. `BaseEvent` 公共字段是 `type / timestamp / raw_event`，适合做统一日志、回放、兼容层。
5. 这套协议和你当前系统很契合：你现有 `plan/step/tool/assistant/run` 事件可以映射到 AG-UI 标准事件族，减少前后端私有协议成本。

我下一步可以直接给你一份“当前事件 -> AG-UI 事件”的逐字段映射表（包含迁移优先级）。

下面是你要的“**当前事件 -> AG-UI 事件**”逐字段映射（含迁移优先级）。

基准参考：  
- [AG-UI Python Core Overview](https://docs.ag-ui.com/sdk/python/core/overview)  
- [AG-UI Python Core Events](https://docs.ag-ui.com/sdk/python/core/events)  
- [AG-UI Python Core Types](https://docs.ag-ui.com/sdk/python/core/types)

---

**一、通用封套字段映射（所有事件）**

| 当前字段 | AG-UI 对应 | 规则 | 优先级 |
|---|---|---|---|
| `type` | `type` | 事件名映射（见下表） | P0 |
| `ts` | `timestamp` | ISO 时间转 unix ms（或秒，按你 SDK 约定） | P0 |
| `run_id` | `run_id` | 直接透传 | P0 |
| `session_id` | `thread_id` | `thread_id = session_id` | P0 |
| `seq` | `raw_event.seq` 或 `CustomEvent.value.seq` | AG-UI无标准`seq`，保存在扩展字段 | P1 |
| `payload` | 各事件业务字段 | 按事件类型拆解 | P0 |

---

**二、事件级逐字段映射**

| 当前事件 | AG-UI 目标事件 | 字段映射（当前 -> AG-UI） | 备注 | 优先级 |
|---|---|---|---|---|
| `run.accepted` | `RUN_STARTED` | `run_id->run_id`, `session_id->thread_id`, `messages/user_id/force_new_intent -> input(RunAgentInput)` | 现在是“accepted”，AG-UI语义更标准是 started | P0 |
| `plan.created` | `ACTIVITY_SNAPSHOT` | `run_id -> message_id(如 plan:{run_id})`, `activity_type="PLAN"`, `payload整体 -> content`, `replace=true` | 这是你任务面板主数据 | P0 |
| `step.started` | `STEP_STARTED` + `ACTIVITY_DELTA` | `payload.step_id -> step_name`; 同时对 PLAN activity 打 patch：该 step `status=active` | `STEP_STARTED`字段少，详细状态放 activity patch | P0 |
| `tool.request` | `TOOL_CALL_START` + `TOOL_CALL_ARGS` | `payload.call_id->tool_call_id`, `payload.tool_name->tool_call_name`, `parent_message_id=plan:{run_id}`；`payload.request -> delta(JSON字符串)` | `instruction/tool_args`建议整体 JSON 串到 `delta` | P0 |
| `tool.response` | `TOOL_CALL_END` + `TOOL_CALL_RESULT` | `payload.call_id->tool_call_id`; `message_id=plan:{run_id}`; `payload.response -> content(JSON字符串)`; 可带`role="tool"` | 结果建议原样 JSON，不丢字段 | P0 |
| `step.updated` | `STEP_FINISHED` + `ACTIVITY_DELTA` | `payload.step_id->step_name`; patch step 的 `status/result_summary/error` | `STEP_FINISHED`仅表示结束，成功失败看 activity content | P0 |
| `replan.applied` | `ACTIVITY_DELTA` | `payload.replaced_step_id/new_step_ids/reason/round_index -> patch` | 直接打到 PLAN 的 `replan_history`/steps | P1 |
| `clarification.requested` | `ACTIVITY_SNAPSHOT`(activity_type=`CLARIFICATION`) 或 `CUSTOM` | `message_id=clarify:{run_id}`, `content=payload` | AG-UI无“需补信息”专用事件，activity最合适 | P1 |
| `assistant.final` | `TEXT_MESSAGE_START` + `TEXT_MESSAGE_CONTENT` + `TEXT_MESSAGE_END` | `message_id=assistant:{run_id}:{n}`, `role="assistant"`, `payload.text->delta` | 若后续流式输出，可多次 CONTENT | P0 |
| `run.completed` | `RUN_FINISHED` | `run_id->run_id`, `session_id->thread_id`, `payload -> result` | `status/completed_steps/total_steps`放 `result` | P0 |
| `run.error` | `RUN_ERROR` | `payload.message->message`, `payload.code->code` | `CANCELLED`也走 RUN_ERROR（或你可自定义） | P0 |
| `run.replayed` | `CUSTOM`(name=`run.replayed`) | `payload.count/source/seq -> value` | 回放控制事件，非业务核心 | P2 |

---

**三、你项目里建议的迁移优先级（落地顺序）**

1. **P0（先做，保证可跑）**  
`RUN_STARTED`、`ACTIVITY_SNAPSHOT(PLAN)`、`STEP_STARTED`、`TOOL_CALL_START/ARGS/END/RESULT`、`STEP_FINISHED`、`TEXT_MESSAGE_*`、`RUN_FINISHED`、`RUN_ERROR`

2. **P1（体验增强）**  
`ACTIVITY_DELTA`（step/replan增量刷新）、`CLARIFICATION`活动流、`seq`保留到扩展字段

3. **P2（高级能力）**  
`run.replayed`标准化、`STATE_SNAPSHOT/STATE_DELTA`全状态同步、`REASONING_*`（把 `assistant_thinking` 正式纳入 reasoning 事件）

---

**四、关键设计约定（避免后续歧义）**

| 约定项 | 建议值 |
|---|---|
| `thread_id` | 用现有 `session_id` |
| `message_id`（assistant文本） | `assistant:{run_id}:{idx}` |
| `message_id`（PLAN activity） | `plan:{run_id}`（固定） |
| `tool_call_id` | 直接用现有 `call_id` |
| tool args/result 编码 | 一律 `JSON.stringify` 到 `delta/content` |
| 非标准字段（`seq`等） | 放 `raw_event` 或 `CustomEvent.value` |




下面给你一版可直接落地的“事件转换器契约”（后端 Python）：

**1) 输入契约（你当前 envelope）**
```python
class LegacyEnvelope(TypedDict):
    type: str
    run_id: str
    session_id: str
    seq: int
    ts: str
    payload: dict[str, Any]
```

**2) 输出契约（AG-UI 事件列表）**
```python
class AgUiEvent(TypedDict, total=False):
    type: str
    timestamp: int
    run_id: str
    thread_id: str
    message_id: str
    parent_message_id: str
    role: str
    step_name: str
    tool_call_id: str
    tool_call_name: str
    delta: str
    content: str
    code: str
    message: str
    raw_event: dict[str, Any]
```

**3) 转换器接口**
```python
def convert_legacy_to_agui(
    envelope: LegacyEnvelope,
    *,
    id_factory: "IdFactory",
) -> list[AgUiEvent]:
    """1 个 legacy 事件 => 1..N 个 AG-UI 事件"""
```

**4) 事件映射规则（核心）**
- `run.accepted` -> `RUN_STARTED`
- `plan.created` -> `ACTIVITY_SNAPSHOT`（`message_id=plan:{run_id}`）
- `step.started` -> `STEP_STARTED` + `ACTIVITY_DELTA`
- `tool.request` -> `TOOL_CALL_START` + `TOOL_CALL_ARGS`
- `tool.response` -> `TOOL_CALL_RESULT` + `TOOL_CALL_END`
- `step.updated` -> `STEP_FINISHED` + `ACTIVITY_DELTA`
- `assistant.final` -> `TEXT_MESSAGE_START` + `TEXT_MESSAGE_CONTENT` + `TEXT_MESSAGE_END`
- `run.completed` -> `RUN_FINISHED`
- `run.error` -> `RUN_ERROR`
- `replan.applied`/`clarification.requested`/`run.replayed` -> `CUSTOM`（或 `ACTIVITY_DELTA`）

**5) ID 约定**
- `thread_id = session_id`
- `plan_message_id = f"plan:{run_id}"`
- `assistant_message_id = f"assistant:{run_id}:{seq}"`
- `tool_call_id = legacy.payload.call_id`（缺失时 fallback 生成）

**6) 错误与兜底**
- 未识别事件：输出 1 条 `CUSTOM`，`raw_event` 保留原始 envelope
- 任意字段缺失：不抛异常，尽量降级输出 `CUSTOM`
- `seq` 放到 `raw_event["seq"]`，用于重放对齐

**7) 最小验收用例**
1. 输入 `tool.request`，输出必须包含 `TOOL_CALL_START/ARGS` 且 `tool_call_id` 一致  
2. 输入 `assistant.final`，输出必须是 `TEXT_MESSAGE_*` 三段  
3. 输入 `run.error(code=CANCELLED)`，输出 `RUN_ERROR` 且 `code=CANCELLED`  
4. 未知事件能稳定输出 `CUSTOM`，且 `raw_event` 不丢字段

如果你同意，我下一步直接按这个契约在后端加一个 `api/agui_adapter.py` 并接入现有 `ws/manus-run` 出口。