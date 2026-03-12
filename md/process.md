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
   - 隐性失败：`fallback -> retry -> replan -> abort`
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
   - `service/storage/mysql_dao/db.py` 增加引擎释放 `dispose_engine()`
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

## 2026-02-25（二，昨天）

昨天的重点不是新增单点功能，而是集中修 Manus 编排链路里“可运行但不稳定”的问题。以下按“问题 -> 根因 -> 处理 -> 验证”记录。

**1. 会话接口不稳定（任务列表偶发空、创建失败）**
1. 问题现象：
   - 前端侧栏加载任务时出现 `500`；
   - 新建会话偶发失败；
   - 日志出现 `OperationalError(2013): Lost connection to MySQL server during query`。
2. 根因分析：
   - 连接池中存在失效连接，读取会话列表/写入会话时直接命中坏连接；
   - 断连场景缺少统一自愈动作（释放引擎 + 重试）；
   - 启动链路在部分场景下存在“DB 配置初始化早于 .env 加载”的风险。
3. 解决办法：
   - 在 `api/message.py`、`api/session.py` 对 `2006/2013` 断连错误增加“一次重试”；
   - 遇到断连先调用 `dispose_engine()` 清理旧连接池，再重建连接；
   - 明确要求运行前先加载 `.env`，避免回落到错误默认地址。
4. 验证结果：
   - `GET /api/messages/sessions` 不再返回 500；
   - `POST /api/sessions` 成功率恢复；
   - 断连后能自动恢复，不需要手动重启服务。

**2. WebSocket 运行链路“无响应/断线后状态丢失”**
1. 问题现象：
   - 前端发送后长时间无事件；
   - 控制台反复 `WebSocket connection failed`；
   - 断线重连后任务进度断档，前端状态不连续。
2. 根因分析：
   - run 生命周期事件未完整建模（accepted/plan/step/tool/final/completed）；
   - 缺少事件序号与历史回放能力；
   - 前端“停止”按钮缺少与后端 run 的直接控制通道。
3. 解决办法：
   - 新增 `api/manus_ws.py` 的 run 生命周期编排；
   - 每条事件带 `seq`，并缓存 run history；
   - 新增 `run.cancel`（停止）和 `run.resume(run_id,last_seq)`（断线续传）；
   - 终态 run 保留短时间，允许补历史。
4. 验证结果：
   - 发送后可稳定收到 `run.accepted -> plan.created -> ... -> run.completed/run.error`；
   - 断线后按 `seq` 补事件，前端状态连续；
   - 停止按钮能直接中断当前 run。

**3. 工具请求与响应对不上（UI 显示错位）**
1. 问题现象：
   - `tool.request` 和 `tool.response` 在前端被拆成两条不对应记录；
   - 请求是 A，响应显示在 B 的卡片里。
2. 根因分析：
   - 仅按轮次/tool_name 关联，碰到重试/回退时发生歧义；
   - 缺少唯一调用标识。
3. 解决办法：
   - 在 `manus/executor.py` 为每次调用生成 `call_id`；
   - `tool.request/tool.response` 都携带 `call_id + round_index + step_id`；
   - 前端按 `call_id` 一对一归并展示。
4. 验证结果：
   - 请求/响应卡片稳定一一对应，重试/回退场景不再串行错位。

**4. 任务结束后没有在对话区落最终回答**
1. 问题现象：
   - 任务进度显示“已完成”，但聊天区没有 assistant 回复；
   - 前端出现 `assistant reply is empty`。
2. 根因分析：
   - 终态事件到达顺序不稳定：`run.completed` 可能早于 `assistant.final`；
   - 前端缺少终态兜底拼装逻辑。
3. 解决办法：
   - 后端保证最终答案事件正常发出；
   - 前端在终态仍无答案时，使用 `final_answer/result_summary` 生成 assistant 消息；
   - 明确空输出时返回错误态而不是静默结束。
4. 验证结果：
   - 任务结束后聊天区必有最终可读回复（成功摘要或失败原因）。

**5. 上下文记忆缺失（补充信息后仍反复追问）**
1. 问题现象：
   - 用户已补充“明天/南京/确认”等信息，系统仍继续问同类问题；
   - 看起来像“没有把补充消息并入上下文”。
2. 根因分析：
   - 补充消息与普通提问未分型处理；
   - clarifier 的缺口检查没有使用最新补充后的查询串；
   - 缺少“已确认字段”的去重机制，导致重复追问。
3. 解决办法：
   - 增加补充消息类型：补充消息进入 `standalone_query` 追加链；
   - 每轮缺口检查前读取最新聚合查询；
   - 对已确认字段做去重与状态更新，避免二次确认循环。
4. 验证结果：
   - 用户补充后可继续执行后续步骤，重复追问明显减少。

**6. 工具参数丢失（`tool_args={}`）**
1. 问题现象：
   - 首轮/纠错后执行时，日志显示 `tool_args` 变成空对象；
   - 导致工具调用无有效参数，进而触发空结果。
