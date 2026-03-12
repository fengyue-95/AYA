# handle_chat 全链路详细流程图（含子方法逻辑）

本文档基于当前代码实现梳理 `handle_chat` 全链路，覆盖：

1. 主流程
2. 路由子流程（语义拉力 + LLM 仲裁）
3. RAG 检索前处理（查询重写 + 召回）
4. 工具加载（本地 + MCP）
5. 最终生成（Agent/工具调用）
6. 异步持久化（Redis/Qdrant/MySQL）
7. 关键方法与行号索引

## 1. 总体入口与边界

- API 入口：`/Users/fengyue/PycharmProjects/AYA/api/chat.py:45`
- 核心业务入口：`/Users/fengyue/PycharmProjects/AYA/service/chat/chat.py:288`
- 返回实体：`/Users/fengyue/PycharmProjects/AYA/api/entity/chat_context.py:45`

职责边界：

- `handle_chat` 负责统一编排：路由、模板、工具、RAG、生成、持久化、返回结构化上下文。
- `resolve_domain_for_chat` 负责“领域判定 + 语义/记忆轨道写入”。
- `retrieve_rag_context` 负责“重写 + 向量检索 + 结构化引用”。
- `generate_answer_with_tools` 负责最终 Agent 执行与文本输出。

---

## 2. handle_chat 主流程图（总编排）

```mermaid
flowchart TD
A["API /chat 入口<br/>接收 user_id/session_id/messages"] --> B["handle_chat 开始<br/>记录链路日志"]
B --> C["提取最近用户消息<br/>_get_latest_user_content"]
C --> D["领域路由<br/>resolve_domain_for_chat"]
D --> E["确保会话存在<br/>_ensure_chat_session -> ChatSessionsDAO.ensure_session"]
E --> F["加载 Prompt 模板<br/>_build_prompt_bundle"]
F --> G["加载运行时工具<br/>build_langchain_toolset"]
G --> H["构建领域提示词<br/>_build_domain_hint"]
H --> I["构建 LLM 重写器<br/>build_llm_rewriter_from_env"]
I --> J["检索前流水线(RAG)<br/>retrieve_rag_context"]
J --> K["构建近期对话快照<br/>_build_history_snapshot"]
K --> L["融合RAG+记忆+历史<br/>_build_augmented_user_prompt"]
L --> M{"runtime_tools 是否为空"}
M -- "否: 有工具" --> N["generate_answer_with_tools<br/>Agent可多轮调用工具"]
M -- "是: 无工具" --> O["generate_answer<br/>内部仍走 generate_answer_with_tools(空工具)"]
N --> P["得到 assistant_reply"]
O --> P
P --> Q["构建 DecisionMeta<br/>domain/route/score/doc_ids 等"]
Q --> R{"assistant_reply 是否非空"}
R -- "是" --> S["异步提交持久化<br/>_MEMORY_EXECUTOR.submit(_persist_assistant_reply)"]
R -- "否" --> T["跳过异步写入"]
S --> U["组装 ChatContext"]
T --> U
U --> V["返回 ChatHandleResult<br/>session_id/user_id/message_count/context"]

```

---

## 3. handle_chat 方法内步骤拆解（逐步说明）

### Step 0: 基础准备

- 记录入口日志：`chat.py:295`
- 读取最近用户原文（用于会话标题、消息落库）：`chat.py:302`

### Step 1: 领域解析

- 调用：`resolve_domain_for_chat(...)`（`chat.py:312`）
- 返回：`domain_id/current_vector/s_inertia/s_offset/route_type/reason`

### Step 2: 会话记录

- 调用：`_ensure_chat_session`（`chat.py:322`）
- 行为：
  - 首次会话则创建 `chat_sessions`
  - 已存在则仅补齐必要字段（title、last_domain）

### Step 3: Prompt 模板与工具

- 加载模板：`_build_prompt_bundle`（`chat.py:330`）
- 加载工具：`build_langchain_toolset`（`chat.py:339`）

### Step 4: RAG 预处理

- 领域关键词：`_build_domain_hint`（`chat.py:349`）
- 构建重写器：`build_llm_rewriter_from_env`（`chat.py:352`）
- 执行检索前流水线：`retrieve_rag_context`（`chat.py:355`）

