# AYA

前端访问：http://localhost:5173/


Swagger UI: http://<host>:<port>/docs
ReDoc: http://<host>:<port>/redoc
OpenAPI JSON: http://<host>:<port>/openapi.json


**前端启动**
cd /Users/fengyue/PycharmProjects/AYA/frontend
npm run dev -- --host 0.0.0.0 --port 5173

**后端debug**
python -m uvicorn service.browser_use_ws:app --host 0.0.0.0 --port 8000 --reload --log-level debug

**browser-use 网页操控（HTTP）**
```bash
curl -X POST http://127.0.0.1:8000/api/browser-use/run \
  -H "Content-Type: application/json" \
  -d '{
    "task": "提取页面中的 Playwright 安装步骤",
    "start_url": "https://playwright.dev/docs/intro",
    "headless": true,
    "max_steps": 20
  }'
```

**browser-use 网页操控（WebSocket 实时）**
- 连接地址：`ws://127.0.0.1:8000/ws/browser-use`
- 首包发送：
```json
{
  "type": "start",
  "task": "打开页面并提取安装步骤"
}
```