2. 根因分析：
   - `corrector` 返回 `updated_action` 后，`cycle` 只更新了 instruction/tool，未同步写回 `step.tool_args`；
   - 执行阶段读取到旧 step 数据。
3. 解决办法：
   - 在 `manus/cycle.py` 的 `decision.updated_action` 分支同步更新：
     - `step.tool_name = updated_action.tool`
     - `step.tool_args = updated_action.tool_args`
   - 同时保留 action 层与 step 层一致性。
4. 验证结果：
   - 纠错/回退后工具参数不再丢失，执行请求体正确。

**7. 空输出失败后的错误 replan 行为（仅重置，不重规划）**
1. 问题现象：
   - `replan` 后只是把当前步骤状态重置再跑一遍，不产生新子步骤；
   - 重试多次仍执行同一动作。
2. 根因分析：
   - replan 逻辑仅做状态回滚，没有调用 `create_plan` 基于当前失败步骤重新拆解。
3. 解决办法：
   - 将 replan 改为：以当前失败步骤目标为输入，重新调用 planner 生成子步骤；
   - 子步骤插入当前 cycle 流程执行；
   - 子步骤完成后回到父步骤做复核（父步骤不提前标记 done）。
4. 验证结果：
   - replan 时能看到 `s1.rp1.1 / s1.rp1.2 ...` 子步骤；
   - 子流程结束后仍会回父步骤验收，任务完成条件更准确。

**8. 同参数工具重复调用（无效轮询）**
1. 问题现象：
   - 同一 `tool + instruction + tool_args` 在单步骤内被多次调用；
   - 输出一直相同，浪费轮次和时间。
2. 根因分析：
   - 缺少 action 级别去重缓存；
   - 纠错策略改变话术但未改变实际调用参数。
3. 解决办法：
   - 增加 `action fingerprint`（tool + instruction + tool_args 哈希）；
   - 在步骤循环内命中相同 fingerprint 时走缓存结果或提前判定不可继续。
4. 验证结果：
   - 重复调用显著减少，单步骤耗时下降。

**9. 工具输出被截断，前端看不到完整原始 JSON**
1. 问题现象：
   - 调用结果尾部出现 `...`，关键信息不可见；
   - 影响评估与排障。
2. 根因分析：
   - 执行链路中对大文本做了截断策略；
   - 展示层也进行了二次省略。
3. 解决办法：
   - 移除 executor/cycle 中对工具输出的截断；
   - 保留原始 JSON 透传，前端仅做可视化折叠，不改原文。
4. 验证结果：
   - 工具请求/响应可完整查看，评估与复盘信息完整。

**10. Planner 工具信息序列化报错（StructuredTool not JSON serializable）**
1. 问题现象：
   - 报错：`Object of type StructuredTool is not JSON serializable`；
   - 编排失败后被降级到 single-shot。
2. 根因分析：
   - 将 LangChain `StructuredTool` 直接放入 JSON 序列化链路；
   - 规划阶段与执行阶段混用了“可执行工具对象”与“可序列化工具描述”。
3. 解决办法：
   - 统一改为 agent/tool-calling 路径处理工具，不再把工具对象直接 JSON 化；
   - 仅在需要展示/记录时使用可序列化描述。
4. 验证结果：
   - Planner/Executor 不再因 StructuredTool 序列化失败而中断。

**11. Agent 调用 400（messages 内容类型错误）**
1. 问题现象：
   - `BadRequestError: invalid type: sequence, expected a string`。
2. 根因分析：
   - MCP 工具返回内容中包含 list/dict，未统一为字符串消息体；
   - provider 在反序列化 messages 时拒绝非 string content。
3. 解决办法：
   - 在 `service/common/mcp_async_pool.py`、`service/common/langchain_tool_loader.py` 增加输出标准化；
   - 统一把工具消息内容转换为可安全序列化的字符串。
4. 验证结果：
   - agent.invoke 稳定，不再触发该 400。

**12. 任务失败后的下一条用户输入被误判为“补充消息”**
1. 问题现象：
   - 外层任务已失败，用户新输入却被当作旧任务补充，导致“重新规划 + 普通回复”双路径并发。
2. 根因分析：
   - 会话状态机缺少“失败终态隔离”；
   - 输入路由没有根据 run 终态切断补充链。
3. 解决办法：
   - 任务进入失败终态后，后续用户输入按“新问题”处理；
   - 仅在 `awaiting_user_input` 明确态才走补充链路。
4. 验证结果：
   - 失败后再次输入不会污染旧任务流程。

**13. 运行参数配置化（但仍有默认值争议）**
1. 本次已做：
   - 增加并接入 `MANUS_MAX_ROUNDS/MANUS_MAX_STEP_RETRIES/MANUS_MAX_FALLBACKS_PER_STEP/MANUS_MAX_REPLANS/MANUS_LOOP_WINDOW/MANUS_DRIFT_REVIEW_INTERVAL`；
   - `cycle` 默认走 `OrchestrationConfig.from_env()`。
