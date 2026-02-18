# Change: Dynamic Tool Loading Per Prompt Template

## Why
当前工具集是静态配置，无法按业务域/模板动态切换。本改动允许在 chat 流程中基于 `prompt_templates.tools` 与 `prompt_templates.mcp_servers` 动态加载本次可用工具集合，支持本地工具与 MCP 服务的混合编排。

## What Changes
- 新增本地工具注册表（`tool/local` 统一发现与加载）。
- 新增 MCP 服务配置加载器（`tool/mcp` 统一发现与加载）。
- Chat 流程在命中 `prompt_template` 后动态构建工具集合并注入 LLM 调用。
- 增加单元测试覆盖：本地工具加载、MCP 配置加载、模板工具集合构建、异常降级。

## Impact
- Affected specs: `prompt-storage`
- Affected code: `service/chat/*`, `tool/local/*`, `tool/mcp/*`, 新增 tool 注册/加载模块
