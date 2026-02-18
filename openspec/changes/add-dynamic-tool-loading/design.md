# Design: Dynamic Tool Loading

## Overview
在 chat 过程中，根据命中的 `prompt_template` 动态构建本次可用工具集合。工具来源包括：
- 本地工具：`tool/local`
- MCP 服务：`tool/mcp`

## Data Flow
1. `handle_chat` 命中模板。
2. 读取 `template.tools` 与 `template.mcp_servers`。
3. 调用 ToolLoader：
   - 本地工具 registry 中挑选。
   - MCP 服务 registry 中加载并过滤工具列表。
4. 合并工具并注入 LLM 调用（仅本次请求生效）。

## Local Tool Registry
- 启动时扫描 `tool/local`：
  - 每个工具模块导出 `ToolSpec`（name/description/input_schema/handler）。
  - 注册表缓存，运行时只读。

## MCP Service Registry
- 读取 `tool/mcp` 下的服务配置：
  - `server_id`, `base_url`, `auth`, `timeout`, `tool_allowlist`
- 调用时根据 `mcp_servers` 选择服务，并按 allowlist 过滤工具。

## Fallback & Safety
- 工具或 MCP 服务不存在：跳过并记录日志。
- MCP 服务不可用：跳过并降级，不阻塞主链路。
- 工具集合为空：LLM 走无工具模式。

## Observability
- 记录命中模板、加载工具数量、跳过原因。
