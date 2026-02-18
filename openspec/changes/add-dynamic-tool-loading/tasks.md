## 1. Implementation
- [ ] 扫描 `tool/local` 并构建本地工具注册表（name -> ToolSpec）。
- [ ] 解析 `tool/mcp` 配置并构建 MCP 服务注册表（server_id -> client/config）。
- [ ] 新增工具集合构建器：根据 `prompt_template.tools` 和 `prompt_template.mcp_servers` 生成本次工具列表。
- [ ] 在 chat 流程中注入工具集合（基于命中模板动态生效）。
- [ ] 为不可用工具/MCP 服务提供降级与日志。

## 2. Tests
- [ ] 本地工具注册表加载测试。
- [ ] MCP 配置加载测试。
- [ ] 模板工具集合构建测试（含缺失工具与降级场景）。
