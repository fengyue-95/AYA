"""browser_use WebSocket 服务端。

提供实时步骤事件 + 画面帧推送。
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from tool.local.browser_use_tool import run_browser_use_task_async
from util.browser_use_ws_schema import DoneEvent, FrameEvent, StatusEvent, StepEvent
from api.chat import router as chat_router
from api.browser_use import router as browser_use_router
from api.playwright_agent import (
    PlaywrightAgentRequest,
    _load_browser_agent_module,
    _maybe_enrich_answer_with_llm,
    _make_openai_reasoner,
    _make_visual_reasoner,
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
app.include_router(browser_use_router, prefix="/api")
app.include_router(playwright_agent_router, prefix="/api")

class StartRequest(BaseModel):
    """客户端下发的启动请求。"""

    type: str = Field(default="start")
    task: str = Field(description="任务描述")
    schema: dict | None = Field(default=None, description="JSON Schema（可选）")
    start_url: str | None = Field(default=None, description="可选起始 URL")
    model: str | None = Field(default=None, description="可选模型名")
    base_url: str | None = Field(default=None, description="可选 OpenAI-compatible base_url")
    api_key: str | None = Field(default=None, description="可选 API key")
    headless: bool | None = Field(default=None, description="可选无头模式")
    step_timeout: int | None = Field(default=None, ge=1, le=1800, description="可选单步超时（秒）")
    max_steps: int | None = Field(default=None, ge=1, le=500, description="可选最大步数")
    json_max_retries: int | None = Field(default=None, ge=0, le=10, description="可选 JSON 重试次数")
    min_action_delay_seconds: float | None = Field(
        default=None, ge=0.0, le=10.0, description="可选每步最小缓冲时长（秒）"
    )
    max_action_delay_seconds: float | None = Field(
        default=None, ge=0.0, le=20.0, description="可选每步最大缓冲时长（秒）"
    )


class PlaywrightWsStartRequest(BaseModel):
    """Playwright Agent WebSocket 启动请求。"""

    type: str = Field(default="start")
    session_id: str | None = Field(default=None, description="可选会话 ID")
    langfuse_session_id: str | None = Field(default=None, description="可选 Langfuse 会话 ID")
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
    use_visual_som: bool = Field(default=False)
    qwen_model: str | None = Field(default=None)
    qwen_base_url: str | None = Field(default=None)
    qwen_api_key: str | None = Field(default=None)


async def _send_json(ws: WebSocket, payload: dict) -> None:
    await ws.send_text(json.dumps(payload, ensure_ascii=False))


@app.websocket("/ws/browser-use")
async def ws_browser_use(ws: WebSocket) -> None:
    await ws.accept()
    await _send_json(ws, StatusEvent(status="ready", message="connected").model_dump())

    try:
        data = await ws.receive_json()
        req = StartRequest(**data)
        await _send_json(
            ws, StatusEvent(status="running", message="task started").model_dump()
        )
        extraction_schema = req.schema if req.schema else None

        async def on_step(browser_state: Any, model_output: Any, step_no: int) -> None:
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

            screenshot = getattr(browser_state, "screenshot", None)
            if screenshot:
                frame_event = FrameEvent(
                    step=step_no,
                    image_base64=screenshot,
                    url=getattr(browser_state, "url", None),
                )
                await _send_json(ws, frame_event.model_dump())

        result = await run_browser_use_task_async(
            task=req.task,
            start_url=req.start_url,
            extraction_schema=extraction_schema,
            model=req.model,
            base_url=req.base_url,
            api_key=req.api_key,
            headless=req.headless,
            step_timeout=req.step_timeout,
            max_steps=req.max_steps,
            json_max_retries=req.json_max_retries,
            min_action_delay_seconds=req.min_action_delay_seconds,
            max_action_delay_seconds=req.max_action_delay_seconds,
            on_step=on_step,
        )
        await _send_json(ws, DoneEvent(result=result.get("result")).model_dump())
        await _send_json(
            ws, StatusEvent(status="done", message="task finished").model_dump()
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
            session_id=ws_req.session_id,
            langfuse_session_id=ws_req.langfuse_session_id,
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
            use_visual_som=ws_req.use_visual_som
            or os.getenv("PLAYWRIGHT_AGENT_USE_VISUAL_SOM", "false").strip().lower()
            in ("1", "true", "yes", "on")
            or bool((os.getenv("QWEN_API_KEY") or "").strip()),
            qwen_model=ws_req.qwen_model or os.getenv("QWEN_MODEL", "qwen3-omni-flash"),
            qwen_base_url=ws_req.qwen_base_url or os.getenv("QWEN_BASE_URL"),
            qwen_api_key=ws_req.qwen_api_key or os.getenv("QWEN_API_KEY"),
        )
        module = _load_browser_agent_module()
        resolved_start_url = _resolve_start_url(req_payload)
        # 预览帧使用 SoM 编号截图，帮助前端看到“模型当下可点击编号”。
        som_frame_observer = module.DOMObserver(
            viewport_only=True,
            max_elements=80,
            wait_network_idle=False,
            enable_set_of_mark=True,
        )
        if req_payload.scripted_actions:
            reasoner = module.ListReasoner(
                commands=req_payload.scripted_actions,
                fallback='ANSWER("scripted actions finished")',
            )
        else:
            if req_payload.use_visual_som:
                reasoner = _make_visual_reasoner(module, req_payload)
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
                som_observation = som_frame_observer.observe(page)
                if som_observation.som_image_base64:
                    _emit(
                        {
                            "type": "frame",
                            "step": record.step,
                            "image_base64": som_observation.som_image_base64,
                            "image_mime": "image/png",
                            "url": som_observation.url or record.after_url,
                        }
                    )
                    return
            except Exception:
                # SoM 渲染失败时降级为普通截图，不中断任务。
                pass

            try:
                image_bytes = page.screenshot(type="jpeg", quality=65, full_page=False)
                image_base64 = base64.b64encode(image_bytes).decode("ascii")
                _emit(
                    {
                        "type": "frame",
                        "step": record.step,
                        "image_base64": image_base64,
                        "image_mime": "image/jpeg",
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
                    enable_set_of_mark=req_payload.use_visual_som,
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
                if not req_payload.scripted_actions and response.answer:
                    response = _maybe_enrich_answer_with_llm(req_payload, response)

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
