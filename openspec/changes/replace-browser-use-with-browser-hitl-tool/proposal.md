# Change: Replace Legacy Browser-Use/Web-Search Chain with Browser HITL Local Tool

## Why
当前仓库仍保留旧的 browser-use WebSocket demo 与 web_search 测试残留。该链路与现有 Manus 实时编排入口不一致，且工具侧缺少可用于“人工接管验证码/登录”的标准化会话接口。

## What Changes
- 移除旧 browser-use service/ws/schema 与 web_search 残留测试引用。
- 新增 Browser HITL 会话服务（session start/status/control/result + events）。
- 新增本地工具集：`browser_session_start`、`browser_session_status`、`browser_session_control`、`browser_session_result`。
- 将 API 主入口从 `service.browser_use_ws:app` 切换为统一应用入口，并挂载新的 Browser HITL 路由。
- 更新启动脚本、环境变量模板与文档，反映新架构。
- 新增容器化交付：`Dockerfile`、`.dockerignore`、`docker-compose.yml`，支持一键启动 API + noVNC 栈。

## Impact
- Affected specs: `browser-hitl-tool` (new)
- Affected code: `service/*`, `api/*`, `tool/local/*`, `main.py`, `start.sh`, `README.md`, `test/*`, `.env.example`, `Dockerfile`, `docker-compose.yml`
- Behavior impact: 前端/工具侧不再依赖旧 `ws/browser-use` 协议，改为 Browser HITL 会话协议
