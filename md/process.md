## 2026-02-15（日）

今天完成的工作记录（按模块整理）：

**1. LLM 接入与结构化输出**
1. 新增 DeepSeek Agent（支持自定义提示词、工具、JSON 输出与重试、错误回灌）。
2. 新增 OpenAI Agent（支持 `json_schema` / Pydantic BaseModel 自动解析成 `response_format`）。
3. 在 DeepSeek / OpenAI Agent 中统一增加 `invoke_json`，支持自动解析到 Pydantic 对象、JSON 解析失败重试、错误信息回传。
4. 增加 JSON 强约束提示词，避免输出非 JSON 文本。

**2. 工具与校验封装（util）**
1. `util/deepseek_json_guard.py`：DeepSeek 的 JSON 约束提示、解析、重试输入构造。
2. `util/openai_json_guard.py`：OpenAI JSON 输出解析与校验。
3. `util/openai_json_schema.py`：Pydantic BaseModel/实例 -> OpenAI `json_schema` 的通用转换。
4. `util/browser_use_schema.py`：browser_use 结构化 schema 构建、历史结果提取、JSON 解析与校验。
5. `util/browser_use_ws_schema.py`：WebSocket 事件结构定义（step/frame/status/done）。

**3. 测试用例**
1. `test/llm_invoke_test/*`：DeepSeek / OpenAI 调用与 JSON Schema 测试。
2. `test/browser_use/browser_use_structured_test.py`：browser_use 结构化输出测试。
3. `test/browser_use/browser_use_ws_schema_test.py`：WS 事件结构测试。

**4. 配置与依赖**
1. `.env`、`.env.example` 补齐 DeepSeek/OpenAI/browser_use 相关配置模板与示例。
2. 新增 `OPENAI_JSON_MAX_RETRIES`、`DEEPSEEK_JSON_MAX_RETRIES`、`BROWSER_USE_JSON_MAX_RETRIES`。
3. 新增 browser_use 结构化强制开关配置：
   - `BROWSER_USE_FORCE_JSON_SCHEMA`
   - `BROWSER_USE_SCHEMA_IN_SYSTEM`
4. `requirements.txt` 添加 `fastapi`, `uvicorn`, `browser-use`, `playwright` 等依赖。
5. `.gitignore` 加入 `.env` 等敏感文件。

**5. browser_use 集成**
1. `service/browser_use_service.py`：统一封装 browser_use 的结构化调用入口。
2. `service/browser_use_ws.py`：新增 WebSocket 服务端，实时推送步骤与截图帧。
3. 支持 `extraction_schema` 与 Pydantic schema 自动转换。
4. 针对不支持 `response_format` 的服务：默认改为拼接 JSON Schema 到 system prompt。

**6. 前端浏览器面板**
1. 在 `frontend/` 新建 Vue3 + Vite + TypeScript 前端工程。
2. 实现右侧浏览器实时画面面板、步骤轨迹时间线、结构化结果区。
3. WebSocket 连接 `VITE_BROWSER_USE_WS_URL`，支持实时 frame 与 step 渲染。

**7. 启动脚本**
1. 新增 `start.sh`：自动检查端口、启动 WS 后端与前端，日志写入 `output/`。
2. 处理 `.env` 加载和日志输出。

**8. 过程中的问题与处理**
1. Vite 报 `Outdated Optimize Dep`：定位为 `frontend/node_modules` 目录权限为 root，需 `chown` 解决。
2. Vue 页面报 `steps.length` 读取 undefined：修复为 `toRefs(state)` 暴露模板变量。
3. browser_use 调用报 400（`request id ... code 1210`）：原因是 `response_format=json_schema` 在当前中转 API 不被支持，已用 env 关闭强制 JSON Schema，并走系统提示兜底。

**9. 当前遗留风险**
1. browser_use 输出仍可能出现 `<think>...</think>` 导致 JSON 解析失败，需要进一步增强清洗或更换支持 `response_format` 的模型。
2. 结构化输出依赖模型能力，建议在生产使用 OpenAI 官方模型进行稳定输出。

## 2026-02-16（一）

今天完成的工作记录（按模块整理）：

**1. Qwen 全模态封装**
1. 新增 `llm/qwen_agent.py` 封装类 `QwenOmniAgent`，支持 OpenAI 兼容方式调用。
2. 支持文本/音频多模态输出、流式/非流式调用。
3. 新增多模态输入封装：文本 + 图片 URL/本地图片路径/base64 图片/音频输入。

**2. Qwen 测试用例**
1. 新增文本调用测试：`test/llm_invoke_test/qwen_agent_test.py`。
2. 新增多模态输入测试：`test/llm_invoke_test/qwen_agent_multimodal_test.py`（含 base64 示例）。

