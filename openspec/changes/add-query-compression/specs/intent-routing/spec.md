## ADDED Requirements

### Requirement: LLM-based query rewriting
The system SHALL provide an algorithm that rewrites a fragmentary user query into a standalone query using a provided LLM rewriter callable.

#### Scenario: Rewrite a fragmentary follow-up
- **GIVEN** a follow-up query "那票据有什么要求？" and a history snapshot mentioning "财务报销流程"
- **WHEN** the LLM rewrite algorithm is invoked
- **THEN** it returns a standalone query that preserves the original intent (e.g., "财务报销对票据有什么要求？")

### Requirement: Keyword injection query rewriting
The system SHALL provide an algorithm that produces a standalone query by prefixing the domain keyword to the user input.

#### Scenario: Inject domain keyword
- **GIVEN** domain hint "财务报销" and user input "票据要求"
- **WHEN** the keyword injection algorithm is invoked
- **THEN** it returns "财务报销 票据要求"

### Requirement: Use standalone query for domain retrieval
The system SHALL use the rewritten standalone query (if available) to perform domain knowledge retrieval.

#### Scenario: Retrieve with standalone query
- **GIVEN** a rewritten standalone query
- **WHEN** the domain knowledge search is executed
- **THEN** the vector search uses the standalone query embedding and filters by domain_id

### Requirement: Long-term memory retrieval
The system SHALL retrieve user-scoped long-term memory entries using the standalone query and enforce domain_id + user_id filtering.

#### Scenario: Retrieve long-term memory with isolation
- **GIVEN** a user_id and domain_id
- **WHEN** long-term memory retrieval is executed
- **THEN** results are filtered by both domain_id and user_id

### Requirement: Conflict priority between memory and authority
The system SHALL instruct the model to prioritize authoritative knowledge over long-term memory when conflicts exist.

#### Scenario: Resolve conflicts
- **GIVEN** a long-term memory item conflicting with authoritative knowledge
- **WHEN** generating the final response
- **THEN** the model prioritizes authoritative knowledge and informs the user of updates