2. 当前争议点（待继续）：
   - 目前实现仍保留代码默认值 fallback；
   - 目标是“完全依赖 `.env`，不做兜底”。
3. 下一步动作：
   - 将 `runtime.py` 改为 strict env 模式（缺失/非法直接报错），并同步 `.env.example`。

**14. 测试与回归**
1. 昨天补充/更新的关键测试：
   - `test/manus/manus_mvp_cycle_test.py`
   - `test/manus/llm_client_test.py`
   - `test/tool/tool_loader_test.py`
   - `test/tool/query_tickets_real_test.py`
2. 目的：
   - 覆盖 replan 注入、工具消息标准化、参数处理、实时事件链路等核心风险点。

**15. 昨天产出文档**
1. `md/manus_ws_realtime_改造方案.md`：
   - 沉淀 WS 协议、run.cancel、run.resume、事件补偿机制。
2. `md/process.md`（本节）：
   - 追加问题驱动的改造记录，便于后续排障和复盘。

## 2026-02-26（三）

今天执行了多轮对话 `P0` 的最小落地改造，重点是“补充消息准确回填 + 会话并发闸门 + 失败终态隔离 + 配置严格化”。

**1. P0-1：补充消息按槽位精确回填（不再全量灌槽位）**
1. 新增 `service/chat/store/slot_normalizer.py`：
   - 提供槽位 canonical 归一（同义槽位合并）
   - 提供槽位去重（按 canonical）
   - 提供“补充文本 -> 命中槽位”匹配
2. `service/chat/store/runtime_state.py` 改造：
   - `awaiting_slots/asked_slots/resolved_slots` 统一 canonical 化
   - `apply_user_supplement_to_awaiting_slots` 从“写入所有 awaiting”改为“仅写入命中槽位”
3. `manus/clarifier.py` 改造：
   - `confirmed_slots`、`missing_slots`、`question.slot` 全部 canonical 化后再去重/过滤
4. 结果：
   - 用户补“明天”只会命中日期槽位，不会误填城市槽位
   - 同义槽位（如“发车时间/出发时间”）不会重复追问

**2. P0-2：会话并发闸门（同 session 同时只跑一个任务）**
1. `service/chat/chat.py`：
   - 新增 `SessionBusyError`
   - 新增会话运行锁（`_ACTIVE_SESSION_RUNS` + `Lock`）
   - `handle_chat` 外层包裹并发闸门，保证 finally 释放
2. `api/chat.py`：
   - 捕获 `SessionBusyError`，返回 HTTP `409`
3. `api/manus_ws.py`：
   - `run.start` 前检查同 session 活跃 run，忙时返回 `run.error(code=SESSION_BUSY)`
   - `_build_run` 内部二次检查，防竞态
   - worker 捕获 `SessionBusyError` 并回传可识别错误码

**3. P0-3：失败终态隔离（只有 needs_user_input 才走 supplement）**
1. `service/chat/turn_goal.py`：
   - supplement 触发条件收敛为：`runtime_status == needs_user_input && awaiting_slots 非空`
   - 若 LLM/兜底误判为 supplement，但运行态不允许，则强制改为 `new_intent`
2. 结果：
   - 失败/中止后下一条输入不再误并入旧任务补充链

**4. P0-4：编排参数 strict env（无代码默认兜底）**
1. `manus/runtime.py`：
   - `from_env()` 改为必填读取，缺失/非法/越界直接抛 `RuntimeError`
2. `.env.example`：
   - 补充说明：6 个编排参数为 strict 必填
3. 结果：
   - 配置问题前置暴露，不再“静默 fallback”

**5. 测试回归**
1. 新增测试：
   - `test/chat/runtime_state_test.py`
   - `test/api/chat_api_test.py`
   - `test/manus/runtime_test.py`
2. 更新测试：
   - `test/chat/turn_goal_test.py`
   - `test/manus/clarifier_test.py`
3. 本地执行：
   - `pytest -q test/chat/runtime_state_test.py test/chat/turn_goal_test.py test/manus/clarifier_test.py test/api/chat_api_test.py test/manus/runtime_test.py`
   - `pytest -q test/api/message_api_test.py test/api/session_api_test.py test/manus/manus_mvp_cycle_test.py test/manus/llm_client_test.py`
   - 结果：全部通过（15 + 19）。

## 2026-02-28（六）

昨天（2026-02-28）主要完成了 AYA 与本地 Browser HITL 的端到端打通，并推进 Docker 化与前端交互改造。