**3. browser_use JSON 输出稳定性**
1. 增加 `<think>` 标签清洗逻辑：`util/browser_use_schema.py` 中 `_sanitize_output`。
2. 任务提示增强为“只输出 JSON，不输出思考标签”。
3. 新增 env 开关：`BROWSER_USE_USE_THINKING`、`BROWSER_USE_FORCE_JSON_SCHEMA`、`BROWSER_USE_SCHEMA_IN_SYSTEM`。
4. JSON 重试次数提升为 3。

**4. 前端 Manus 风格 UI（Landing + Active）**
1. 重构前端布局为 Manus 风格三栏布局。
2. 移除不需要的模块（项目区、分享区、底部输入等）。
3. 增强整体视觉（间距、圆角、阴影、字体、按钮样式）。
4. Landing 版块居中对齐；顶部栏改为绝对定位，避免影响居中。
5. 对齐参考图：免费计划胶囊、输入框、按钮、芯片与功能卡片。

**5. 遇到的问题与处理**
1. Qwen 多模态测试报错：图片太小（1x1），Qwen 要求最小 10x10；需使用正常图片。
2. browser_use 输出仍可能带 `<think>`，原因是默认 `use_thinking=True`，已在 env 中关闭。

**6. 向量数据库与嵌入链路**
1. 增加 Ollama Embedding 配置（局域网机器）与 Qdrant 配置；支持 `nomic-embed-text:latest`（768 维）。
2. 新增 Qdrant Demo：文本向量化→写入→检索；适配不同 Qdrant 版本的 collection 创建与 upsert 格式（PointsList/PointsBatch）。
3. 处理 Qdrant 常见问题：
   - 维度不一致（已有 512，当前 768）
   - 创建 collection JSON 格式不兼容
   - upsert 缺少 `ids` 字段
4. 处理 Ollama 问题：
   - 局域网访问不通：确认 `OLLAMA_HOST=0.0.0.0:11434` + 重启服务
   - 500：输入超长导致上下文溢出

**7. Neo4j 图数据库链路**
1. 新增 Neo4j Demo：Ollama 向量化→Neo4j 节点写入→向量检索（不支持索引则降级本地余弦）。
2. 修改 `.env` 中 Neo4j 连接为 `bolt://`（避免路由模式）。
3. 处理 Neo4j 启动/连通问题：
   - 仅监听 localhost 导致外部不可达
   - RAFT 端口 7000 被占用导致启动失败
   - 需要配置 `server.default_listen_address` 和 `server.bolt.listen_address`
4. 最终链路验证成功：向量写入 Neo4j 并检索返回。

**8. 工厂化与可插拔**
1. 新增 LLM AgentFactory（可插拔注册 provider）。
2. 支持 `openai`、`openai_tools`、`deepseek`、`deepseek_tools`、`qwen`。
3. 新增真实 API 的工厂测试用例。

**9. 配置集中化**
1. `.env` 引入 `LAN_HOST`，统一局域网地址引用（Ollama/Qdrant/Neo4j 等）。
2. `.env.example` 同步更新，避免多处硬编码 IP。

**10. Chat API 与前端联动**
1. 新增 `api/chat.py` 接口，接收 `user_id`、`session_id`、对话列表（`messages`/`dialogue` 兼容）。
2. 前端发送按钮绑定 `POST /api/chat`，自动创建 session 并提交消息。
3. 输入框在发送后进入对话态，UI 下沉到底部，增加基础消息气泡渲染。

**11. 语义拉力算法（核心设计与实现）**
1. 新增 `algorithm/semantic_pull_router.py`，实现语义拉力路由决策器。
2. 核心信号：
   - 惯性 `s_inertia`：当前输入向量 vs 会话向量。
   - 偏移 `s_offset`：当前输入向量 vs 全局向量库 top1。
3. 决策顺序：
   - 短输入（<5 字）直接走会话缓存。
   - 全局强命中（confidence >= 0.95）直接走全局缓存。
   - 惯性阈值（>= 0.82）走会话缓存。
   - 偏移阈值（>= 0.90）走全局缓存。
   - 惯性 >= 偏移时优先会话。
   - 兜底：`LLM_ARBITER` 或配置的 fallback。
4. 输出包含 `route_type/cache_key/reason`，便于观测与排查。
5. 关键默认阈值与理由已写入详细中文注释。

