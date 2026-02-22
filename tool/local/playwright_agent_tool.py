"""Playwright Agent 本地工具。

将项目内的 Playwright 浏览器 Agent 封装为本地工具，供 LangChain 工具链调用。
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
from typing import Any
from urllib.parse import quote_plus

from openai import OpenAI

from service.common.tool_loader import ToolSpec


_BROWSER_AGENT_MODULE_NAME = "aya_playwright_browser_agent"


def _load_browser_agent_module():
    """按文件路径加载 playwright/browser_agent.py 模块。"""
    root_dir = Path(__file__).resolve().parents[2]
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
    sys.modules[_BROWSER_AGENT_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(_BROWSER_AGENT_MODULE_NAME, None)
        raise
    return module


def _resolve_start_url(goal: str, start_url: str | None, search_fallback: bool) -> str:
    """解析起始 URL。"""
    if start_url and start_url.strip():
        return start_url.strip()

    if not search_fallback:
        raise ValueError("start_url 为空且 search_fallback=false，无法启动浏览器任务。")

    clean_goal = (goal or "").strip()
    if not clean_goal:
        raise ValueError("goal 不能为空（start_url 为空时必须依赖 goal 生成搜索 URL）。")

    engine = os.getenv("PLAYWRIGHT_AGENT_SEARCH_ENGINE", "google").strip().lower()
    query = quote_plus(clean_goal)
    if engine == "google":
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


def _resolve_llm_config(
    *,
    llm_model: str | None,
    llm_base_url: str | None,
    llm_api_key: str | None,
) -> tuple[str, str | None, str]:
    """解析 LLM 配置（优先参数，其次环境变量）。"""
    model = (llm_model or os.getenv("PLAYWRIGHT_AGENT_MODEL", "gpt-4o-mini")).strip()
    base_url = (llm_base_url or os.getenv("PLAYWRIGHT_AGENT_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").strip()
    key = (llm_api_key or os.getenv("PLAYWRIGHT_AGENT_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
    if not model:
        raise ValueError("llm_model 不能为空。")
    if not key:
        raise ValueError("llm_api_key 未配置（可通过参数或环境变量 PLAYWRIGHT_AGENT_API_KEY/OPENAI_API_KEY 提供）。")
    return model, (base_url or None), key


def _make_openai_reasoner(module: Any, model: str, base_url: str | None, api_key: str):
    """构建 OpenAI 兼容决策器。"""
    client = OpenAI(api_key=api_key, base_url=base_url)

    class _OpenAIReasoner:
        def decide(
            self,
            *,
            goal: str,
            observation: Any,
            history: Any,
            reflection_hint: str | None,
            negative_memory: Any,
        ) -> str:
            prompt = module.build_reasoner_prompt(
                goal=goal,
                observation=observation,
                history=history,
                reflection_hint=reflection_hint,
                negative_memory=negative_memory,
            )
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a strict browser action planner.\n"
                            "Return exactly one action command and nothing else."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
            )
            return (resp.choices[0].message.content or "").strip()

    return _OpenAIReasoner()


def _to_history_dict(history: Any) -> list[dict[str, Any]]:
    """将内部历史对象转换为可序列化 dict。"""
    out: list[dict[str, Any]] = []
    for item in history or []:
        out.append(
            {
                "step": item.step,
                "command": item.command,
                "action": item.action.compact(),
                "success": item.success,
                "message": item.message,
                "page_changed": item.page_changed,
                "before_url": item.before_url,
                "after_url": item.after_url,
                "reflection_hint_used": item.reflection_hint_used,
            }
        )
    return out


def playwright_agent_run_tool(
    goal: str,
    start_url: str | None = None,
    search_fallback: bool = True,
    max_steps: int = 10,
    headless: bool = True,
    keep_window_open_seconds: int = 0,
    use_stealth: bool = True,
    use_human_like: bool = True,
    min_action_delay_seconds: float = 1.0,
    max_action_delay_seconds: float = 3.0,
    user_agent: str | None = None,
    cookies: list[dict[str, Any]] | None = None,
    scripted_actions: list[str] | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    llm_api_key: str | None = None,
    require_interaction_before_answer: bool = True,
    min_successful_actions_before_answer: int = 1,
) -> dict[str, Any]:
    """执行 Playwright Agent（本地工具入口）。

    返回：
    - status/answer/steps/history/negative_memory
    - resolved_start_url（实际启动 URL，便于调试）
    """
    try:
        module = _load_browser_agent_module()
        resolved_start_url = _resolve_start_url(goal, start_url, search_fallback)

        if scripted_actions:
            reasoner = module.ListReasoner(
                commands=scripted_actions,
                fallback='ANSWER("scripted actions finished")',
            )
            min_actions = 0
            model = None
            base_url = None
        else:
            model, base_url, api_key = _resolve_llm_config(
                llm_model=llm_model,
                llm_base_url=llm_base_url,
                llm_api_key=llm_api_key,
            )
            reasoner = _make_openai_reasoner(
                module=module,
                model=model,
                base_url=base_url,
                api_key=api_key,
            )
            min_actions = (
                max(0, int(min_successful_actions_before_answer))
                if require_interaction_before_answer
                else 0
            )

        run_result = module.run_agent_with_playwright(
            goal=goal,
            reasoner=reasoner,
            start_url=resolved_start_url,
            headless=bool(headless),
            max_steps=max(1, int(max_steps)),
            keep_window_open_seconds=max(0, int(keep_window_open_seconds)),
            min_successful_actions_before_answer=min_actions,
            use_stealth=bool(use_stealth),
            use_human_like=bool(use_human_like),
            min_action_delay_seconds=max(0.0, float(min_action_delay_seconds)),
            max_action_delay_seconds=max(
                max(0.0, float(min_action_delay_seconds)),
                max(0.0, float(max_action_delay_seconds)),
            ),
            user_agent=(user_agent or None),
            cookies=cookies,
        )

        return {
            "status": run_result.status,
            "answer": run_result.answer,
            "steps": run_result.steps,
            "history": _to_history_dict(run_result.history),
            "negative_memory": list(run_result.negative_memory),
            "resolved_start_url": resolved_start_url,
            "llm_model": model,
            "llm_base_url": base_url,
        }
    except Exception as exc:
        return {"error": f"playwright_agent_run_failed: {exc}"}


def playwright_agent_observe_tool(
    start_url: str,
    headless: bool = True,
    viewport_only: bool = True,
    max_elements: int = 80,
    wait_network_idle: bool = True,
    wait_timeout_ms: int = 5000,
) -> dict[str, Any]:
    """观察网页并返回可交互元素清单。"""
    try:
        module = _load_browser_agent_module()
        from playwright.sync_api import sync_playwright  # type: ignore

        observer = module.DOMObserver(
            viewport_only=bool(viewport_only),
            max_elements=max(1, int(max_elements)),
            wait_network_idle=bool(wait_network_idle),
            wait_timeout_ms=max(1, int(wait_timeout_ms)),
        )

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=bool(headless))
            try:
                page = browser.new_page()
                try:
                    page.goto(start_url, wait_until="domcontentloaded")
                except TypeError:
                    page.goto(start_url)
                observation = observer.observe(page)
            finally:
                browser.close()

        return {
            "url": observation.url,
            "title": observation.title,
            "element_count": len(observation.elements),
            "elements": [
                {
                    "id": item.id,
                    "tag": item.tag,
                    "text": item.text,
                    "placeholder": item.placeholder,
                    "role": item.role,
                    "disabled": item.disabled,
                    "in_viewport": item.in_viewport,
                }
                for item in observation.elements
            ],
        }
    except Exception as exc:
        return {"error": f"playwright_agent_observe_failed: {exc}"}


TOOL_SPECS = [
    ToolSpec(
        name="playwright_agent_run",
        description="运行 Playwright 浏览器 Agent，执行网页任务并返回步骤轨迹与答案。",
        input_schema={
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "任务目标（必填）"},
                "start_url": {"type": "string", "description": "起始 URL（可选）"},
                "search_fallback": {"type": "boolean", "description": "start_url 为空时是否自动走搜索页"},
                "max_steps": {"type": "integer", "description": "最大循环步数"},
                "headless": {"type": "boolean", "description": "是否无头运行"},
                "keep_window_open_seconds": {"type": "integer", "description": "有头模式保留窗口秒数"},
                "use_stealth": {"type": "boolean", "description": "是否启用 stealth 降低自动化指纹"},
                "use_human_like": {"type": "boolean", "description": "是否启用真人节奏与随机偏移点击"},
                "min_action_delay_seconds": {"type": "number", "description": "最小随机等待秒数"},
                "max_action_delay_seconds": {"type": "number", "description": "最大随机等待秒数"},
                "user_agent": {"type": "string", "description": "自定义 User-Agent（可选）"},
                "cookies": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "预置 Cookie 列表（Playwright add_cookies 格式）",
                },
                "scripted_actions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "脚本动作序列（可选，传入后不走 LLM 决策）",
                },
                "llm_model": {"type": "string", "description": "决策模型名（可选）"},
                "llm_base_url": {"type": "string", "description": "OpenAI 兼容 base_url（可选）"},
                "llm_api_key": {"type": "string", "description": "模型 API Key（可选）"},
                "require_interaction_before_answer": {
                    "type": "boolean",
                    "description": "是否要求先有成功交互再允许输出答案",
                },
                "min_successful_actions_before_answer": {
                    "type": "integer",
                    "description": "允许回答前最少成功动作数",
                },
            },
            "required": ["goal"],
            "additionalProperties": False,
        },
        handler=playwright_agent_run_tool,
    ),
    ToolSpec(
        name="playwright_agent_observe",
        description="观察网页并返回可交互元素列表（id/tag/text/placeholder/role）。",
        input_schema={
            "type": "object",
            "properties": {
                "start_url": {"type": "string", "description": "要观察的页面 URL"},
                "headless": {"type": "boolean", "description": "是否无头运行"},
                "viewport_only": {"type": "boolean", "description": "是否仅返回视口内元素"},
                "max_elements": {"type": "integer", "description": "最多返回元素数量"},
                "wait_network_idle": {"type": "boolean", "description": "观察前是否等待 networkidle"},
                "wait_timeout_ms": {"type": "integer", "description": "等待超时（毫秒）"},
            },
            "required": ["start_url"],
            "additionalProperties": False,
        },
        handler=playwright_agent_observe_tool,
    ),
]
