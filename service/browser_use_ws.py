"""browser_use WebSocket 服务端。

提供实时步骤事件 + 画面帧推送。
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from browser_use import Agent
from browser_use.browser.profile import BrowserProfile
from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI

from util.browser_use_schema import (
    build_extraction_schema,
    extract_structured_from_history,
    parse_structured_result,
)
from util.browser_use_ws_schema import DoneEvent, FrameEvent, StatusEvent, StepEvent
from api.chat import router as chat_router
from api.playwright_agent import (
    PlaywrightAgentRequest,
    _load_browser_agent_module,
    _make_openai_reasoner,
    _resolve_start_url,
    _synthesize_final_answer_heuristic,
    _synthesize_final_answer_with_llm,
    _to_response,
)
from api.session import router as task_router
from api.playwright_agent import router as playwright_agent_router

load_dotenv()

APP_TITLE = "browser_use_ws"
app = FastAPI(
    title=APP_TITLE,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)
app.include_router(task_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(playwright_agent_router, prefix="/api")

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


class PlaywrightWsStartRequest(BaseModel):
    """Playwright Agent WebSocket 启动请求。"""

    type: str = Field(default="start")
    goal: str = Field(description="任务目标")
    start_url: str | None = Field(default=None, description="可选起始 URL")
    search_fallback: bool = Field(default=True, description="未提供 start_url 时是否回退到搜索页")
    max_steps: int = Field(default=12, ge=1, le=100)
    headless: bool = Field(default=True)
    keep_window_open_seconds: int = Field(default=0, ge=0, le=600)
    use_stealth: bool = Field(default=True)
    use_human_like: bool = Field(default=True)
    min_action_delay_seconds: float = Field(default=1.0, ge=0.0, le=10.0)
    max_action_delay_seconds: float = Field(default=3.0, ge=0.0, le=20.0)
    user_agent: str | None = Field(default=None)
    cookies: list[dict[str, Any]] | None = Field(default=None)
    require_interaction_before_answer: bool = Field(default=True)
    min_successful_actions_before_answer: int = Field(default=1, ge=0, le=20)
    scripted_actions: list[str] | None = Field(default=None)
    llm_model: str | None = Field(default=None)
    llm_base_url: str | None = Field(default=None)
    llm_api_key: str | None = Field(default=None)


async def _send_json(ws: WebSocket, payload: dict) -> None:
    await ws.send_text(json.dumps(payload, ensure_ascii=False))


@app.websocket("/ws/browser-use")
async def ws_browser_use(ws: WebSocket) -> None:
    await ws.accept()
    await _send_json(ws, StatusEvent(status="ready", message="connected").model_dump())

    try:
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


@app.websocket("/ws/playwright-agent")
async def ws_playwright_agent(ws: WebSocket) -> None:
    """Playwright Agent 实时推送接口。

    推送消息类型：
    - status: ready/running/done/error
    - step: 单步动作执行结果
    - frame: 当前页面截图（base64）
    - done: 最终运行结果（与 /api/playwright-agent/run 响应结构一致）
    """
    await ws.accept()
    await _send_json(ws, StatusEvent(status="ready", message="connected").model_dump())
    streaming_enabled = True

    try:
        raw_data = await ws.receive_json()
        ws_req = PlaywrightWsStartRequest(**raw_data)
        req_payload = PlaywrightAgentRequest(
            goal=ws_req.goal,
            start_url=ws_req.start_url,
            search_fallback=ws_req.search_fallback,
            max_steps=ws_req.max_steps,
            headless=ws_req.headless,
            keep_window_open_seconds=ws_req.keep_window_open_seconds,
            use_stealth=ws_req.use_stealth,
            use_human_like=ws_req.use_human_like,
            min_action_delay_seconds=ws_req.min_action_delay_seconds,
            max_action_delay_seconds=ws_req.max_action_delay_seconds,
            user_agent=ws_req.user_agent,
            cookies=ws_req.cookies,
            require_interaction_before_answer=ws_req.require_interaction_before_answer,
            min_successful_actions_before_answer=ws_req.min_successful_actions_before_answer,
            scripted_actions=ws_req.scripted_actions,
            llm_model=ws_req.llm_model
            or os.getenv("PLAYWRIGHT_AGENT_MODEL", "gpt-4o-mini"),
            llm_base_url=ws_req.llm_base_url
            or os.getenv("PLAYWRIGHT_AGENT_BASE_URL")
            or os.getenv("OPENAI_BASE_URL"),
            llm_api_key=ws_req.llm_api_key
            or os.getenv("PLAYWRIGHT_AGENT_API_KEY")
            or os.getenv("OPENAI_API_KEY"),
        )
        module = _load_browser_agent_module()
        resolved_start_url = _resolve_start_url(req_payload)
        if req_payload.scripted_actions:
            reasoner = module.ListReasoner(
                commands=req_payload.scripted_actions,
                fallback='ANSWER("scripted actions finished")',
            )
        else:
            reasoner = _make_openai_reasoner(module, req_payload)

        min_actions = 0
        if (
            not req_payload.scripted_actions
            and req_payload.require_interaction_before_answer
        ):
            min_actions = req_payload.min_successful_actions_before_answer
        min_delay = req_payload.min_action_delay_seconds
        max_delay = req_payload.max_action_delay_seconds
        if max_delay < min_delay:
            max_delay = min_delay

        await _send_json(
            ws,
            StatusEvent(status="running", message="task started").model_dump(),
        )

        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        def _emit(payload: dict[str, Any]) -> None:
            if not streaming_enabled:
                return
            loop.call_soon_threadsafe(event_queue.put_nowait, payload)

        def _on_step(record: Any, page: Any) -> None:
            _emit(
                {
                    "type": "step",
                    "step": record.step,
                    "command": record.command,
                    "action": record.action.compact(),
                    "success": record.success,
                    "message": record.message,
                    "page_changed": record.page_changed,
                    "before_url": record.before_url,
                    "after_url": record.after_url,
                    "reflection_hint_used": record.reflection_hint_used,
                }
            )

            try:
                image_bytes = page.screenshot(
                    type="jpeg",
                    quality=65,
                    full_page=False,
                )
                image_base64 = base64.b64encode(image_bytes).decode("ascii")
                _emit(
                    {
                        "type": "frame",
                        "step": record.step,
                        "image_base64": image_base64,
                        "url": record.after_url,
                    }
                )
            except Exception:
                # 截图失败不影响主流程，继续推送后续步骤即可。
                pass

        async def _run_agent() -> None:
            try:
                run_result = await asyncio.to_thread(
                    module.run_agent_with_playwright,
                    goal=req_payload.goal,
                    reasoner=reasoner,
                    start_url=resolved_start_url,
                    headless=req_payload.headless,
                    max_steps=req_payload.max_steps,
                    keep_window_open_seconds=req_payload.keep_window_open_seconds,
                    min_successful_actions_before_answer=min_actions,
                    step_callback=_on_step,
                    use_stealth=req_payload.use_stealth,
                    use_human_like=req_payload.use_human_like,
                    min_action_delay_seconds=min_delay,
                    max_action_delay_seconds=max_delay,
                    user_agent=req_payload.user_agent,
                    cookies=req_payload.cookies,
                )
                response = _to_response(run_result)
                if (
                    response.status == "max_steps"
                    and not response.answer
                    and not req_payload.scripted_actions
                ):
                    fallback_answer = _synthesize_final_answer_with_llm(
                        req_payload,
                        response,
                    )
                    if not fallback_answer:
                        fallback_answer = _synthesize_final_answer_heuristic(
                            req_payload,
                            response,
                        )
                    if fallback_answer:
                        response = response.model_copy(
                            update={
                                "status": "completed_fallback",
                                "answer": fallback_answer,
                            }
                        )

                _emit({"type": "done", "result": response.model_dump()})
                _emit(StatusEvent(status="done", message="task finished").model_dump())
            except Exception as exc:
                _emit(StatusEvent(status="error", message=str(exc)).model_dump())
            finally:
                _emit({"type": "__end__"})

        runner = asyncio.create_task(_run_agent())
        while True:
            event = await event_queue.get()
            if event.get("type") == "__end__":
                break
            await _send_json(ws, event)
        await runner
    except WebSocketDisconnect:
        streaming_enabled = False
        return
    except Exception as exc:
        await _send_json(
            ws,
            StatusEvent(status="error", message=str(exc)).model_dump(),
        )
