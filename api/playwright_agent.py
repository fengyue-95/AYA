"""Playwright 浏览器 Agent API（不依赖 browser-use）。

接口职责：
1. 暴露统一 HTTP 入口，触发本地 Playwright Agent 执行。
2. 支持两种决策模式：
   - scripted_actions：固定动作序列（调试/回放）
   - LLM reasoner：动态决策（线上任务）
3. 将内部运行结果转换成稳定的 API 响应结构。
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
from typing import Any
from urllib.parse import quote_plus

from fastapi import APIRouter, HTTPException
from openai import OpenAI
from pydantic import BaseModel, Field


router = APIRouter()
_BROWSER_AGENT_MODULE_NAME = "aya_playwright_browser_agent"


class PlaywrightAgentRequest(BaseModel):
    """运行请求体。"""

    goal: str = Field(description="Agent goal in natural language")
    start_url: str | None = Field(
        default=None,
        description="初始 URL（可选，不传时可走 search_fallback）",
    )
    search_fallback: bool = Field(
        default=True,
        description="未提供 start_url 时，是否自动从搜索页起步",
    )
    max_steps: int = Field(default=12, ge=1, le=100, description="Maximum loop steps")
    headless: bool = Field(default=True, description="Run browser headless or not")
    keep_window_open_seconds: int = Field(
        default=0,
        ge=0,
        le=600,
        description="有头模式下执行完成后额外保留窗口的秒数",
    )
    use_stealth: bool = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_USE_STEALTH", "true").strip().lower()
        in ("1", "true", "yes", "on"),
        description="是否启用 playwright-stealth 以降低自动化指纹暴露风险",
    )
    use_human_like: bool = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_USE_HUMAN_LIKE", "true").strip().lower()
        in ("1", "true", "yes", "on"),
        description="是否启用随机化节奏与随机偏移点击，模拟真人操作",
    )
    min_action_delay_seconds: float = Field(
        default_factory=lambda: float(os.getenv("PLAYWRIGHT_AGENT_MIN_ACTION_DELAY_SECONDS", "1.0")),
        ge=0.0,
        le=10.0,
        description="动作前最小随机等待秒数（human-like 模式）",
    )
    max_action_delay_seconds: float = Field(
        default_factory=lambda: float(os.getenv("PLAYWRIGHT_AGENT_MAX_ACTION_DELAY_SECONDS", "3.0")),
        ge=0.0,
        le=20.0,
        description="动作前最大随机等待秒数（human-like 模式）",
    )
    user_agent: str | None = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_USER_AGENT"),
        description="可选自定义 User-Agent；为空时自动构造与本地 Chromium 版本匹配的 UA",
    )
    cookies: list[dict[str, Any]] | None = Field(
        default=None,
        description="可选预置 Cookie 列表（Playwright add_cookies 格式）",
    )
    require_interaction_before_answer: bool = Field(
        default=True,
        description="是否要求至少执行若干页面操作后才能给出 ANSWER（仅 LLM 模式生效）",
    )
    min_successful_actions_before_answer: int = Field(
        default=1,
        ge=0,
        le=20,
        description="在允许 ANSWER 前至少需要多少次成功动作（仅 LLM 模式生效）",
    )
    scripted_actions: list[str] | None = Field(
        default=None,
        description="Optional deterministic action list for testing/debugging",
    )
    llm_model: str = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_MODEL", "gpt-4o-mini"),
        description="LLM model used for reasoning when scripted_actions is empty",
    )
    llm_base_url: str | None = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_BASE_URL")
        or os.getenv("OPENAI_BASE_URL"),
        description="OpenAI-compatible base URL",
    )
    llm_api_key: str | None = Field(
        default_factory=lambda: os.getenv("PLAYWRIGHT_AGENT_API_KEY")
        or os.getenv("OPENAI_API_KEY"),
        description="OpenAI-compatible API key",
    )


class PlaywrightAgentStep(BaseModel):
    """单步执行记录（响应中的 history 项）。"""

    step: int
    command: str
    action: str
    success: bool
    message: str
    page_changed: bool
    before_url: str
    after_url: str
    reflection_hint_used: bool


class PlaywrightAgentResponse(BaseModel):
    """接口响应体。"""

    status: str
    answer: str | None
    steps: int
    history: list[PlaywrightAgentStep]
    negative_memory: list[str]


class PlaywrightObserveRequest(BaseModel):
    """页面观察请求体。"""

    start_url: str = Field(description="需要观察的页面 URL")
    headless: bool = Field(default=True, description="是否无头模式启动浏览器")
    viewport_only: bool = Field(
        default=True,
        description="是否仅返回当前视口内的可交互元素",
    )
    max_elements: int = Field(
        default=80,
        ge=1,
        le=500,
        description="最多返回多少个可交互元素",
    )
    wait_network_idle: bool = Field(
        default=True,
        description="观察前是否等待 networkidle",
    )
    wait_timeout_ms: int = Field(
        default=5000,
        ge=1,
        le=60000,
        description="等待超时时间（毫秒）",
    )


class ObservedElement(BaseModel):
    """单个可交互元素。"""

    id: str
    tag: str
    text: str
    placeholder: str
    role: str
    disabled: bool
    in_viewport: bool


class PlaywrightObserveResponse(BaseModel):
    """页面观察响应体。"""

    url: str
    title: str
    element_count: int
    elements: list[ObservedElement]


def _load_browser_agent_module():
    """从本地文件加载浏览器 Agent 模块。

    不能直接 `import playwright.browser_agent`，原因：
    - 项目目录名也叫 `playwright`
    - 同时环境里可能安装了官方 `playwright` 包
    - 直接 import 存在命名冲突风险
    因此这里使用按文件路径动态加载，显式隔离命名空间。
    """
    root_dir = Path(__file__).resolve().parents[1]
    module_path = root_dir / "playwright" / "browser_agent.py"
    if not module_path.exists():
        raise RuntimeError(f"browser_agent module not found: {module_path}")

    cached = sys.modules.get(_BROWSER_AGENT_MODULE_NAME)
    if cached is not None and getattr(cached, "__file__", "") == str(module_path):
        return cached

    spec = importlib.util.spec_from_file_location(_BROWSER_AGENT_MODULE_NAME, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module: {module_path}")
    module = importlib.util.module_from_spec(spec)
    # 关键：dataclass 在解析注解时会通过 sys.modules 查找模块；
    # 如果未提前注册，可能出现 `'NoneType' object has no attribute '__dict__'`。
    sys.modules[_BROWSER_AGENT_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        # 加载失败时回滚注册，避免后续命中半初始化模块。
        sys.modules.pop(_BROWSER_AGENT_MODULE_NAME, None)
        raise
    return module


def _make_openai_reasoner(module: Any, req: PlaywrightAgentRequest):
    """构建基于 OpenAI 兼容接口的决策器。"""
    if not req.llm_api_key:
        # 没有 scripted_actions 时，必须有 LLM key 才能继续。
        raise HTTPException(
            status_code=400,
            detail="llm_api_key is required when scripted_actions is not provided",
        )

    client = OpenAI(api_key=req.llm_api_key, base_url=req.llm_base_url)
    fallback_env = os.getenv("PLAYWRIGHT_AGENT_MODEL_FALLBACKS", "").strip()
    fallback_models = [item.strip() for item in fallback_env.split(",") if item.strip()]

    def _is_unknown_model_error(exc: Exception) -> bool:
        text = str(exc).lower()
        return "unknown model" in text or "unknown_model" in text

    def _list_available_models() -> list[str]:
        try:
            resp = client.models.list()
            data = getattr(resp, "data", None) or []
            ids = []
            for item in data:
                mid = getattr(item, "id", None)
                if mid:
                    ids.append(str(mid))
            return ids
        except Exception:
            return []

    class _OpenAIReasoner:
        """轻量封装：把 Agent 上下文转成 prompt 并发起一次 chat completion。"""

        def __init__(self) -> None:
            self._active_model = req.llm_model

        def _complete(self, prompt: str, *, model: str) -> str:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a strict browser action planner.\n"
                            "Rules:\n"
                            "1) Return exactly one action command and nothing else.\n"
                            "2) Never output explanations.\n"
                            "3) Before ANSWER, you must interact with the page first "
                            "(CLICK/TYPE/SCROLL/WAIT) and gather evidence from the page.\n"
                            "4) If uncertain, prefer another page action instead of ANSWER."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
            )
            return (resp.choices[0].message.content or "").strip()

        def _iter_fallback_models(self) -> list[str]:
            seen = {self._active_model}
            candidates: list[str] = []

            for item in fallback_models:
                if item not in seen:
                    candidates.append(item)
                    seen.add(item)

            for item in _list_available_models():
                if item not in seen:
                    candidates.append(item)
                    seen.add(item)

            return candidates

        def decide(
            self,
            *,
            goal: str,
            observation: Any,
            history: Any,
            reflection_hint: str | None,
            negative_memory: Any,
        ) -> str:
            # Prompt 由核心模块统一构造，接口层只负责调用模型。
            prompt = module.build_reasoner_prompt(
                goal=goal,
                observation=observation,
                history=history,
                reflection_hint=reflection_hint,
                negative_memory=negative_memory,
            )
            try:
                return self._complete(prompt, model=self._active_model)
            except Exception as exc:
                if not _is_unknown_model_error(exc):
                    raise

                for candidate in self._iter_fallback_models():
                    try:
                        result = self._complete(prompt, model=candidate)
                        self._active_model = candidate
                        return result
                    except Exception as fallback_exc:
                        if _is_unknown_model_error(fallback_exc):
                            continue
                        raise

                available = _list_available_models()
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Unknown model: {model}. "
                        "Please set PLAYWRIGHT_AGENT_MODEL to a supported model. "
                        "Available models: {available}"
                    ).format(
                        model=self._active_model,
                        available=", ".join(available) if available else "(unable to fetch /v1/models)",
                    ),
                ) from exc

    return _OpenAIReasoner()


def _to_response(run_result: Any) -> PlaywrightAgentResponse:
    """把内部运行结果转换为 API 响应模型。"""
    history = []
    for item in run_result.history:
        history.append(
            PlaywrightAgentStep(
                step=item.step,
                command=item.command,
                action=item.action.compact(),
                success=item.success,
                message=item.message,
                page_changed=item.page_changed,
                before_url=item.before_url,
                after_url=item.after_url,
                reflection_hint_used=item.reflection_hint_used,
            )
        )

    return PlaywrightAgentResponse(
        status=run_result.status,
        answer=run_result.answer,
        steps=run_result.steps,
        history=history,
        negative_memory=list(run_result.negative_memory),
    )


def _synthesize_final_answer_with_llm(
    req: PlaywrightAgentRequest,
    response: PlaywrightAgentResponse,
) -> str | None:
    """在主循环未收敛时，基于历史轨迹做一次最终答案合成。

    该方法不输出动作，只输出最终文本答案。
    """
    if not req.llm_api_key:
        return None

    client = OpenAI(api_key=req.llm_api_key, base_url=req.llm_base_url)
    fallback_env = os.getenv("PLAYWRIGHT_AGENT_MODEL_FALLBACKS", "").strip()
    fallback_models = [item.strip() for item in fallback_env.split(",") if item.strip()]

    def _is_unknown_model_error(exc: Exception) -> bool:
        text = str(exc).lower()
        return "unknown model" in text or "unknown_model" in text

    def _list_available_models() -> list[str]:
        try:
            resp = client.models.list()
            data = getattr(resp, "data", None) or []
            ids = []
            for item in data:
                mid = getattr(item, "id", None)
                if mid:
                    ids.append(str(mid))
            return ids
        except Exception:
            return []
    traces = []
    for item in response.history[-10:]:
        traces.append(
            f"step={item.step} cmd={item.command} success={item.success} "
            f"msg={item.message} url={item.after_url}"
        )
    trace_text = "\n".join(traces) if traces else "(no history)"
    negative_text = "\n".join(response.negative_memory[-5:]) if response.negative_memory else "(none)"

    prompt = (
        "请基于以下浏览器执行轨迹，给出用户问题的最终答案。\n"
        "要求：\n"
        "1) 直接回答，不要输出动作指令。\n"
        "2) 如果已经定位到相关页面信息，请给出明确步骤。\n"
        "3) 输出中文，尽量简洁。\n\n"
        f"用户目标：{req.goal}\n"
        f"执行轨迹：\n{trace_text}\n\n"
        f"失败记录：\n{negative_text}\n"
    )
    candidate_models = [req.llm_model]
    seen = {req.llm_model}
    for item in fallback_models:
        if item not in seen:
            candidate_models.append(item)
            seen.add(item)
    for item in _list_available_models():
        if item not in seen:
            candidate_models.append(item)
            seen.add(item)

    for model_name in candidate_models:
        try:
            resp = client.chat.completions.create(
                model=model_name,
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个只输出最终答案的总结助手。",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
            )
            answer = (resp.choices[0].message.content or "").strip()
            return answer or None
        except Exception as exc:
            if _is_unknown_model_error(exc):
                continue
            return None
    return None


def _synthesize_final_answer_heuristic(
    req: PlaywrightAgentRequest,
    response: PlaywrightAgentResponse,
) -> str | None:
    """无模型或模型未收敛时的通用启发式兜底答案。"""
    urls: list[str] = []
    seen: set[str] = set()
    for item in response.history:
        for raw in (item.after_url, item.before_url):
            value = (raw or "").strip()
            if not value or value in seen:
                continue
            if not (value.startswith("http://") or value.startswith("https://")):
                continue
            urls.append(value)
            seen.add(value)
            if len(urls) >= 5:
                break
        if len(urls) >= 5:
            break

    if not urls:
        return (
            "自动流程未在当前步数内完成总结，且未采集到有效页面线索。"
            "请增加 max_steps，或提供更明确的 start_url 后重试。"
        )

    goal = req.goal or ""
    goal_lower = goal.lower()
    if any(word in goal_lower for word in ("install", "setup", "安装", "部署", "配置", "入门", "quickstart")):
        return (
            "自动流程未在当前步数内完成最终总结，但已定位到相关页面："
            f"{urls[0]}。建议先查看该页的安装/入门章节，按“安装依赖 -> 安装运行环境 -> 执行验证命令”三步完成。"
        )

    joined = "；".join(urls[:3])
    return (
        "自动流程未在当前步数内完成最终总结。"
        f"可先查看已定位页面：{joined}。"
        "如需继续自动化，请增加 max_steps 或缩小任务范围。"
    )


def _resolve_start_url(payload: PlaywrightAgentRequest) -> str:
    """解析运行起始 URL。

    规则：
    1. 传了 start_url：直接使用。
    2. 未传且 search_fallback=true：按 goal 生成搜索 URL。
    3. 未传且 search_fallback=false：返回 400。
    """
    if payload.start_url and payload.start_url.strip():
        return payload.start_url.strip()

    if not payload.search_fallback:
        raise HTTPException(
            status_code=400,
            detail="start_url is required when search_fallback is false",
        )

    goal = (payload.goal or "").strip()
    if not goal:
        raise HTTPException(
            status_code=400,
            detail="goal is required when start_url is empty and search_fallback is true",
        )

    # 可通过环境变量切换默认搜索引擎（google/duckduckgo/bing）。
    # 默认使用 google，符合“未知站点先搜索”的通用行为。
    engine = os.getenv("PLAYWRIGHT_AGENT_SEARCH_ENGINE", "google").strip().lower()
    query = quote_plus(goal)
    if engine == "google":
        # 使用更稳定的 Web 搜索参数，尽量避免重定向到特殊实验页。
        return (
            "https://www.google.com/search"
            f"?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q={query}"
        )
    if engine == "duckduckgo":
        return f"https://duckduckgo.com/?q={query}"
    if engine == "bing":
        return f"https://www.bing.com/search?q={query}"
    return (
        "https://www.google.com/search"
        f"?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q={query}"
    )


def _observe_with_playwright(module: Any, payload: PlaywrightObserveRequest) -> Any:
    """使用 Playwright 打开页面并执行一次 DOM 观察。"""
    from playwright.sync_api import sync_playwright  # type: ignore

    observer = module.DOMObserver(
        viewport_only=payload.viewport_only,
        max_elements=payload.max_elements,
        wait_network_idle=payload.wait_network_idle,
        wait_timeout_ms=payload.wait_timeout_ms,
    )

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=payload.headless)
        try:
            page = browser.new_page()
            try:
                page.goto(payload.start_url, wait_until="domcontentloaded")
            except TypeError:
                page.goto(payload.start_url)
            return observer.observe(page)
        finally:
            browser.close()


@router.post("/playwright-agent/run", response_model=PlaywrightAgentResponse)
def run_playwright_agent(payload: PlaywrightAgentRequest) -> PlaywrightAgentResponse:
    """运行 Playwright Agent。

    分支逻辑：
    1. 有 scripted_actions：使用脚本决策器（不走 LLM）。
    2. 否则：构建 LLM 决策器。
    """
    try:
        module = _load_browser_agent_module()
    except Exception as exc:
        # 模块加载失败属于服务端异常，返回 500。
        raise HTTPException(status_code=500, detail=f"load browser agent failed: {exc}") from exc

    if payload.scripted_actions:
        # 脚本模式用于调试/回归测试，可实现完全可复现的动作序列。
        reasoner = module.ListReasoner(
            commands=payload.scripted_actions,
            fallback='ANSWER("scripted actions finished")',
        )
    else:
        # 线上模式：由 LLM 根据当前页面状态动态规划动作。
        reasoner = _make_openai_reasoner(module, payload)

    try:
        resolved_start_url = _resolve_start_url(payload)
        min_actions = 0
        if not payload.scripted_actions and payload.require_interaction_before_answer:
            min_actions = payload.min_successful_actions_before_answer
        min_delay = payload.min_action_delay_seconds
        max_delay = payload.max_action_delay_seconds
        if max_delay < min_delay:
            max_delay = min_delay

        run_result = module.run_agent_with_playwright(
            goal=payload.goal,
            reasoner=reasoner,
            start_url=resolved_start_url,
            headless=payload.headless,
            max_steps=payload.max_steps,
            keep_window_open_seconds=payload.keep_window_open_seconds,
            min_successful_actions_before_answer=min_actions,
            use_stealth=payload.use_stealth,
            use_human_like=payload.use_human_like,
            min_action_delay_seconds=min_delay,
            max_action_delay_seconds=max_delay,
            user_agent=payload.user_agent,
            cookies=payload.cookies,
        )
    except HTTPException:
        raise
    except Exception as exc:
        # 运行期间任何异常统一收敛成 500，避免暴露底层栈细节。
        raise HTTPException(status_code=500, detail=f"playwright agent run failed: {exc}") from exc

    response = _to_response(run_result)
    # 兜底收敛：若主循环达到 max_steps 仍未回答，尝试做一次“最终答案合成”。
    if (
        response.status == "max_steps"
        and not response.answer
        and not payload.scripted_actions
    ):
        fallback_answer = _synthesize_final_answer_with_llm(payload, response)
        if not fallback_answer:
            fallback_answer = _synthesize_final_answer_heuristic(payload, response)
        if fallback_answer:
            response = response.model_copy(
                update={
                    "status": "completed_fallback",
                    "answer": fallback_answer,
                }
            )
    return response


@router.post("/playwright-agent/observe", response_model=PlaywrightObserveResponse)
def observe_playwright_page(payload: PlaywrightObserveRequest) -> PlaywrightObserveResponse:
    """观察页面并返回可交互元素列表（用于动作调试）。"""
    try:
        module = _load_browser_agent_module()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"load browser agent failed: {exc}") from exc

    try:
        observation = _observe_with_playwright(module, payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"playwright observe failed: {exc}") from exc

    elements = [
        ObservedElement(
            id=item.id,
            tag=item.tag,
            text=item.text,
            placeholder=item.placeholder,
            role=item.role,
            disabled=item.disabled,
            in_viewport=item.in_viewport,
        )
        for item in observation.elements
    ]
    return PlaywrightObserveResponse(
        url=observation.url,
        title=observation.title,
        element_count=len(elements),
        elements=elements,
    )