```mermaid
flowchart TD
  A["输入：session_id + norm_input + current_vector + session_vector + global_match + global_cache"] --> B["短输入判断<br/>len(norm_input) < 5 ?"]
  B -- 是 --> S1["SESSION_CACHE<br/>原因=short_input<br/>说明：短输入默认追问"]
  B -- 否 --> C["全局缓存强命中？<br/>global_confidence >= 0.95"]
  C -- 是 --> G1["GLOBAL_CACHE<br/>原因=global_cache_confident"]
  C -- 否 --> D["计算惯性 s_inertia<br/>cos(current, session)"]
  D --> E{"s_inertia >= 0.82 ?"}
  E -- 是 --> S2["SESSION_CACHE<br/>原因=inertia_threshold<br/>说明：惯性强，延续会话"]
  E -- 否 --> F["读取全局偏移 s_offset<br/>global_match.score"]
  F --> G{"s_offset >= 0.90 ?"}
  G -- 是 --> G2["GLOBAL_CACHE<br/>原因=offset_threshold<br/>说明：新意图明确"]
  G -- 否 --> H{"s_inertia 与 s_offset 都存在？"}
  H -- 否 --> Z["兜底路由<br/>默认=LLM_ARBITER"]
  H -- 是 --> I{"s_inertia >= s_offset ?"}
  I -- 是 --> S3["SESSION_CACHE<br/>原因=inertia_ge_offset<br/>说明：倾向保守"]
  I -- 否 --> G3["GLOBAL_CACHE<br/>原因=offset_gt_inertia"]
  Z --> L1["LLM_ARBITER / NO_CACHE / GLOBAL_CACHE / SESSION_CACHE"]
```

**12. 双轨存储设计与落地**
1. 语义轨道（Vector Buffer）：
   - Key: `agent:session:{id}:state`
   - Fields: `current_domain/last_v/last_ts/turn_count/last_route`
   - `last_v` 使用 float32 bytes 存储，减少带宽与内存占用。
2. 记忆轨道（Message List）：
   - Key: `agent:session:{id}:history`
   - List 结构保存 `{role, content}` JSON
   - 通过 `LPUSH + LTRIM` 控制窗口大小。
3. 支持 TTL：
   - `CHAT_SESSION_TTL` 语义轨道过期
   - `CHAT_HISTORY_TTL` 记忆轨道过期（默认跟随 session）

**13. Embedding 与向量检索接入**
1. 新增 `service/common/embedding_provider.py`：
   - 支持 `Ollama /api/embeddings` 或 OpenAI 兼容 Embedding。
   - 通过 `CHAT_EMBEDDING_PROVIDER` 切换。
   - Embedding 失败则回退 hashing 向量，保证服务可用。
2. 新增 `service/common/vector_search.py`：
   - Qdrant HTTP Top1 搜索生成 `global_match`。
   - 支持 `QDRANT_VECTOR_NAME`（命名向量）与 `QDRANT_DOMAIN_FIELD`。

**14. Chat 路由与存储编排**
1. `service/chat/chat.py` 完整编排：
   - 归一化 → Embedding → 读取语义状态 → Qdrant Top1 → 语义拉力决策
   - 写入语义轨道与记忆轨道
2. 增加 `turn_count` 与 `last_route` 持久化。
3. 故障降级：Redis/向量库/Embedding 不可用时保持主流程可运行。

**15. Redis 连接池与线程安全**
1. 新增 `service/common/redis_pool.py`：
   - 启动时初始化连接池。
   - 运行时从池中获取客户端（二进制/文本各一套）。
   - 使用全局锁保证线程安全。

**16. 测试与文档**
1. 新增测试：
   - `test/chat/semantic_store_test.py`
   - `test/chat/semantic_pull_router_test.py`
2. `.env.example` 增加 Chat/Embedding/Qdrant 相关配置项。
3. `process.md` 记录完整设计与实现过程。

## 2026-02-17（二）

今天完成的工作记录（按模块整理）：

**1. 领域数据与种子配置**
1. 扩展 `agent_domains.routing_config`，新增 `seed_queries`，作为领域向量库的多样化语义种子。
2. 在 SQL 初始化数据中为 `general/finance/travel/weather/health/tech/education/productivity` 配置多条 `seed_queries`（JSON_ARRAY）。
3. 丰富领域描述（description），使其可拆分为更稳定的短语样本。
4. 更新 `prompt_templates.system_prompt` 为业务内抽象化描述，去除“你是XX助手”的刻意引导式语气。

**2. 向量库写入测试（多种子）**
1. 新增测试 `test/chat/domain_vector_upsert_test.py`。
2. 从 `agent_domains` 全表读取数据：
   - 优先使用 `routing_config.seed_queries`；
   - 无种子时回退为 description 分句拆分。
