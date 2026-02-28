是的，当前事件/状态是分散的，建议做“统一事件内核 + 多层状态机 + 投影”的治理。下面是可落地设计（先方案，不写代码）。

**现状判断**

1. 状态分散在 4 处：`ManusCycle(CycleState)`、`manus_ws(RunRecord)`、前端 `App.vue` 本地状态、Redis `runtime/state/history`。
2. 事件语义不完全统一：有业务事件、传输事件、UI 事件混用，终态收口逻辑在 WS 层，导致“谁负责最终状态”不够单一。
3. 时间流不统一：有 `seq`、`round_index`、`created_at/updated_at`、前端本地时序，缺少统一逻辑时钟。

**目标**

1. 单一事实来源：所有状态都由“事件 + reducer”推导，不再散落手改。
2. 单一时序：统一 `seq`（逻辑时钟）+ `ts`（物理时间）。
3. 单一终态：`RUN_FINISHED`/`RUN_ERROR` 只允许一次，且必须在 `assistant.final` 之后（如有最终文本）。
4. 可回放：断线重连只按 `seq` 回放事件，不依赖前端猜状态。

**核心架构（建议）**

1. `Event Canonical Layer`（标准事件层）  
   把现有事件先转成统一事件模型，再做状态推进。
2. `State Machine Layer`（状态机层）  
   分 3 台状态机：`RunFSM`、`StepFSM`、`TurnFSM`。
3. `Projection Layer`（投影层）  
   同一事件流投影到 UI、Redis、DB、观测系统。
4. `Adapter Layer`（适配层）  
   现有 `cycle/executor/ws` 继续发旧事件，但必须先过 canonical adapter。

```mermaid
flowchart LR
    A["Legacy Emitters<br/>cycle/executor/ws"] --> B["Canonical Event Adapter"]
    B --> C["Event Bus (in-proc + Redis persist)"]
    C --> D["Reducer: RunFSM/StepFSM/TurnFSM"]
    D --> E["State Store (snapshot)"]
    C --> F["UI Projection"]
    C --> G["Redis Projection"]
    C --> H["DB Projection"]
    C --> I["Observability Projection"]
```

**统一事件模型（最小字段）**

1. `event_id`：唯一ID（幂等去重）
2. `type`：标准事件名（建议向 AG-UI 靠齐）
3. `run_id`、`thread_id(session_id)`、`turn_id`
4. `seq`：严格递增逻辑序号（同 run 内）
5. `ts`：事件时间戳
6. `source`：`cycle/executor/ws/frontend`
7. `payload`：业务数据
8. `causation_id`、`correlation_id`：链路追踪

**状态机设计**

1. `RunFSM`  
   `INIT -> ACCEPTED -> PLANNING -> RUNNING -> WAITING_USER -> COMPLETED/FAILED/ABORTED`
2. `StepFSM`  
   `PENDING -> ACTIVE -> DONE`  
   `ACTIVE -> FAILED -> PENDING`（retry/fallback/replan）  
   `PENDING/ACTIVE -> SKIPPED`（策略跳过）
3. `TurnFSM`（多轮语义）  
   `NEW_INTENT | SUPPLEMENT_INCREMENTAL | SUPPLEMENT_FULL_REPLAN`  
   `FAILED/ABORTED` 后下一轮默认回 `NEW_INTENT`，除非显式继续。

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> ACCEPTED: run.accepted
    ACCEPTED --> PLANNING: plan.created
    PLANNING --> RUNNING: step.started
    RUNNING --> WAITING_USER: clarification.requested
    RUNNING --> COMPLETED: run.completed
    RUNNING --> FAILED: run.error(!CANCELLED)
    RUNNING --> ABORTED: run.error(CANCELLED)
    WAITING_USER --> RUNNING: user.supplement.accepted
    WAITING_USER --> ABORTED: run.cancel
