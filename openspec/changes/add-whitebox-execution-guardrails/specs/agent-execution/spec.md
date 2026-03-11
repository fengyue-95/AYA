## ADDED Requirements

### Requirement: Manus LLM Steps MUST Use Whitebox Step Decisions
The system SHALL execute `tool=llm` Manus steps through a structured whitebox decision contract instead of the generic autonomous tool loop.

#### Scenario: Decide-once step returns final answer
- **WHEN** an `llm` step runs in `decide_once` mode and the model can finish from current context
- **THEN** the runtime SHALL accept a single structured `final_answer`
- **AND** return that answer without entering a tool loop

#### Scenario: Decide-once step returns tool call
- **WHEN** an `llm` step runs in `decide_once` mode and needs tool data
- **THEN** the runtime SHALL accept a single structured `tool_call`
- **AND** execute exactly one tool call before handing the result to the evaluator

### Requirement: Manus Steps MUST Have Bounded Internal Control
The system SHALL keep control of internal subtask loops in code, not in prompt state.

#### Scenario: Bounded react step completes within limit
- **WHEN** an `llm` step is explicitly configured for `bounded_react`
- **THEN** the runtime SHALL cap internal rounds to the configured value, up to 3
- **AND** only feed compact observation summaries and prompt-safe artifact references into later internal rounds

#### Scenario: Bounded react step exhausts its internal limit
- **WHEN** a `bounded_react` step reaches its internal round cap without a terminal answer
- **THEN** the runtime SHALL mark the execution result as bounded-loop exhaustion
- **AND** the evaluator SHALL treat it as `implicit_unmet_criteria`

### Requirement: Tool Outputs MUST Produce Prompt-Safe Step Artifacts
The system SHALL externalize structured step artifacts from tool outputs so later steps do not depend on raw prompt history.

#### Scenario: Tool execution stores artifact
- **WHEN** a tool-backed step completes successfully
- **THEN** the runtime SHALL persist a structured artifact containing prompt-safe text and relevant references such as `tool_name`, `raw_ref`, `screenshot_url`, or browser session metadata

#### Scenario: Runtime arg resolver consumes artifacts
- **WHEN** a later step needs values derived from previous work
- **THEN** the runtime argument resolver SHALL prefer structured step artifacts
- **AND** use free-form output summaries only as fallback