3. 每个 seed 生成独立向量点写入 Qdrant：
   - point_id 采用 `domain.id * 1000 + idx`，避免同域多点冲突。
   - payload 追加 `seed_text` 便于追踪。

**3. 通用能力下沉到 service/common**
1. 将 `embedding_provider.py`、`vector_search.py`、`redis_pool.py` 从 `service/chat` 迁移至 `service/common`。
2. 业务与测试引用统一更新至 `service/common` 路径。

**4. 业务路由拆分**
1. 将 `handle_chat` 业务逻辑抽出为 `resolve_domain_for_chat`。
2. 新文件：`service/chat/handlers/chat_domain_router.py`，封装语义路由与双轨存储完整流程。
3. `handle_chat` 保持轻量封装，只负责调用路由方法并返回请求统计。

**5. 配置注释完善**
1. `.env.example` 为 embedding/TTL/衰减权重等配置项补充中文注释，便于交付与协作。

**6. Chat 链路与上下文封装**
1. 新增 `api/entity/chat_context.py`，将大量返回字段封装为 `ChatContext/ChatHandleResult`。
2. `api/chat.py` 响应结构收敛为 `session_id/user_id/message_count/context`。
3. `handle_chat` 增加关键链路日志输出，便于排查与观测。

**7. RAG 检索与查询压缩**
1. 新增查询压缩链路（LLM 重写 / 关键词拼接 / 不重写），支持惯性分触发与 fallback。
2. 增加领域知识 + 长期记忆检索，结构化引用（来源/置信度）。
3. Prompt 组装加入权威知识、长期记忆、最近对话与当前问题。
4. 加入冲突处理规则：长期记忆与权威知识冲突时以权威为准。

**8. 决策元数据与审计**
1. 新增 `DecisionMeta`，记录 `domain_id/s_inertia/s_offset/route_type/reason` 等字段。
2. 追加检索统计：`hit_count/max_score/doc_ids/standalone_query/domain_hint`。
3. 决策元数据写入 `chat_messages.extra_info` 便于审计追踪。

**9. 会话与消息落库**
1. 新增 `chat_sessions/chat_messages` ORM 与 DAO。
2. 首次对话创建会话记录，后续更新 `last_domain` 与 `title`。
3. LLM 回复后异步写入消息表（用户问题 + 助手回答），同时写入 Redis List 与长期记忆库。

**10. 路由兜底增强**
1. 当 fallback 为 `LLM_ARBITER` 时，基于“用户问题 + 域列表”调用 LLM 选择 domain。
2. LLM 仲裁结果优先于传统兜底路径，失败则回退原策略。

**11. Langfuse 全链路追踪**
1. 新增 Langfuse 可选集成封装，OpenAI 兼容调用自动接入。
2. LangChain ChatOpenAI 注入 Langfuse Callback。
3. LLM 调用点绑定 `session_id`，支持全链路追踪。

**12. 配置补充**
1. `.env` 增加 Ollama DeepSeek-R1 备用配置（暂不启用）。

## 2026-02-24（一）

今天完成的工作记录（按模块整理）：

**1. Manus 编排架构（MVP -> 可观测执行链）**
1. 在 `manus/` 下形成可落地的编排闭环：`Planner -> Executor -> Evaluator -> Corrector -> Cycle`。
2. 核心契约统一在 `manus/contracts.py`：
   - `PlanStep/Plan/Action/ExecutionResult/EvaluationOutcome/CorrectionDecision/CycleState`
   - 为前端展示预留 `call_history`、`result_summary`、`last_error`、`status` 等字段。
3. `Planner` 支持 LLM 生成步骤（JSON）并给出工具建议（`tool/tool_args`），失败时回退规则拆分。
4. `Cycle` 支持轮次推进、步骤状态机、重试/降级/重规划/中止策略、最终答案汇总。
5. `StepExecutor` 接入统一事件派发，输出标准化执行结果与 metadata。

**2. Manus 执行流程设计（实际运行路径）**
1. 入口：
   - HTTP：`POST /api/chat`
   - WS：`/api/ws/manus-run`（实时执行主链路）
2. 流程：
   - `handle_chat(...)` 解析上下文并构建 `step_runner`
   - `run_manus_cycle(...)` 执行多步骤编排
   - 每一步都会发出实时事件并刷新前端任务进度
   - 收敛为 `assistant.final + run.completed` 或 `run.error`
3. 步骤失败策略：
   - 显性失败：`retry -> fallback -> replan -> abort`
   - 隐性失败：`fallback -> retry -> replan -> ask-user`