**1. 核心目标与完成内容**
1. Browser 工具链整合：
   - 在 AYA 主链路中，默认注入并优先使用 `browser_session_start/browser_session_status/browser_session_control/browser_session_result`；
   - 工具入口统一到本地 `tool/local/browser_hitl_tool.py`，通过 `/api/browser-hitl/*` 与后端会话管理对接。
2. Docker 运行链路梳理：
   - 统一 `docker compose build app` + `docker compose up -d` 启动方式；
   - app 容器内集成 Xvfb + x11vnc + noVNC，浏览器可通过 noVNC 远程可视化操作。
3. 前端 Browser HITL 面板联调：
   - 增加 noVNC 入口与会话状态展示；
   - 支持“人工接管 / 恢复自动 / 停止 / 刷新状态”；
   - 面板改为从右侧滑入，并支持主界面挤压布局；
   - 新增侧边栏折叠按钮（隐藏/展开左侧任务栏）。

**2. 主要问题、根因与处理办法**
1. 问题：前端创建会话接口返回 `422 Unprocessable Entity`。
   - 根因：前端请求体与后端 `sessions` 入参结构不一致，且请求路径与 Browser HITL API 不匹配。
   - 处理：前端改为对接 `/api/browser-hitl/sessions` 及对应状态/控制接口，按后端 schema 发送与解析。
   - 结果：会话创建恢复正常（HTTP 200）。
2. 问题：任务执行完成后，右侧面板不弹出/结果未回传到对话区。
   - 根因：工具输出中的 Browser 会话信息（`session_id/status/novnc_url`）未被前端稳定提取与驱动 UI 状态。
   - 处理：统一 Browser 工具输出解析逻辑；前端收到 `tool.response` 后更新会话态并展示面板。
   - 结果：可看到实时 noVNC 画面与会话控制按钮。
3. 问题：右侧弹层存在上/下/右空白，浏览器区域未铺满，出现大块黑边和滚动条。
   - 根因：弹层容器与 iframe 高宽策略不一致，且 noVNC 画布与容器比例不匹配。
   - 处理：调整 Drawer 与 iframe 容器布局（去冗余内边距、固定可视区高度、右侧贴边）；noVNC 使用 `autoconnect=true&resize=scale&view_only=0`。
   - 结果：展示面积明显改善；黑边问题被收敛到“远端分辨率/比例”可控范围。
4. 问题：Browser 步骤未等待终态就被判结束，导致“任务提前完成/浏览器被中断”。
   - 根因：`browser_session_start` 后没有持续轮询到终态（`done/failed/stopped`）再返回。
   - 处理：在编排执行链路加入 `start -> result/status` 轮询等待机制，并提供超时与轮询间隔参数。
   - 结果：步骤按 Browser 会话终态收敛后再进入下一步。
5. 问题：Docker 环境下 Langfuse 无追踪、`session_id` 断链。
   - 根因：
     - `docker-compose.yml` 未完整透传 `LANGFUSE_*` 环境变量；
     - `.env` 写法存在 `KEY = "VALUE"` 形式，解析不稳定；
     - manus 规划/澄清/执行链路中部分 LLM 调用未透传 `session_id`。
   - 处理：
     - compose 增加 `LANGFUSE_PUBLIC_KEY/SECRET_KEY/BASE_URL/HOST`；
     - `langfuse_integration` 增加环境值清洗与 `BASE_URL/HOST` 兼容回退；
     - `session_id` 贯通到 `planner/clarifier/cycle/plan_act_flow/chat`。
   - 结果：容器内可识别 Langfuse 配置，追踪与会话维度对齐。
6. 问题：容器访问局域网 MySQL/Redis 时偶发连接丢失（`Connection closed by server` / `Lost connection`）。
   - 根因：容器网络到局域网服务链路在长连接场景下稳定性不足，连接池复用连接可能失效。
   - 处理：启用“失败后重连一次”策略，并补充连接池/超时参数（Redis 与 MySQL）用于稳定性调优。
   - 结果：短时抖动下请求可自动恢复，避免整轮任务直接失败。

**3. 过程决策与经验**
1. 前后端协议冲突时，优先“前端兼容后端”而不是反向改后端，避免破坏已有 API 语义。
2. Browser HITL 面板优先保证可用性（可见、可接管、可恢复），再做视觉细节微调。
3. Docker 场景下追踪系统（Langfuse）问题，优先检查三件事：env 透传、env 解析格式、`session_id` 贯通。

**4. 后续待办（从昨天延续）**
1. 继续收敛 noVNC 黑边（通过动态分辨率/视口同步进一步减少留白）。
2. 进一步限制 Planner 工具候选集合，避免在检索型步骤误选 `send_email` 等不相关工具。
3. 持续观察局域网 MySQL/Redis 连接稳定性，必要时增加更严格的健康检查与连接回收策略。

## 2026-03-01（日）

昨天（2026-03-01）是一次集中排障日，核心是“任务编排稳定性 + Browser HITL 终态控制 + Docker 观测链路修复”。