### Step 5: Prompt 融合与最终回答

- 近期历史：`_build_history_snapshot`（`chat.py:372`）
- 构建最终 `user_prompt`：`_build_augmented_user_prompt`（`chat.py:373`）
- 走工具或无工具生成：
  - 有工具：`generate_answer_with_tools`（`chat.py:384`）
  - 无工具：`generate_answer`（`chat.py:391`）

### Step 6: 决策元数据与异步持久化

- 构建 `DecisionMeta`（`chat.py:403`）
- 若 `assistant_reply` 非空，线程池异步写入：
  - Redis 历史
  - Qdrant 长期记忆
  - MySQL 消息表

### Step 7: 返回上下文

- 封装 `ChatContext`（`chat.py:432`）
- 返回 `ChatHandleResult`（`chat.py:449`）

---

## 4. 领域路由子流程（resolve_domain_for_chat）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/chat/handlers/chat_domain_router.py:75`

```mermaid
flowchart TD
A["resolve_domain_for_chat"] --> B["归一化最新用户输入<br/>_normalize_latest_user_message"]
B --> C{"normalized 是否为空"}
C -- "是" --> C1["直接返回<br/>domain或general, 空向量, NO_CACHE, empty_input"]
C -- "否" --> D["初始化 Redis 客户端<br/>get_redis_clients"]
D --> E["读取语义状态<br/>semantic_store.load_state"]
E --> E1["异常降级空状态<br/>SemanticState(None,None,None,None,None)"]
E --> F["生成 current_vector<br/>get_embedding"]
F --> F1["异常回退 _hash_embedding"]
F --> G["读取全局缓存命中<br/>redis_memory.hgetall(global_key)"]
G --> H["读取向量库全局Top1<br/>search_global_match(current_vector)"]
H --> I["语义拉力决策<br/>SemanticPullRouter.decide"]
I --> J{"route_type == LLM_ARBITER"}
J -- "是" --> J1["LLM仲裁域<br/>_llm_arbiter_domain"]
J -- "否" --> K["跳过仲裁"]
J1 --> K
K --> L["最终域回填优先级<br/>llm域 > decision域 > 会话域 > 入参domain > general"]
L --> M["校验域存在性并兜底general<br/>AgentDomainsDAO.get_by_domain_id"]
M --> N{"是否满足全局意图写入条件<br/>offset>=0.95 且 inertia<=0.70"}
N -- "是" --> N1["写入全局缓存7天TTL<br/>仅新confidence更高时覆盖"]
N -- "否" --> O["跳过全局缓存写入"]
N1 --> O
O --> P["写语义轨道<br/>semantic_store.save_state<br/>含decay/turn_count/last_route/TTL"]
P --> Q{"latest_msg 是否存在"}
Q -- "是" --> Q1["写记忆轨道(用户消息)<br/>memory_store.append_message"]
Q -- "否" --> R["跳过用户历史写入"]
Q1 --> S["返回路由结果元组"]
R --> S
```

### 4.1 语义拉力核心决策（SemanticPullRouter.decide）

方法位置：`/Users/fengyue/PycharmProjects/AYA/algorithm/semantic_pull_router.py:134`

```mermaid
flowchart TD
A["输入: norm_input/current_vector/session_vector/global_match/global_cache"] --> B{"短输入?<br/>len<=short_input_threshold(默认5)"}
B -- "是" --> B1["SESSION_CACHE<br/>reason=short_input"]
B -- "否" --> C{"全局缓存强命中?<br/>confidence>=0.95"}
C -- "是" --> C1["GLOBAL_CACHE<br/>reason=global_cache_confident"]
C -- "否" --> D["计算 inertia<br/>cos(current,session)"]
D --> E{"inertia>=0.82 且 session_id存在"}
E -- "是" --> E1["SESSION_CACHE<br/>reason=inertia_threshold"]
E -- "否" --> F["读取 offset=global_match.score"]
F --> G{"offset>=0.85"}
G -- "是" --> G1["GLOBAL_CACHE<br/>reason=offset_threshold"]
G -- "否" --> H{"inertia和offset都存在?"}
H -- "是" --> I{"inertia>offset 或 tie时偏向session"}
I -- "是" --> I1["SESSION_CACHE<br/>reason=inertia_ge_offset"]
I -- "否" --> I2["GLOBAL_CACHE<br/>reason=offset_gt_inertia"]
H -- "否" --> J["进入fallback"]
J --> K{"fallback_route"}
K -- "GLOBAL_CACHE" --> K1["GLOBAL_CACHE<br/>fallback_global"]
K -- "SESSION_CACHE" --> K2["SESSION_CACHE<br/>fallback_session"]
K -- "NO_CACHE" --> K3["NO_CACHE<br/>fallback_no_cache"]
K -- "默认" --> K4["LLM_ARBITER<br/>fallback_llm"]
```