4. 执行追踪：
   - 每轮包含工具请求、工具响应、评估结果、纠错决策
   - 所有步骤态与调用明细可透传到前端展示层

**3. WebSocket 实时事件改造**
1. 新增 `api/manus_ws.py`，实现 run 生命周期管理。
2. 事件模型（按 seq 递增）：
   - `run.accepted`
   - `plan.created`
   - `step.started`
   - `tool.request`
   - `tool.response`
   - `step.updated`
   - `assistant.final`
   - `run.completed` / `run.error`
3. 服务端维护 run 状态缓存：
   - `run_id/session_id/user_id/status/seq/history/subscribers`
   - 终态 run 保留一段时间，支持断线后补发。
4. 增加终态保护：
   - WS 层统一收口终态，避免内部提前终止导致 `assistant.final` 丢失。

**4. run.cancel 与断线重连补偿**
1. 新增连接内控制命令：
   - `run.cancel`：前端停止按钮可直接中止当前 run。
   - `run.resume`：带 `run_id + last_seq` 进行断线续传。
2. 补偿机制：
   - 服务端按 `seq > last_seq` 回放历史事件，保证前端状态连续。
3. 行为约束：
   - 取消后返回 `run.error(code=CANCELLED)`，并落到前端“已终止”状态。
   - 终态 run 可重连查看最终状态与尾部事件。

**5. 前端任务进度与调用可视化改造（App.vue）**
1. 发送后立即进入“思考中...”状态，不等待最终回复才渲染。
2. 任务进度区域改造为：
   - 展示总进度（`completed/total`）
   - 每步可折叠
   - 步骤内展示方法调用与工具请求/响应详情（请求体、响应体、耗时、成功状态）
3. 会话侧栏改造：
   - 支持“所有任务”列表、新建任务、删除任务、切换任务
   - 长标题省略并支持悬停全量展示
   - 超过最大高度后滚动，滚动条仅滚动时显示
4. 修复发送链路问题：
   - 发送时不再误触“新建任务重置逻辑”，避免出现“消息丢失 + 多建会话”。

**6. 工具请求/响应对齐问题修复**
1. 为工具调用增加关联键：
   - `manus/executor.py` 中为每次调用生成 `call_id`
   - `tool.request/tool.response` 同时携带 `call_id` 和 `round_index`
2. 前端按 `call_id` 合并展示为同一条 `tool.call` 记录，避免请求和响应错位。
3. 兜底策略：
   - 缺失 `call_id` 时按 `tool_name + round_index + 未响应记录` 回填匹配。

**7. 最终回答落地策略修复**
1. 修复 `run.completed` 先于 `assistant.final` 导致对话框无回答的问题。
2. 前端增加兜底：
   - 若终态时尚无 assistant 消息，基于 `final_answer/result_summary` 生成最终回复。
3. 保证用户能在聊天区看到“基于步骤结果”的最终总结。

**8. 数据库连接稳定性排查与修正**
1. 问题表现：
   - 偶发 `OperationalError(2013): Lost connection to MySQL server during query`
2. 已做改造：
   - `dao/db.py` 增加引擎释放 `dispose_engine()`
   - `api/message.py`、`api/session.py` 对 2006/2013 断连错误做一次重试 + 连接池释放自愈
   - 启动顺序调整：确保 `.env` 在 DB 引擎初始化前加载，避免使用默认错误地址
3. 连接参数补强：
   - `pool_pre_ping` + `pool_recycle` + `connect/read/write timeout`

**9. Manus 配置项与运行控制（环境变量）**
1. 核心运行参数：
   - `MANUS_MAX_ROUNDS`
   - `MANUS_MAX_STEP_RETRIES`
   - `MANUS_MAX_FALLBACKS_PER_STEP`
   - `MANUS_MAX_REPLANS`
   - `MANUS_LOOP_WINDOW`
   - `MANUS_DRIFT_REVIEW_INTERVAL`
2. 说明：
   - 控制每轮调度上限、单步骤纠错次数、重规划次数、循环检测窗口和跑偏回顾频率。

**10. 文档沉淀**
1. 新增改造文档：`md/manus_ws_realtime_改造方案.md`
2. 文档覆盖内容：
   - WS 事件协议
   - 前后端交互时序
   - run.cancel 与 run.resume 机制
   - 数据结构与状态流

**11. 当前已知风险与后续计划**
1. 已知风险：
   - 工具参数语义错误（如日期）仍可能由模型产生，需要执行前参数规范化作为最后防线。
2. 后续计划：
   - 增加 Pre-flight Check（时间上下文注入）
   - 增加日期/参数预检与自动纠偏
   - 增加语义失败识别（例如“日期无效”识别后自动重试）
