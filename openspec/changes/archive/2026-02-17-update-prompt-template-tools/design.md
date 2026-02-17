# Design: Prompt Template Tools Metadata

## Decisions
- Store `tools` and `mcp_servers` as JSON columns containing arrays of strings.
- Keep columns nullable to preserve backward compatibility.
