# AYA

前端访问：http://localhost:5174/

Swagger UI: http://<host>:<port>/docs
ReDoc: http://<host>:<port>/redoc
OpenAPI JSON: http://<host>:<port>/openapi.json

**Docker 启动（推荐，含 noVNC）**
cd /Users/fengyue/PycharmProjects/AYA
docker compose up --build

启动后：
- API: http://localhost:18000
- API Docs: http://localhost:18000/docs
- noVNC: http://localhost:16080/vnc.html

**前端启动**
cd /Users/fengyue/PycharmProjects/AYA/frontend

[//]: # (VITE_BACKEND_BASE_URL=http://127.0.0.1:18000 npm run dev -- --host 0.0.0.0 --port 5174)
VITE_BACKEND_BASE_URL=http://127.0.0.1:18000 npm run dev -- --host 0.0.0.0 --port 5174


**后端 debug**
cd /Users/fengyue/PycharmProjects/AYA/backend
python -m uvicorn service.app:app --host 0.0.0.0 --port 8000 --reload --log-level debug

AYA_APP_PORT=18000 python -m uvicorn service.app:app --host 0.0.0.0 --port 18000 --reload


docker compose build app
docker compose up -d --force-recreate app
