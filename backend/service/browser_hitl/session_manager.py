"""Browser HITL 会话管理器。

职责概览：
1. 维护 browser-use 任务的会话生命周期（创建、运行、停止、失败、完成）。
2. 提供内存态会话存储与并发安全读写（基于 asyncio.Lock）。
3. 提供轻量事件发布/订阅机制，供 API / WebSocket 实时推送状态。
4. 管理 browser-use Agent 的启动参数、模型选择与异常兜底。

说明：
- 当前实现是“进程内内存态会话管理”，服务重启后会话不会保留。
- 人工接管（human_mode）由 API 层控制，本模块负责状态记录与事件分发。
"""
from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

try:
    # 导入 browser-use 主体；若环境缺依赖，后续会在 run_agent 中走失败分支。
    from browser_use import Agent, BrowserProfile
except Exception as exc:  # pragma: no cover - import guard
    Agent = None
    BrowserProfile = None
    _BROWSER_USE_IMPORT_ERROR = exc
else:
    _BROWSER_USE_IMPORT_ERROR = None

try:
    # DeepSeek 适配器是可选依赖：只有 provider=deepseek 时才会使用。
    from browser_use.llm import ChatDeepSeek
except Exception:  # pragma: no cover - optional provider
    ChatDeepSeek = None

try:
    # OpenAI 兼容适配器也是可选依赖：用于非 deepseek provider。
    from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI
except Exception:  # pragma: no cover - optional provider
    BrowserChatOpenAI = None


DEFAULT_SYSTEM_MESSAGE = """
You are running in a semi-automatic mode.
If the page requires CAPTCHA, MFA, login, or other human verification:
1) Stop making risky actions.
2) Wait for the user to complete verification in the interactive browser.
3) Then continue from the current page state.
""".strip()


# 统一定义“终态”，便于前后端一致判断会话是否结束。
TERMINAL_STATUSES = {"done", "failed", "stopped"}


def utc_now_iso() -> str:
    """返回 UTC ISO8601 时间戳字符串。"""
    return datetime.now(timezone.utc).isoformat()


