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