```

**事件到状态的唯一规则**

1. 只允许 reducer 改状态，业务代码不能直接写 `status`。
2. `plan.created` 只能创建/替换计划快照，不能直接“完成步骤”。
3. `tool.request/response` 只影响调用轨迹，不直接改 `step.status`。
4. `step.updated` 才能改变步骤状态。
5. `run.completed/run.error` 才能改变任务终态（且一次性）。

**数据流（你关心的“数据怎么走”）**

1. 生产：`cycle/executor/ws` 发事件
2. 标准化：adapter 映射为 canonical event（兼容 AG-UI）
3. 持久化：写 Redis event store（按 `run_id + seq`）
4. 归约：reducer 更新内存/快照状态
5. 投影：

- UI 投影：任务进度、步骤详情、工具请求响应
- Redis 投影：`history/runtime/state`
- DB 投影：`chat_messages/chat_sessions`
- 观测投影：Langfuse/日志

**迁移顺序（低风险）**

1. P0：只加 canonical adapter，不改现有业务逻辑。
2. P1：引入 `RunFSM + StepFSM reducer`，现有写状态改为“发事件”。
3. P2：前端只消费 canonical 事件，去掉本地猜测状态。
4. P3：统一投影写入（Redis/DB），移除散落状态更新代码。
5. P4：完成 AG-UI 标准事件落地，保留 legacy 兼容窗口。

**关键收益**

1. 终态一致性提升（不会多处互相覆盖）
2. 重连回放稳定（按 `seq` 精准补齐）
3. 多轮对话判定更可控（TurnFSM 明确）
4. 排障清晰（事件即审计日志）

如果你同意，我下一步给你一份“`RunFSM/StepFSM` 事件-转移表（逐事件、逐字段、逐守卫条件）”作为实现蓝图。


下面给你“可直接实现”的状态机蓝图：`RunFSM + StepFSM + TurnFSM` 的**事件-转移表**（含守卫条件和副作用）。

**1) Canonical 事件集合（先定标准名）**
1. `RUN_ACCEPTED`
2. `PLAN_CREATED`
3. `STEP_STARTED`
4. `TOOL_REQUESTED`
5. `TOOL_RESPONDED`
6. `STEP_UPDATED`
7. `REPLAN_APPLIED`
8. `CLARIFICATION_REQUESTED`
9. `ASSISTANT_FINAL`
10. `RUN_COMPLETED`
11. `RUN_FAILED`
12. `RUN_CANCELLED`
13. `RUN_REPLAYED`
14. `USER_SUPPLEMENT_RECEIVED`
15. `USER_NEW_INTENT_RECEIVED`

**2) RunFSM（任务级）**
状态集合：`INIT / ACCEPTED / PLANNING / RUNNING / WAITING_USER / COMPLETED / FAILED / ABORTED`

| 当前状态 | 事件 | 守卫条件 | 副作用 | 下一状态 |
|---|---|---|---|---|
| INIT | RUN_ACCEPTED | run_id有效 | 初始化 run snapshot | ACCEPTED |
| ACCEPTED | PLAN_CREATED | steps 非空 | 写入计划快照、清空step索引缓存 | PLANNING |
| ACCEPTED | PLAN_CREATED | steps 为空 | 记录失败原因 `EMPTY_PLAN` | FAILED |
| PLANNING | STEP_STARTED | step_id存在 | 标记当前步骤 active | RUNNING |
| RUNNING | STEP_STARTED | step_id存在 | 切换 current_step_id | RUNNING |
| RUNNING | CLARIFICATION_REQUESTED | questions 非空 | 写 awaiting_slots/questions | WAITING_USER |
| WAITING_USER | USER_SUPPLEMENT_RECEIVED | 命中 awaiting_slots | 回填 slots，清空已满足问题 | RUNNING |
| WAITING_USER | USER_NEW_INTENT_RECEIVED | 总是 | 开新 turn，重置 plan 上下文 | ACCEPTED |
| RUNNING | RUN_COMPLETED | 终态未发出 | 锁定完成态、写 completed_steps | COMPLETED |
| RUNNING | RUN_FAILED | 终态未发出 | 锁定失败态、写 failure_reason | FAILED |
| RUNNING | RUN_CANCELLED | 终态未发出 | 锁定中止态 | ABORTED |
| WAITING_USER | RUN_CANCELLED | 终态未发出 | 锁定中止态 | ABORTED |
| COMPLETED/FAILED/ABORTED | 任意非 replay 事件 | 拒绝 | 仅审计，不改状态 | 原状态 |
| 任意 | RUN_REPLAYED | seq连续 | 只做回放标记 | 原状态 |

**3) StepFSM（步骤级，按 step_id 独立）**
状态集合：`PENDING / ACTIVE / DONE / FAILED / SKIPPED`

| 当前状态 | 事件 | 守卫条件 | 副作用 | 下一状态 |
|---|---|---|---|---|
| PENDING | STEP_STARTED | step存在 | `started_at` | ACTIVE |
| ACTIVE | TOOL_REQUESTED | call_id新 | 追加 call(request) | ACTIVE |
| ACTIVE | TOOL_RESPONDED | call_id已存在或可回补 | 补齐 call(response) | ACTIVE |
| ACTIVE | STEP_UPDATED(status=done) | evaluator.passed=true | 写 result_summary | DONE |
| ACTIVE | STEP_UPDATED(status=failed) | evaluator.passed=false | 写 last_error | FAILED |
| FAILED | STEP_UPDATED(status=pending) | strategy in retry/fallback/replan | retry/fallback计数+1 | PENDING |
| FAILED | REPLAN_APPLIED | replaced_step_id=当前step | 当前step重置为父复核或替换 | PENDING |
| 任意 | STEP_UPDATED(status=skipped) | 策略跳过 | 写 skip_reason | SKIPPED |
| DONE/SKIPPED | 任意执行事件 | 默认拒绝 | 审计 | 原状态 |

**4) TurnFSM（多轮意图级）**
状态集合：`NEW_INTENT / SUPPLEMENT_INCREMENTAL / SUPPLEMENT_FULL_REPLAN`

| 当前状态 | 事件 | 守卫条件 | 副作用 | 下一状态 |
|---|---|---|---|---|
| 任意 | USER_NEW_INTENT_RECEIVED | 分类器判定新任务 | 新建 orchestration_goal | NEW_INTENT |
| COMPLETED 上下文 | USER_SUPPLEMENT_RECEIVED | 分类器=增量补充 | 以 base_goal + supplement 增量执行 | SUPPLEMENT_INCREMENTAL |
| COMPLETED 上下文 | USER_SUPPLEMENT_RECEIVED | 分类器=全量重排 | 以 base_goal 重建 plan | SUPPLEMENT_FULL_REPLAN |
| FAILED/ABORTED 上下文 | USER_SUPPLEMENT_RECEIVED | 默认 | 防误判：强制新任务 | NEW_INTENT |

**5) Reducer 执行顺序（强约束）**
1. 先做 `seq` 校验：`event.seq == last_seq + 1`，否则进入重放/补偿队列。  
2. 再做 RunFSM 转移。  
3. 若事件含 `step_id`，再做 StepFSM 转移。  
4. 写投影：UI、Redis、DB（只读状态机输出，不直接改原状态）。  
5. 更新 `last_seq` 和 `updated_at`。

**6) 不变量（必须满足）**
1. 同一 `run_id` 只能有一个终态事件（`RUN_COMPLETED/RUN_FAILED/RUN_CANCELLED` 三选一）。  
2. `ASSISTANT_FINAL` 只能在终态前出现，且最多一次。  
3. `TOOL_RESPONDED` 必须可关联 `TOOL_REQUESTED`（按 `call_id`，允许 fallback 匹配但要打标）。  
4. `DONE` 步骤不可再进入 `ACTIVE`。  
5. `WAITING_USER` 期间不允许自动推进下一 step（除非收到补充或新任务事件）。

**7) 迁移优先级（实现顺序）**
1. P0：落地 CanonicalEvent + Reducer 外壳，只做镜像，不接管。  
2. P1：RunFSM 接管终态判定与 `seq` 校验。  
3. P2：StepFSM 接管 step/call 更新。  
4. P3：TurnFSM 接管多轮补充与新任务分流。  
5. P4：投影层统一（前端/Redis/DB 全从 reducer 输出读取）。

如果你同意，我下一步给你“字段级 reducer 输入输出 schema”（每个事件 required/optional 字段）用于直接开工。


下面是可直接编码的 reducer schema（字段级）：

**1) 通用事件封套**
```ts
type CanonicalEvent = {
  event_id: string;          // 必填，全局唯一
  type: string;              // 必填，见事件类型
  run_id: string;            // 必填
  thread_id: string;         // 必填（= session_id）
  turn_id?: string;          // 可选，多轮分段
  seq: number;               // 必填，run内递增
  ts: string;                // 必填，ISO时间
  source?: string;           // 可选: ws/cycle/executor/frontend
  causation_id?: string;     // 可选
  correlation_id?: string;   // 可选
  payload: Record<string, any>; // 必填
}
```

**2) Reducer 状态结构（单一事实来源）**
```ts
type RunState = {
  run_id: string;
  thread_id: string;
  status: "init"|"accepted"|"planning"|"running"|"waiting_user"|"completed"|"failed"|"aborted";
  last_seq: number;
  terminal_emitted: boolean;
  current_step_id?: string;
  completed_steps: number;
  total_steps: number;
  failure_reason?: string;
  final_answer?: string;
  awaiting_slots: string[];
  clarification_questions: Array<{slot:string;question:string;required:boolean}>;
  replan_history: Array<{round_index:number;reason:string;replaced_step_id:string;new_step_ids:string[]}>;
  steps: Record<string, StepState>;
  created_at: string;
  updated_at: string;
}
type StepState = {
  step_id: string;
  objective: string;
  completion_criteria: string;
  tool_name: string;
  tool_args: Record<string, any>;
  status: "pending"|"active"|"done"|"failed"|"skipped";
  retry_count: number;
  fallback_count: number;
  result_summary: string;
  last_error: string;
  calls: Record<string, StepCallState>;
}
type StepCallState = {
  call_id: string;
  round_index: number;
  method: string;
  tool_name: string;
  request: Record<string, any>;
  response: Record<string, any>;
  success?: boolean;
  duration_ms?: number;
}
```

**3) 每个事件的 payload schema（required/optional）**

1. `RUN_ACCEPTED`
- required: `message`
- optional: `user_id`, `force_new_intent`, `messages`

2. `PLAN_CREATED`
- required: `goal`, `status`, `steps[]`
- optional: `round_index`, `completed_steps`, `replan_count`, `failure_reason`, `final_answer`, `awaiting_slots`, `clarification_questions`, `replan_history`

3. `STEP_STARTED`
- required: `step_id`, `status`
- optional: `round_index`

4. `TOOL_REQUESTED`
- required: `call_id`, `step_id`, `tool_name`, `request`
- optional: `round_index`

5. `TOOL_RESPONDED`
- required: `call_id`, `step_id`, `tool_name`, `response`
- optional: `round_index`, `success`, `duration_ms`

6. `STEP_UPDATED`
- required: `step_id`, `status`
- optional: `result_summary`, `error`

7. `REPLAN_APPLIED`
- required: `replaced_step_id`, `new_step_ids[]`, `reason`
- optional: `round_index`

8. `CLARIFICATION_REQUESTED`
- required: `needs_input`, `questions[]`
- optional: `reason`, `missing_slots[]`

9. `ASSISTANT_FINAL`
- required: `text`
- optional: `message_id`

10. `RUN_COMPLETED`
- required: `status`, `completed_steps`, `total_steps`
- optional: `final_answer`

11. `RUN_FAILED`
- required: `code`, `message`
- optional: `detail`

12. `RUN_CANCELLED`
- required: `code`, `message`
- optional: none

13. `RUN_REPLAYED`
- required: `count`, `source`
- optional: `from_seq`, `to_seq`

14. `USER_SUPPLEMENT_RECEIVED`
- required: `text`
- optional: `resolved_slots[]`

15. `USER_NEW_INTENT_RECEIVED`
- required: `text`
- optional: none

**4) Reducer 输入校验规则**
1. `seq` 必须 `> last_seq`；`== last_seq+1` 走正常；`> last_seq+1` 标记 gap（触发补事件）；`<= last_seq` 丢弃（幂等）。
2. 终态后仅允许 `RUN_REPLAYED`（其他事件仅审计不落状态）。
3. `step_id` 不存在时：
- `PLAN_CREATED` 后允许懒创建；
- 其余 step 事件写 `dead_letter` 并拒绝。

**5) Reducer 输出契约**
```ts
type ReduceResult = {
  state: RunState;
  accepted: boolean;
  reason?: string; // reject原因
  effects: Array<
    | {type:"emit_ui"; event: CanonicalEvent}
    | {type:"persist_snapshot"; run_id:string; snapshot:RunState}
    | {type:"persist_event"; event:CanonicalEvent}
    | {type:"dead_letter"; event:CanonicalEvent; reason:string}
  >;
}
```

**6) 最小测试矩阵**
1. 顺序流：accepted->plan->step->tool.req->tool.resp->step.done->assistant.final->run.completed  
2. 失败流：...->step.failed->run.failed  
3. 取消流：...->run.cancelled  
4. gap流：last_seq=5 收到 seq=8（触发补偿）  
5. 幂等流：重复 seq=8（丢弃）  
6. 终态后事件：run.completed 后收到 step.started（拒绝）

如果你愿意，我下一步可以把这份 schema 直接转成项目里的 `pydantic` 模型草稿（仅模型文件，不改业务逻辑）。