### 4.2 LLM 仲裁域（_llm_arbiter_domain）

- 拉取活跃域列表：`_list_active_domains`（DB 查询 active 域）
- 组装“仅允许输出 domain_id”的分类提示词
- 按环境变量选择模型（DeepSeek 或 OpenAI 兼容）
- `chain.invoke` 后通过 `_extract_domain_id` 提取答案
- 若不在可选域列表中，返回 `None`（继续兜底）

---

## 5. Prompt 模板与领域提示子流程

### 5.1 `_resolve_prompt_template(domain_id)`（多级兜底）

```mermaid
flowchart TD
A["输入 domain_id"] --> B["查 agent_domains.default_prompt_version"]
B --> C{"version 存在?"}
C -- "是" --> D["按 domain+version 查模板<br/>get_by_domain_version"]
C -- "否" --> E["查该domain默认模板<br/>get_default_by_domain"]
D --> F{"命中模板?"}
E --> F
F -- "是" --> G["返回模板"]
F -- "否 且 domain!=general" --> H["回退到general域重复查询"]
H --> I["优先 general+version, 再 general默认模板"]
I --> J["返回模板或None"]
```

### 5.2 `_build_prompt_bundle(domain_id)`

- 调用 `_resolve_prompt_template`
- 若读取异常或无可用模板，兜底：
  - `system_prompt="You are a helpful assistant."`
  - `user_template="{{input}}"`
  - `tools=[]`
  - `mcp_servers=[]`

### 5.3 `_build_domain_hint(domain_id)`

- 取 `agent_domains.routing_config.seed_queries` 第一个非空项
- 否则取 `domain_name`
- 再否则取 `domain_id`
- 作为“关键词拼接重写”中的 domain hint

---

## 6. RAG 检索前流水线（retrieve_rag_context）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/chat/rag_pipeline.py:246`

```mermaid
flowchart TD
A["retrieve_rag_context"] --> B["归一化最新输入<br/>_normalize_latest_input"]
B --> C{"norm_input 是否为空"}
C -- "是" --> C1["返回空结果<br/>RewriteResult(none,'') + [] + []"]
C -- "否" --> D["历史快照(最近4条)<br/>_build_history_snapshot"]
D --> E["构建 standalone_query<br/>build_standalone_query"]
E --> F{"是否触发重写?<br/>短输入/指代词/s_inertia>=0.6"}
F -- "否" --> F1["strategy=none<br/>standalone=norm_input"]
F -- "是" --> G{"优先LLM重写?<br/>rewriter存在 且 (指代词或s_inertia>=0.7)"}
G -- "是" --> G1["rewrite_with_llm"]
G -- "否" --> G2["rewrite_with_keyword"]
F1 --> H["确定 standalone_query"]
G1 --> H
G2 --> H
H --> I{"standalone==norm_input 且 current_vector可用"}
I -- "是" --> I1["复用 current_vector"]
I -- "否" --> I2["get_embedding(standalone_query)<br/>失败回退 current_vector"]
I1 --> J{"query_vector 是否为空"}
I2 --> J
J -- "是" --> J1["返回 rewrite_result + 空refs"]
J -- "否" --> K["检索领域知识<br/>search_domain_knowledge(top_k=3)"]
K --> L["检索长期记忆<br/>search_user_memory(limit=2)"]
L --> M["结构化映射 refs<br/>_build_structured_refs"]
M --> N["返回 rewrite_result/domain_refs/memory_refs"]
```

### 6.1 查询重写策略细节

`build_standalone_query` 的选择逻辑：

1. 不触发重写：`strategy=none`
2. 触发且优先 LLM：`rewrite_with_llm`
3. 触发但不优先 LLM：`rewrite_with_keyword`

