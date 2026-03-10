# Change: Add Tool Summary Debug API

## Why
当前 `build_langchain_toolset()` 已能构建完整的 LangChain Tool，但排查问题时主要只能从日志里看到工具名，不方便直接查看工具说明、必填参数、可选参数和输入 schema。需要一个稳定的调试接口，按指定 `tool_names` 和 `mcp_servers` 返回完整工具摘要。

## What Changes
- 新增一个调试 API，用于返回本地工具、MCP 工具和合并后的工具摘要。
- 工具摘要包含 `name`、`description`、必填参数、可选参数、参数列表和原始 `input_schema`。
- 复用现有 `build_langchain_toolset()` 与工具摘要提取逻辑，不引入新的工具发现协议。

## Impact
- Affected specs: `debug-api`
- Affected code: `api/mcp.py`, `service/common/langchain_tool_loader.py`, `test/api/mcp_api_test.py`
