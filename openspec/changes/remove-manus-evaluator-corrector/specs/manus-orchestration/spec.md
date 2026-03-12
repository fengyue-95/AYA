## MODIFIED Requirements

### Requirement: Plan decomposition and plan snapshot management
The system SHALL decompose a user goal into executable steps with explicit completion criteria and maintain a mutable plan snapshot containing direct step status transitions derived from execution results.

#### Scenario: Create initial plan snapshot
- **WHEN** a new multi-step task enters orchestration
- **THEN** the system generates a plan snapshot with ordered steps, each containing objective and completion criteria
- **AND** each step is initialized with a valid status (`pending`, `active`, `done`, `failed`, or `skipped`)

#### Scenario: Update step status after execution
- **WHEN** a step execution returns success, failure, or `needs_user_input`
- **THEN** the system updates the corresponding step status in the plan snapshot directly from that execution result
- **AND** preserves completed step history for downstream reporting

### Requirement: Cycle orchestration with bounded iteration
The system SHALL run a bounded orchestration cycle that iterates through plan and execute phases until completion, `needs_user_input`, or deterministic termination.

#### Scenario: Iterate orchestration cycle for unfinished task
- **WHEN** at least one step remains incomplete and no hard-stop condition is met
- **THEN** the system continues the next orchestration iteration using the latest cycle state

#### Scenario: Stop orchestration at hard-stop boundary
- **WHEN** max cycle rounds or explicit execution failure causes the run to terminate
- **THEN** the system terminates orchestration deterministically and emits a terminal state

## REMOVED Requirements

### Requirement: Explicit and implicit error correction
**Reason**: 步骤完成与失败语义收敛到执行层后，不再保留独立 evaluator/corrector 双阶段。
**Migration**: 需要恢复或澄清的行为必须由 step runner 直接返回终态结果（成功、失败或 `needs_user_input`），而不是交给 cycle 的后置纠错层。

### Requirement: Partial replan with dependency preservation
**Reason**: 自动 replan 属于 corrector 升级策略的一部分，本次变更移除该机制。
**Migration**: 若未来仍需局部重规划，应以显式规划控制信号重新引入，而不是通过 evaluator/corrector 的隐式升级链路触发。