`rewrite_with_llm`：

- 归一化输入
- 构建历史快照字符串
- 调用注入式 `rewriter(history_snapshot, query)`
- 空输出时回退原始 query

`rewrite_with_keyword`：

- 直接拼接 `"{domain_hint} {norm_input}"`（任一为空则取另一方）

### 6.2 检索函数约束

- `search_domain_knowledge`：强制 `domain_id` 过滤，避免跨域污染
- `search_user_memory`：强制 `domain_id + user_id` 双过滤
- 均返回 `score + payload`，后续统一转换为结构化引用

---

## 7. 运行时工具加载流程（build_langchain_toolset）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/common/langchain_tool_loader.py:282`

```mermaid
flowchart TD
A["build_langchain_toolset(tool_names,mcp_servers,session_id)"] --> B["加载本地工具注册表<br/>load_local_tool_registry"]
B --> C["遍历 tool_names -> ToolSpec"]
C --> D["转 StructuredTool<br/>_tool_spec_to_structured_tool"]
D --> D1["参数模型构建<br/>_build_args_schema -> _json_schema_to_type"]
D1 --> E{"mcp_servers 是否为空"}
E -- "是" --> F["返回仅本地工具"]
E -- "否" --> G["get_mcp_tools(mcp_servers,session_id)"]
G --> H["按server读取配置/缓存<br/>load_mcp_registry + _get_cached_tools"]
H --> I["构建MCP client配置<br/>build_mcp_server_config -> _map_mcp_server"]
I --> J["异步拉取工具描述<br/>_get_mcp_tools_async(MultiServerMCPClient.get_tools)"]
J --> K["MCPToolPool.wrap_tool 封装池化调用<br/>注入 source/server_id metadata"]
K --> L["合并 local_tools + mcp_tools 返回"]
F --> L
```

### 7.1 本地工具注册规则

- 扫描目录：`tool/local/*.py`
- 读取导出：
  - `TOOL_SPECS` 或
  - `get_tool_specs()`
- 解析为 `ToolSpec`
- 再转 `StructuredTool`

### 7.2 MCP 调用包装规则

- `MCPToolPool` 按 `server_id` 维护并发信号量（默认并发 4）
- 同步上下文通过 `BlockingPortal` 调异步工具
- 每次调用都会写 Langfuse `log_tool_call`（成功或失败都记录）

---

## 8. 最终生成流程（generate_answer_with_tools）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/chat/llm_generation.py:85`

```mermaid
flowchart TD
A["generate_answer_with_tools(system_prompt,user_prompt,tool_specs,session_id)"] --> B["构建 Langfuse callback"]
B --> C["_build_chat_client_from_env"]
C --> D{"是否配置API Key"}
D -- "否" --> D1["直接返回空字符串"]
D -- "是" --> E["build_chat_llm(model/base_url/temp/max_tokens)"]
E --> F["创建 Agent<br/>create_agent + ToolCallLimitMiddleware"]
F --> G["构建 payload(messages=[user_prompt])"]
G --> H["构建 invoke_config<br/>callbacks + metadata.langfuse_session_id"]
H --> I["agent.invoke(payload, config)"]
I --> J{"invoke 是否异常"}
J -- "是" --> J1["返回空字符串(不中断主链路)"]
J -- "否" --> K["从 result.messages 逆序找最后 AIMessage"]
K --> L{"找到 AIMessage?"}
L -- "是" --> L1["返回 AIMessage.content"]
L -- "否" --> M["兜底返回 structured_response 或空串"]
```

关键点：

- 若有工具，Agent 可自主决策工具调用与回灌。
- `ToolCallLimitMiddleware` 用于限制最大工具轮次，防止无限循环。
- Langfuse 透传 `langfuse_session_id` 以便写顶层 session 维度。

---

## 9. 异步持久化流程（_persist_assistant_reply）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/chat/chat.py:34`

```mermaid
flowchart TD
A["_persist_assistant_reply(session_id,user_id,domain_id,user_content,assistant_reply,decision_meta)"] --> B{"assistant_reply 是否为空"}
B -- "是" --> B1["直接返回"]
B -- "否" --> C["写 Redis 短期历史(assistant)<br/>memory_store.append_message"]
C --> D["写长期记忆向量(Qdrant)<br/>get_embedding + upsert_user_memory"]
D --> E["写 MySQL 消息表<br/>session_scope + ChatMessagesDAO.create(user/assistant)"]
E --> F["结束"]
```