**1. 主要问题复盘（详细）**
1. 问题：Browser 步骤经常提前失败，报错 `browser session is not completed yet: status=running`。
   - 现象：
     - 浏览器侧仍在执行，编排侧却先判失败；
     - 任务出现“步骤未完成但流程已结束”的错觉。
   - 根因：
     - `browser_session_start` 之后的等待逻辑仍有超时门槛；
     - 会话还在 `running` 时就触发失败分支。
   - 解决办法：
     - 改造 `manus/llm_client.py`：`start -> status/result` 持续轮询，直到 `done/failed/stopped` 再返回；
     - 新增明确语义：`BROWSER_HITL_RESULT_TIMEOUT_SECONDS <= 0` 表示无限等待终态；
     - 超时场景输出结构化诊断信息（等待时长、超时阈值、session_id）。
   - 验证结果：
     - Browser 步骤不再因为中间态 `running` 提前中断；
     - 仅在真实终态或显式超时时收口。

2. 问题：重任务被错误拆成 1 步，出现“写完文件就任务完成”。
   - 现象：
     - 例如“用 html 写俄罗斯方块并在本地浏览器运行”被规划成单步；
     - 没有形成“生成代码 -> 写文件 -> 启服务 -> 浏览器验证”的闭环。
   - 根因：
     - Planner 对“开发+运行+验证”类复合任务缺少强制拆步规则；
     - LLM 规划在复杂目标下倾向最短路径。
   - 解决办法：
     - 在 `manus/planner.py` 增加网页开发并本地运行场景的强制多步模板；
     - 仅当满足关键词组合（html/web + build/写代码 + run/浏览器）时触发；
     - 步骤数受 `MANUS_MAX_STEPS` 约束。
   - 验证结果：
     - 此类任务稳定拆为 3-4 步；
     - 单步草率完成问题收敛。

3. 问题：工具选择跑偏，出现步骤建议 `send_email` 或所有步骤都回落到 `llm`。
   - 现象：
     - 与当前目标无关的工具被推荐；
     - 规划可读但执行不可落地。
   - 根因：
     - 工具分配兜底策略过于宽松；
     - 对工具白名单与安全兜底约束不足。
   - 解决办法：
     - Planner 工具分配改为 `generate_answer_with_tools` 注入 tool_specs；
     - 非法工具名不采纳，禁止“首工具兜底”误选高副作用工具；
     - 在可用浏览器工具时，优先浏览器兜底而非邮件类工具。
   - 验证结果：
     - 无关工具误选显著降低；
     - 步骤工具与目标一致性提升。

4. 问题：前端频繁出现“请求失败，请稍后重试”，WS 日志只见 `accepted -> open -> closed`。
   - 现象：
     - 页面提示失败，但后端未必崩溃；
     - 同会话下新请求可能立即被拒绝。
   - 根因：
     - WebSocket 首包超时/断线重连与 run 状态收口存在竞态；
     - 同 `session_id` 并发闸门触发 `SESSION_BUSY`；
     - 已存在 run 未终态时，新 run.start 会被拒绝。
   - 解决办法：
     - 保持同 session 单 run 的并发约束；
     - 前端按 run 状态处理重连/恢复，异常时回退 HTTP；
     - 终态收口统一由 `run.completed/run.error` 驱动，减少“假失败”提示。
   - 验证结果：
     - 可区分“真实失败”与“连接中断/会话繁忙”；
     - run 事件链路更可解释。

5. 问题：Docker 运行后 Langfuse 丢失，且 session 维度不连续。
   - 现象：
     - 本地开发可追踪，容器内无 trace 或 trace 断裂；
     - 某些编排子链路不带 session_id。
   - 根因：
     - compose 未完整透传 `LANGFUSE_*`；
     - 部分 LLM 调用链未统一传递 session_id；
     - 环境变量格式与读取逻辑不统一。
   - 解决办法：
     - `docker-compose.yml` 补齐 `LANGFUSE_PUBLIC_KEY/SECRET_KEY/BASE_URL/HOST`；
     - `session_id` 贯穿 planner/clarifier/cycle/chat；
     - Langfuse 集成层增加环境值清洗与 `BASE_URL/HOST` 兼容。
   - 验证结果：
     - Docker 环境可恢复 Langfuse 可观测性；
     - 会话维度追踪连续。

6. 问题：容器访问局域网 MySQL/Redis 偶发断连（`Lost connection` / `Connection closed by server`）。
   - 现象：
     - 长会话执行中断，run 事件持久化失败；
     - API 层出现短暂不可用。
   - 根因：
     - 局域网连接抖动 + 连接池复用失效连接；
     - 缺少失效连接快速回收与重试。
   - 解决办法：
     - DAO/API 侧增加“断连后短退避重试”；
     - 连接池失效时主动 `dispose/reconnect`；
     - 补充 MySQL/Redis 超时与保活参数。
   - 验证结果：
     - 短时网络抖动下可自动恢复，任务不中断率提升。