def env_bool(name: str, default: bool) -> bool:
    """读取布尔环境变量，支持 1/true/yes/on，异常时回退默认值。"""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    """读取整型环境变量，转换失败时回退默认值。"""
    value = os.getenv(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    """读取浮点环境变量，转换失败时回退默认值。"""
    value = os.getenv(name)
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass
class SessionRuntime:
    """单个 Browser HITL 会话的运行时快照。

    字段说明：
    - session_id/task: 会话标识与原始任务指令。
    - status: idle/running/waiting_human/done/failed/stopped 等状态。
    - result/error: 终态结果或错误信息。
    - worker: 后台执行任务（asyncio.Task），用于取消/状态判断。
    - logs: 最近状态变更日志（用于 UI 调试展示）。
    - subscribers: WebSocket 订阅队列集合。
    """
    session_id: str
    task: str
    status: str = "idle"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    result: str | None = None
    error: str | None = None
    stop_requested: bool = False
    human_mode: bool = False
    worker: asyncio.Task | None = None
    logs: list[str] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        """序列化为 API 输出结构。

        为避免日志无限增长导致响应过大，仅返回最近 200 条日志。
        """
        return {
            "session_id": self.session_id,
            "task": self.task,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "result": self.result,
            "error": self.error,
            "human_mode": self.human_mode,
            "logs": self.logs[-200:],
        }


class SessionManager:
    """Browser HITL 会话管理核心。

    设计要点：
    - 会话存储在 `_sessions`（进程内字典）；
    - 对会话字典的增删改查使用 `_lock` 保证协程并发安全；
    - 会话事件通过 publish/subscribe 推送到 WebSocket 层。
    """

    def __init__(self) -> None:
        # 进程内会话表：key=session_id，value=SessionRuntime
        self._sessions: dict[str, SessionRuntime] = {}
        # 保护 _sessions 的并发访问，避免同一时刻读写竞态。
        self._lock = asyncio.Lock()

    async def create(self, task: str) -> SessionRuntime:
        """创建新会话并发布 session.created 事件。"""
        session = SessionRuntime(session_id=str(uuid.uuid4()), task=task)
        async with self._lock:
            self._sessions[session.session_id] = session
        await self.publish(
            session,
            "session.created",
            {"task": task, "status": session.status},
        )
        return session

    async def list(self) -> list[dict[str, Any]]:
        """列出全部会话（按创建时间倒序）。"""
        async with self._lock:
            sessions = list(self._sessions.values())
        sessions.sort(key=lambda item: item.created_at, reverse=True)
        return [session.to_dict() for session in sessions]

    async def get(self, session_id: str) -> SessionRuntime:
        """按 session_id 获取会话，不存在时抛 404。"""
        async with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return session

    async def transition(self, session: SessionRuntime, status: str, note: str) -> None:
        """执行状态迁移并广播 session.status 事件。

        约定：
        - 状态迁移统一走此方法，确保 updated_at / logs / publish 一致。
        """
        session.status = status
        session.updated_at = utc_now_iso()
        session.logs.append(f"{session.updated_at} {note}")
        await self.publish(
            session,
            "session.status",
            {
                "status": status,
                "note": note,
                "result": session.result,
                "error": session.error,
            },
        )

    async def publish(self, session: SessionRuntime, event_type: str, payload: dict[str, Any]) -> None:
        """向订阅者广播事件。

        细节：
        - 每个订阅者是一个 asyncio.Queue；
        - 使用 put_nowait，避免慢消费者阻塞主流程；
        - 队列满则判定为陈旧订阅并剔除。
        """
        event = {
            "type": event_type,
            "timestamp": utc_now_iso(),
            "session_id": session.session_id,
            "payload": payload,
        }
        stale_queues: list[asyncio.Queue] = []
        for queue in list(session.subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                stale_queues.append(queue)
        for queue in stale_queues:
            session.subscribers.discard(queue)

    async def subscribe(self, session_id: str) -> tuple[SessionRuntime, asyncio.Queue]:
        """为指定会话创建订阅队列并挂载到会话上。"""
        session = await self.get(session_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        session.subscribers.add(queue)
        return session, queue

    async def unsubscribe(self, session: SessionRuntime, queue: asyncio.Queue) -> None:
        """取消订阅：从会话订阅集合移除队列。"""
        session.subscribers.discard(queue)

    def _build_llm(self) -> Any:
        """按环境变量构建 browser-use 所需 LLM 实例。

        provider 规则：
        - deepseek: 使用 ChatDeepSeek，依赖 DEEPSEEK_API_KEY。
        - 其他值: 使用 OpenAI 兼容适配器，依赖 BROWSER_HITL_API_KEY 或 OPENAI_API_KEY。
        """
        # provider = os.getenv("BROWSER_HITL_LLM_PROVIDER", "").strip().lower()
        #
        # if provider == "deepseek":
        #     if ChatDeepSeek is None:
        #         raise RuntimeError("browser-use ChatDeepSeek is unavailable")
        #     deepseek_api_key = os.getenv("DEEPSEEK_API_KEY")
        #     if not deepseek_api_key:
        #         raise RuntimeError("DEEPSEEK_API_KEY is not set")
        #     return ChatDeepSeek(
        #         base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
        #         model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        #         api_key=deepseek_api_key,
        #     )
        #
        # if BrowserChatOpenAI is None:
        #     raise RuntimeError("browser-use ChatOpenAI is unavailable")

        api_key = os.getenv("BROWSER_HITL_API_KEY")
        if not api_key:
            raise RuntimeError("BROWSER_HITL_API_KEY is not set")

        return BrowserChatOpenAI(
            base_url=os.getenv("BROWSER_HITL_BASE_URL"),
            model=os.getenv("BROWSER_HITL_MODEL"),
            api_key=api_key,
        )

    async def run_agent(self, session: SessionRuntime) -> None:
        """执行 Browser HITL 主流程（会话后台工作协程）。

        状态机路径：
        - 启动成功：idle -> running -> done
        - 主动取消：running -> stopped
        - 异常失败：running -> failed
        """
        if Agent is None or BrowserProfile is None:
            # 缺少 browser-use 依赖时，直接标记失败并携带导入错误信息。
            await self.transition(
                session,
                "failed",
                f"browser-use unavailable: {_BROWSER_USE_IMPORT_ERROR}",
            )
            return

        try:
            # 标记开始运行，供前端展示“执行中”。
            await self.transition(session, "running", "agent started")

            llm = self._build_llm()

            # 浏览器窗口与模式参数（优先从环境变量读取）。
            browser_window_width = env_int("BROWSER_HITL_WINDOW_WIDTH", 1920)
            browser_window_height = env_int("BROWSER_HITL_WINDOW_HEIGHT", 1080)
            fast_mode = env_bool("BROWSER_HITL_FAST_MODE", True)

            # fast_mode 下默认更激进（更短等待），追求速度但稳定性可能降低。
            wait_between_actions = env_float(
                "BROWSER_HITL_WAIT_BETWEEN_ACTIONS",
                0.03 if fast_mode else 0.1,
            )
            wait_for_network_idle = env_float(
                "BROWSER_HITL_WAIT_FOR_NETWORK_IDLE",
                0.2 if fast_mode else 0.5,
            )
            minimum_wait_page_load = env_float(
                "BROWSER_HITL_MIN_PAGE_LOAD_WAIT",
                0.1 if fast_mode else 0.25,
            )

            # BrowserProfile 直接影响页面可操作性与稳定性。
            profile_kwargs: dict[str, Any] = {
                "headless": False,
                "window_size": {"width": browser_window_width, "height": browser_window_height},
                "args": ["--start-maximized"],
                # 每个会话单独 user_data_dir，避免多会话 cookie / localStorage 互相污染。
                "user_data_dir": f"/tmp/browser-hitl-{session.session_id}",
                "minimum_wait_page_load_time": minimum_wait_page_load,
                "wait_for_network_idle_page_load_time": wait_for_network_idle,
                "wait_between_actions": wait_between_actions,
                "highlight_elements": not fast_mode,
                "enable_default_extensions": not fast_mode,
            }
            chrome_path = os.getenv("CHROME_PATH")
            if chrome_path and os.path.exists(chrome_path):
                # 当容器内存在指定浏览器路径时，显式指定执行文件。
                profile_kwargs["executable_path"] = chrome_path

            # Agent 策略参数：动作步长、总步数、思考/规划/裁判开关。
            max_actions_per_step = env_int(
                "BROWSER_HITL_MAX_ACTIONS_PER_STEP",
                8 if fast_mode else 5,
            )
            max_steps = env_int("BROWSER_HITL_MAX_STEPS", 80)
            use_thinking = env_bool(
                "BROWSER_HITL_USE_THINKING",
                False if fast_mode else True,
            )
            enable_planning = env_bool(
                "BROWSER_HITL_ENABLE_PLANNING",
                False if fast_mode else True,
            )
            use_judge = env_bool(
                "BROWSER_HITL_USE_JUDGE",
                False if fast_mode else True,
            )

            agent = Agent(
                task=session.task,
                llm=llm,
                # 开启视觉能力：用于更可靠识别复杂页面元素。
                use_vision=True,
                extend_system_message=DEFAULT_SYSTEM_MESSAGE,
                browser_profile=BrowserProfile(**profile_kwargs),
                max_actions_per_step=max_actions_per_step,
                use_thinking=use_thinking,
                enable_planning=enable_planning,
                use_judge=use_judge,
            )

            await self.publish(
                session,
                "agent.info",
                {
                    "message": (
                        "If blocked by CAPTCHA/MFA, switch to human mode, "
                        "operate in noVNC, then resume auto mode."
                    )
                },
            )

            history = await agent.run(max_steps=max_steps)
            final_result = history.final_result()
            # final_result 为空时兜底序列化 history，避免结果丢失。
            session.result = final_result if final_result else str(history)
            session.updated_at = utc_now_iso()
            await self.transition(session, "done", "agent finished")
        except asyncio.CancelledError:
            # 外部 stop 触发 cancel，归类为 stopped（不是 failed）。
            session.updated_at = utc_now_iso()
            await self.transition(session, "stopped", "agent cancelled")
        except Exception as exc:  # noqa: BLE001
            # 任意未捕获异常都归为 failed，并记录错误详情供排障。
            session.error = str(exc)
            session.updated_at = utc_now_iso()
            await self.transition(session, "failed", f"agent failed: {exc}")


# 全局单例：由 API 层直接引用。
manager = SessionManager()