异常策略：

- 三段写入均独立 `try/except`
- 任一失败只记日志，不抛出异常，不影响主线程响应

---

## 10. 最终 user_prompt 组装逻辑（_build_augmented_user_prompt）

方法位置：`/Users/fengyue/PycharmProjects/AYA/service/chat/chat.py:236`

组装块顺序：

1. 任务指令块（明确优先级：近期对话偏好优先，事实冲突以参考资料为准）
2. 权威知识块（domain_refs）
3. 长期记忆块（memory_refs）
4. 近期对话块（history_snapshot）
5. 当前真实意图块（standalone_query）

填充规则：

- 若 `user_template` 含 `{{input}}`，替换占位符。
- 否则把融合上下文放前，`user_template` 放后。

---

## 11. 关键异常与降级策略总表

1. 最新输入为空：直接 `NO_CACHE + empty_input`。
2. 语义状态读取失败：降级空状态，不中断。
3. Embedding 失败（路由阶段）：回退 `_hash_embedding`。
4. 向量检索失败：可降级无 `global_match`/空 refs。
5. LLM 仲裁失败：保留非仲裁结果兜底。
6. 模板读取失败：回退通用 prompt。
7. LLM 客户端缺 API Key：最终回答返回空串。
8. Agent 执行异常：返回空串，主流程继续。
9. 持久化任一失败：仅日志告警，不影响响应。

---

## 12. 关键方法索引（按文件）

### `/Users/fengyue/PycharmProjects/AYA/service/chat/chat.py`

- `_persist_assistant_reply`：34
- `_get_latest_user_content`：114
- `_ensure_chat_session`：125
- `_resolve_prompt_template`：147
- `_build_domain_hint`：172
- `_build_prompt_bundle`：189
- `_build_history_snapshot`：205
- `_format_refs`：218
- `_build_augmented_user_prompt`：236
- `handle_chat`：288

### `/Users/fengyue/PycharmProjects/AYA/service/chat/handlers/chat_domain_router.py`

- `_normalize_latest_user_message`：38
- `resolve_domain_for_chat`：75
- `_list_active_domains`：280
- `_extract_domain_id`：292
- `_llm_arbiter_domain`：315

### `/Users/fengyue/PycharmProjects/AYA/algorithm/semantic_pull_router.py`

- `cosine_similarity`：89
- `SemanticPullRouter.decide`：134

### `/Users/fengyue/PycharmProjects/AYA/service/chat/rag_pipeline.py`

- `build_llm_rewriter_from_env`：58
- `_build_history_snapshot`：125
- `_normalize_latest_input`：142
- `_should_rewrite`：154
- `_prefer_llm`：171
- `build_standalone_query`：180
- `_build_structured_refs`：207
- `retrieve_rag_context`：246

### `/Users/fengyue/PycharmProjects/AYA/service/common/langchain_tool_loader.py`

- `_tool_spec_to_structured_tool`：119
- `build_mcp_server_config`：141
- `_get_mcp_tools_async`：197
- `get_mcp_tools`：233
- `build_langchain_toolset`：282

### `/Users/fengyue/PycharmProjects/AYA/service/chat/llm_generation.py`

- `_build_chat_client_from_env`：21
- `generate_answer`：72
- `generate_answer_with_tools`：85

### 相关存储/DAO

- `semantic_store.load_state/save_state`：
  `/Users/fengyue/PycharmProjects/AYA/service/chat/store/semantic_store.py:92`
  `/Users/fengyue/PycharmProjects/AYA/service/chat/store/semantic_store.py:172`
- `memory_store.append_message`：
  `/Users/fengyue/PycharmProjects/AYA/service/chat/store/memory_store.py:23`
- `ChatSessionsDAO.ensure_session`：
  `/Users/fengyue/PycharmProjects/AYA/service/storage/mysql_dao/chat_dao.py:91`
- `ChatMessagesDAO.create`：
  `/Users/fengyue/PycharmProjects/AYA/service/storage/mysql_dao/chat_dao.py:131`
