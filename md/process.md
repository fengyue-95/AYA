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