7. 问题：Browser HITL 前端面板出现黑边、空白区、滚动条、布局覆盖等体验问题。
   - 现象：
     - 右侧面板有上/下/右留白；
     - noVNC 画布被压缩到底部或出现大面积黑区；
     - 页面出现显眼滚动条。
   - 根因：
     - 抽屉容器与 iframe/noVNC 尺寸策略不一致；
     - 视口缩放参数与容器高度计算冲突。
   - 解决办法：
     - 面板统一为右侧滑出并挤压主内容，取消覆盖式弹层；
     - 去除多余 padding/margin，容器三边贴齐；
     - noVNC 统一 `autoconnect=true&resize=scale&view_only=0`；
     - 视觉层隐藏冗余滚动条并优化控制区布局。
   - 验证结果：
     - 交互可用性明显改善，人工接管路径稳定。

**2. 配置与代码收敛结果**
1. Docker 默认值与 `.env/.env.example` 对齐，关键参数（尤其 Browser 等待策略）避免“代码默认与运行时覆盖不一致”。
2. Planner、Executor、WS、前端面板四条链路都完成过一轮回归，重点覆盖：
   - 任务拆步合理性；
   - Browser 会话终态判断；
   - 工具选择正确性；
   - 失败可解释性（错误码/错误信息）。

**3. 昨天结束时的结论**
1. 系统已从“能跑通 demo”进入“可持续排障和可解释运行”的阶段。
2. 仍需持续优化的方向：
   - 前端 WS 断线重连体验（减少用户看到“请求失败”）；
   - Browser 步骤结果在多轮中的强一致传递（降低占位词残留风险）；
   - 局域网数据库在长任务下的稳定性监控与阈值告警。

## 2026-03-02（一）

昨天（2026-03-02）主要是“任务编排收敛 + 本地工具稳定性 + 文件产物可追踪 + 前端任务与文件体验重构”。

**1. 昨天完成的核心改动（按链路）**
1. 编排策略收敛（Planner/Runner）：
   - 将任务拆分器职责收敛为只产出步骤目标与完成判据，避免在规划阶段过度绑定工具参数；
   - 执行阶段统一向模型暴露可用工具，由模型在每一步自主选择；
   - 保留最大轮询次数配置（`.env` 中 `CHAT_TOOL_MAX_ROUNDS`）作为执行边界。
2. 本地工具链修复（bash/file）：
   - 重新梳理 `bash_tool` / `file_ops`，修复“命令不存在: cd”一类问题；
   - `bash_exec` 统一走 shell 语义，确保 `cd`、重定向、`&&` 等常见命令可执行；
   - 文件读写工具与会话上下文联动，输出结构包含可追踪路径信息。
3. Browser HITL 执行语义修正：
   - 明确 Browser 步骤终态收口（`done/failed/stopped`）后再判步骤完成；
   - 调整“本地文件打开”任务文本归一，降低 `tetris.html -> https://tetris.html` 误解析概率；
   - 修复“执行本地程序时错误登录外部站点（如 Replit）”的偏航路径。
4. 文件产物分层与恢复：
   - 文件写入从仅按 `session_id` 细化为 `session_id/run_id` 两级目录；
   - 会话重开时按消息历史恢复对应 run 的文件，并回挂到对应任务下；
   - 下载接口支持单文件/任务内文件列表/按 run 打包下载。
5. 前端交互与样式重构：
   - 右侧 Browser 面板改为挤压布局（非覆盖），支持侧栏收起；
   - 任务列表样式、新建任务样式、删除入口、折叠行为按新视觉稿调整；
   - 文件卡片支持按类型图标展示、点击预览、任务文件弹窗、下载 ZIP；
   - 对话消息展示去重边框样式，增加执行计时展示（秒级）。

**2. 主要问题、根因与对应解决办法（详细）**
1. 问题：接口 `POST /api/sessions` 持续 `422`。
   - 根因：前端请求体与后端 Browser HITL schema 不一致，且调用路径混用旧接口。
   - 解决：前端改为严格对齐 `/api/browser-hitl/*` 入参和响应字段。
   - 结果：会话创建恢复为 `200`，状态查询/控制链路可用。
2. 问题：Browser 步骤“浏览器还在跑，但任务先结束”。
   - 根因：`browser_session_start` 后未阻塞等待终态，`running` 中间态被提前收口。
   - 解决：执行器改为 `start -> status/result` 轮询，终态才结束步骤。
   - 结果：步骤完成判定与浏览器实际状态一致，不再提前结束。
3. 问题：工具建议跑偏到 `send_email` 或全步骤变成 `llm`。
   - 根因：工具分配约束过松，兜底策略会引入无关工具。
   - 解决：收紧步骤工具候选与兜底策略，优先对齐当前目标的本地工具集合。
   - 结果：与任务无关工具调用显著减少。
