"""browser_use WebSocket 服务端。

提供实时步骤事件 + 画面帧推送。
"""
from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

try:
    from browser_use import Agent
    from browser_use.browser.profile import BrowserProfile
    from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI
    _BROWSER_USE_IMPORT_ERROR: Exception | None = None
except Exception as exc:
    Agent = None
    BrowserProfile = None
    BrowserChatOpenAI = None
    _BROWSER_USE_IMPORT_ERROR = exc

from util.browser_use_schema import (
    build_extraction_schema,
    extract_structured_from_history,
    parse_structured_result,
)
from util.browser_use_ws_schema import DoneEvent, FrameEvent, StatusEvent, StepEvent

load_dotenv()

from api.chat import router as chat_router
from api.manus_ws import router as manus_ws_router
from api.message import router as message_router
from api.session import router as task_router

APP_TITLE = "browser_use_ws"
app = FastAPI(
    title=APP_TITLE,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)
app.include_router(task_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(message_router, prefix="/api")
app.include_router(manus_ws_router, prefix="/api")

DEFAULT_MODEL = os.getenv("BROWSER_USE_MODEL", "gpt-4o")
DEFAULT_BASE_URL = os.getenv("BROWSER_USE_BASE_URL") or os.getenv(
    "OPENAI_BASE_URL", "https://api.gpt.ge/v1/"
)
DEFAULT_API_KEY = os.getenv("BROWSER_USE_API_KEY") or os.getenv("OPENAI_API_KEY")
DEFAULT_HEADLESS = os.getenv("BROWSER_USE_HEADLESS", "true").lower() in (
    "1",
    "true",
    "yes",
)
DEFAULT_STEP_TIMEOUT = int(os.getenv("BROWSER_USE_STEP_TIMEOUT", "180"))
DEFAULT_MAX_STEPS = int(os.getenv("BROWSER_USE_MAX_STEPS", "200"))
DEFAULT_JSON_RETRIES = int(os.getenv("BROWSER_USE_JSON_MAX_RETRIES", "1"))


class StartRequest(BaseModel):
    """客户端下发的启动请求。"""

    type: str = Field(default="start")
    task: str = Field(description="任务描述")
    schema: dict | None = Field(default=None, description="JSON Schema（可选）")


async def _send_json(ws: WebSocket, payload: dict) -> None:
    await ws.send_text(json.dumps(payload, ensure_ascii=False))


@app.websocket("/ws/browser-use")
async def ws_browser_use(ws: WebSocket) -> None:
    await ws.accept()
    await _send_json(ws, StatusEvent(status="ready", message="connected").model_dump())

    try:
        if Agent is None or BrowserProfile is None or BrowserChatOpenAI is None:
            await _send_json(
                ws,
                StatusEvent(
                    status="error",
                    message=f"browser_use unavailable: {_BROWSER_USE_IMPORT_ERROR}",
                ).model_dump(),
            )
            return
        data = await ws.receive_json()
        req = StartRequest(**data)
        task = req.task
        extraction_schema = req.schema
        if not extraction_schema:
            # 无 schema 也允许，但不保证结构化输出
            extraction_schema = None

        await _send_json(
            ws, StatusEvent(status="running", message="task started").model_dump()
        )

        if extraction_schema is not None:
            task = (
                f"{task}\n\n"
                "请使用结构化抽取工具输出符合 schema 的 JSON。"
            )

        llm = BrowserChatOpenAI(
            model=DEFAULT_MODEL,
            api_key=DEFAULT_API_KEY,
            base_url=DEFAULT_BASE_URL,
        )
        profile = BrowserProfile(headless=DEFAULT_HEADLESS)

        last_err: Exception | None = None
        last_output = ""
        base_task = task

        for attempt in range(DEFAULT_JSON_RETRIES + 1):
            if attempt > 0:
                task = (
                    f"{base_task}\n\n"
                    "上一次输出无法解析为 JSON，请严格输出 JSON。\n"
                    f"错误信息：{last_err}\n"
                    f"上一次输出：{last_output}"
                )

            async def on_step(browser_state, model_output, step_no: int) -> None:
                step_event = StepEvent(
                    step=step_no,
                    url=getattr(browser_state, "url", None),
                    title=getattr(browser_state, "title", None),
                    thinking=getattr(model_output, "thinking", None),
                    next_goal=getattr(model_output, "next_goal", None),
                    actions=(
                        model_output.model_dump().get("action")
                        if hasattr(model_output, "model_dump")
                        else None
                    ),
                )
                await _send_json(ws, step_event.model_dump())

                # 发送画面帧（如果有）
                screenshot = getattr(browser_state, "screenshot", None)
                if screenshot:
                    frame_event = FrameEvent(
                        step=step_no,
                        image_base64=screenshot,
                        url=getattr(browser_state, "url", None),
                    )
                    await _send_json(ws, frame_event.model_dump())

            agent = Agent(
                task=task,
                llm=llm,
                browser_profile=profile,
                extraction_schema=extraction_schema,
                step_timeout=DEFAULT_STEP_TIMEOUT,
                register_new_step_callback=on_step,
            )

            history = await agent.run(max_steps=DEFAULT_MAX_STEPS)
            result_text = history.final_result() or ""
            try:
                if result_text:
                    result_data = parse_structured_result(result_text)
                else:
                    result_data = extract_structured_from_history(history)
            except Exception as exc:
                last_err = exc
                last_output = result_text
                continue

            await _send_json(ws, DoneEvent(result=result_data).model_dump())
            await _send_json(
                ws, StatusEvent(status="done", message="task finished").model_dump()
            )
            return

        await _send_json(
            ws,
            StatusEvent(
                status="error",
                message="No structured result found after retries.",
            ).model_dump(),
        )

    except WebSocketDisconnect:
        return
    except Exception as exc:
        await _send_json(
            ws,
            StatusEvent(status="error", message=str(exc)).model_dump(),
        )