4. 问题：出现 `{"error":"命令不存在: cd"}`。
   - 根因：命令执行未走 shell 语义，`cd` 被当成独立可执行文件。
   - 解决：`bash_exec` 固化为 `bash -lc` 执行路径，兼容 shell 语法。
   - 结果：目录切换 + 复合命令可稳定执行。
5. 问题：本地浏览器任务黑屏/连接拒绝（`ERR_CONNECTION_REFUSED`）。
   - 根因：模型在 Browser 上下文里尝试“起 HTTP 服务”，导致服务实际未启动；同时 URL/文件路径归一不足。
   - 解决：区分职责：起服务用 `bash_background`，浏览器只负责导航验证；补充本地文件路径归一与兜底。
   - 结果：连接拒绝问题收敛，浏览器步骤可按预期访问本地页面。
6. 问题：用户手动取消后再次发送，前端直接“请求失败，请稍后重试”。
   - 根因：旧 run 状态未彻底切断，新请求误沿用旧链路。
   - 解决：重新进入消息时按新输入重建 run，并重新起 plan；保留会话级并发闸门。
   - 结果：取消后重提问可正常触发新任务。
7. 问题：`manus event rejected by reducer: waiting_user -> PLAN_CREATED`。
   - 根因：状态机收到与当前 run 状态不兼容的事件（事件时序/状态未对齐）。
   - 解决：收紧事件投递条件与 run 状态一致性检查，异常事件不污染主状态。
   - 结果：状态机误拒绝频率下降，事件链可解释性提升。
8. 问题：文件展示体验不连续（只下载、不预览；点“查看全部”直接跳页）。
   - 根因：文件面板与消息文件卡数据源未统一，缺少弹窗列表与预览动作分流。
   - 解决：统一文件元数据来源；“查看全部”改弹窗；单文件支持右侧文本预览；多文件支持 ZIP 下载。
   - 结果：文件链路从“可下载”升级到“可查看 + 可下载 + 可追踪”。
9. 问题：右侧挤压布局后出现多余滚动条、留白、对话被顶到页面顶部。
   - 根因：容器高度与滚动策略耦合，主区和侧栏的 `overflow` 配置冲突。
   - 解决：调整主容器/内容容器滚动归属，隐藏冗余滚动条并保留内容可滚动区。
   - 结果：布局稳定，视觉噪音降低。
10. 问题：Docker 内 Langfuse 追踪中断或缺失 `session_id`。
    - 根因：容器环境变量透传不完整 + 链路中部分调用未携带 `session_id/run_id`。
    - 解决：补齐 compose 环境变量透传，统一在 chat/manus/ws 链路传递 `session_id/run_id`。
    - 结果：追踪恢复，按会话/运行维度可定位问题。

**3. 昨天的关键经验（用于后续开发约束）**
1. 规划层不要过度承诺执行细节：Planner 负责“拆对步骤”，执行细节交给 Runner + 工具调用。
2. Browser 工具只做“页面交互与验证”，进程管理必须交给 bash 类工具，否则极易出现假启动。
3. 文件产物一定要带 `run_id`，否则同 session 多任务会发生文件串扰，历史回放无法准确归档。
4. 任何“请求失败”都应先区分：连接问题、并发闸门、状态机拒绝、真实工具失败；四类处理完全不同。

**4. 昨天收尾时的状态**
1. 编排链路已能支撑“同一会话多任务并行时序（串行执行）+ 结果分 run 归档”。
2. Browser HITL、文件面板、任务列表样式已进入可持续迭代阶段，主要风险从“能不能跑”转为“体验与稳定性细节”。
3. 待继续跟踪：
   - 本地服务自动探测端口策略（避免固定端口导致拒绝连接）；
   - WS 断线重连与 run 恢复的一致性边界；
   - 长会话下数据库连接池稳定性。

## 2026-03-03（二）

昨天（2026-03-03）主要集中在“任务数据可追踪 + 历史回显一致性 + Docker 外部服务接入稳定性”三条线，重点不是新功能扩展，而是把已有能力从“能跑”推进到“可复盘、可恢复、可定位问题”。

**1. 昨天完成的重点方向**
1. 任务维度持久化：
   - 明确同一 `session_id` 下会存在多个 `run_id`（每次新意图启动新 run）；
   - 增加 MySQL 侧 `session_id -> task_id(run_id)` 关联写入；
   - 消息表补充 `task_id`，使消息、任务、步骤可串联追踪。
2. 步骤进度落库与历史回填：
   - 设计并接入 Mongo `task_steps` 集合，记录步骤名、状态、完成判据、结果摘要；
   - 支持左侧历史任务切换时按 `session_id + 最新任务批次` 回填执行进度。
3. 文件产物链路收敛：
   - 文件写入按 `session_id/run_id` 分层归档，避免同会话多任务串文件；
   - 历史会话重开时可恢复对应任务文件并挂回任务卡片。
4. 外部 MCP（12306）容器化接入：
   - 明确 Docker 场景下推荐 HTTP 模式，而非 stdio；
   - 统一 AYA 到 12306 MCP 的跨宿主机访问路径。

**2. 主要问题、原因、解决办法与结果（详细）**
1. 问题：同一会话多任务时，文件归档混乱，历史回看时容易串任务。
   - 原因：早期仅按 `session_id` 归档，没有 `run_id` 这一层隔离。
   - 解决办法：改为 `session_id/run_id` 两级目录；同时在任务元数据里写入 run 关联。
   - 结果：同会话下多个任务文件可独立定位，历史回放不会错挂到其他任务。

2. 问题：点击左侧历史任务，任务卡片无法回填完整进度（只剩会话文本）。
   - 原因：步骤数据只存在运行时内存/WS 事件中，缺少可回放的持久化来源。
   - 解决办法：引入 Mongo `task_steps` 持久化，记录：`session_id/task_id(step批次)/step_name/step_status/completion_criteria/result_summary`；历史切换时读取“当前会话最新一批任务步骤”回填。
   - 结果：历史任务可恢复“任务完成态、步骤状态、完成判据、结果摘要”等核心信息。

3. 问题：Mongo 看起来“集合存在但没有数据”。
   - 原因：Docker 容器里用 `localhost:27017` 实际指向容器自身，不是宿主机 Mongo；且环境配置未完全对齐。
   - 解决办法：将容器访问地址改为 `host.docker.internal`（示例：`mongodb://host.docker.internal:27017/aya`），并检查 `.env` 注入与连接初始化日志。
   - 结果：写入链路恢复，任务步骤可在 Mongo 侧查询到。

4. 问题：新 run 创建后，`session_id` 与 `run_id(task_id)` 关系未持久化。
   - 原因：运行链路只在内存里维护 run，不落库会话-任务映射。
   - 解决办法：在新 run 初始化时写入 `chat_run_tasks`（保留同 session 多 run 历史，不覆盖旧记录）。
   - 结果：后续可按 session 拉取 run 历史，支持任务级回放与审计。

5. 问题：`chat_messages` 只能按会话看消息，无法按任务切片。
   - 原因：消息表缺少 `task_id(run_id)` 字段。
   - 解决办法：为 `chat_messages` 增加 `task_id` 并在消息写入时同步 run_id。
   - 结果：消息可按任务聚合，前端历史定位与后端排障效率提升。

6. 问题：Langfuse 在部分环境不希望写入，但代码层缺少统一开关。
   - 原因：追踪逻辑默认尝试接入，缺少环境开关统一控制。
   - 解决办法：增加 `.env` 开关控制 Langfuse 写入行为（开/关可切换）。
   - 结果：开发/测试/生产可按环境控制追踪，减少无效上报与噪音。

7. 问题：12306 MCP 按 stdio 配置在 Docker 内无法启动。
   - 原因：stdio 模式依赖容器内可执行 `uv` 与可访问 `cwd`；容器内既没有宿主机该路径，也可能没有对应运行时环境。
   - 解决办法：采用 HTTP 模式：
     - 宿主机启动 12306 MCP HTTP 服务（监听 `0.0.0.0:18081`）；
     - AYA 配置 `base_url=http://host.docker.internal:18081/mcp`；
     - 因 compose 未挂载源码，改配置后需 `docker compose build app && docker compose up -d app` 让容器生效。
   - 结果：AYA 容器可访问 12306 MCP 健康检查与 MCP 路径，服务可连通。

8. 问题：前端拆分 `App.vue` 后页面白屏，控制台报 `Cannot read properties of undefined (reading 'length')`。
   - 原因：组件拆分后部分列表状态初始化时机变化，模板直接读取未定义数组长度。
   - 解决办法：补齐默认值（空数组/空对象）并在模板层增加空值保护。
   - 结果：页面恢复可渲染，拆分后状态读取稳定。

9. 问题：任务回显里“方法调用/工具请求响应”信息过重，影响历史查看效率。
   - 原因：历史回填和实时调试展示共用同一渲染策略，信息层级未分离。
   - 解决办法：历史回填仅恢复核心进度信息（任务状态、步骤名、完成判据、结果摘要），不强制回填工具明细。
   - 结果：历史任务页可读性提升，关键进度信息更聚焦。

**3. 昨天的结论与后续建议**
1. 任务级数据模型已经明确：`session_id`（会话） + `run_id/task_id`（任务） + `step`（步骤）。后续功能尽量都围绕这个主键体系扩展，避免再回到“仅会话维度”。
2. Docker 接外部能力（Mongo/MCP）时，优先先验证“网络可达 + 配置注入 + 容器生效”三件事，再排代码逻辑。
3. 历史回显要坚持“调试信息”和“用户信息”分层：用户界面优先回填可读进度，调试明细放折叠区或日志。
