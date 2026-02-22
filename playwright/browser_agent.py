"""基于 Playwright 的浏览器 Agent（不依赖 browser-use）。

设计目标：
1. 通过“感知 -> 决策 -> 执行 -> 反馈”闭环实现可迭代网页操作。
2. 保持实现可测试、可替换（Reasoner/Observer/Actor 都是可插拔组件）。
3. 优先工程可用性：失败可恢复、行为可追踪、结果可审计。
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import random
import re
from typing import Any, Callable, Protocol, Sequence
from urllib.parse import quote_plus, urlparse


SEARCH_ENGINE_HOSTS = {
    "www.google.com",
    "google.com",
    "duckduckgo.com",
    "www.bing.com",
    "bing.com",
}


# 该脚本运行在浏览器上下文中，负责把复杂 DOM 压缩为“可交互元素列表”。
# 约束：
# - 仅保留对操作有意义的元素（a/button/input/...）
# - 每个元素挂载 data-agent-id，便于 LLM 输出动作时稳定引用
# - 可按 viewport 裁剪，降低 token 消耗
DOM_SNAPSHOT_SCRIPT = """
(args) => {
  const viewportOnly = !!(args && args.viewportOnly);
  const maxElements = (args && args.maxElements) || 80;
  const selectors = [
    "a",
    "button",
    "input",
    "textarea",
    "select",
    "[role='button']",
    "[onclick]",
    "[tabindex]"
  ];

  const nodes = Array.from(document.querySelectorAll(selectors.join(",")));
  const seen = new Set();
  const elements = [];

  for (const el of nodes) {
    if (!(el instanceof HTMLElement)) continue;
    if (seen.has(el)) continue;
    seen.add(el);

    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") continue;
    if (style.pointerEvents === "none") continue;

    const rect = el.getBoundingClientRect();
    const hasSize = rect.width >= 2 && rect.height >= 2;
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const inViewport =
      centerX >= 0 &&
      centerX <= window.innerWidth &&
      centerY >= 0 &&
      centerY <= window.innerHeight;

    let notOccluded = false;
    if (inViewport) {
      const topNode = document.elementFromPoint(centerX, centerY);
      notOccluded = !!topNode && (
        topNode === el ||
        el.contains(topNode) ||
        (topNode instanceof HTMLElement && topNode.contains(el))
      );
    }
    const interactable = hasSize && inViewport && notOccluded;

    if (viewportOnly && !inViewport) continue;
    // 即便不做 viewport 裁剪，也优先过滤掉“看得到但点不到”的元素，
    // 例如被遮挡、无尺寸、中心点不可达的节点。
    if (!interactable) continue;

    if (!el.hasAttribute("data-agent-id")) {
      el.setAttribute("data-agent-id", `element_${elements.length}`);
    }
    const id = el.getAttribute("data-agent-id") || `element_${elements.length}`;

    const tag = (el.tagName || "").toLowerCase();
    const role = el.getAttribute("role") || "";
    const placeholder = el.getAttribute("placeholder") || "";
    const aria = el.getAttribute("aria-label") || "";
    const value = (tag === "input" || tag === "textarea") ? (el.value || "") : "";
    const text = (el.innerText || el.textContent || "").trim();
    const mergedText = [text, aria, value].filter(Boolean).join(" ").trim();
    const href = tag === "a" ? (el.href || el.getAttribute("href") || "") : "";

    elements.push({
      id,
      tag,
      text: mergedText,
      placeholder,
      role,
      href,
      disabled: !!el.disabled,
      in_viewport: inViewport
    });

    if (elements.length >= maxElements) break;
  }

  return {
    url: window.location.href,
    title: document.title,
    elements
  };
}
"""


@dataclass(frozen=True)
class ElementSnapshot:
    """单个交互元素的压缩快照。

    字段都经过裁剪，目标是让大模型在低 token 成本下仍能定位元素。
    """

    id: str
    tag: str
    text: str
    placeholder: str
    role: str
    href: str
    disabled: bool
    in_viewport: bool


@dataclass(frozen=True)
class Observation:
    """一次页面观测结果（传给决策器的最小上下文）。"""

    url: str
    title: str
    elements: tuple[ElementSnapshot, ...]

    def element_id_set(self) -> set[str]:
        """返回当前页面可用元素 ID 集合，用于动作预检。"""
        return {item.id for item in self.elements}


@dataclass(frozen=True)
class AgentAction:
    """结构化动作对象。"""

    name: str
    element_id: str | None = None
    text: str | None = None

    def compact(self) -> str:
        """输出单行动作签名，便于日志和历史记录展示。"""
        if self.name == "CLICK":
            return f"CLICK({self.element_id})"
        if self.name == "TYPE":
            return f"TYPE({self.element_id}, {self.text!r})"
        if self.name == "ANSWER":
            return f"ANSWER({self.text!r})"
        return f"{self.name}()"


@dataclass(frozen=True)
class ActorFeedback:
    """执行层返回的动作结果。"""

    success: bool
    message: str
    terminal: bool = False
    answer: str | None = None


@dataclass(frozen=True)
class StepRecord:
    """一次循环迭代的完整记录。"""

    step: int
    command: str
    action: AgentAction
    success: bool
    message: str
    page_changed: bool
    before_url: str
    after_url: str
    reflection_hint_used: bool


@dataclass(frozen=True)
class AgentRunResult:
    """Agent 运行结束后的汇总结果。"""

    status: str
    answer: str | None
    steps: int
    history: tuple[StepRecord, ...]
    negative_memory: tuple[str, ...]


class ActionParseError(ValueError):
    """当决策器输出无法解析为合法动作时抛出。"""


class ActionParser:
    """严格动作语法解析器。

    Supported output:
    - CLICK(element_0)
    - TYPE(element_1, "hello")
    - SCROLL_DOWN()
    - SCROLL_UP()
    - WAIT()
    - ANSWER("final text")
    - JSON format: {"action":"CLICK","id":"element_0","text":"..."}
    """

    _call_pattern = re.compile(r"^\s*([A-Z_]+)\s*\((.*)\)\s*$", re.DOTALL)
    _supported = {"CLICK", "TYPE", "SCROLL_DOWN", "SCROLL_UP", "WAIT", "ANSWER"}

    def parse(self, raw: str | dict[str, Any]) -> AgentAction:
        """把决策输出解析成 AgentAction。

        输入既支持函数风格文本，也支持 JSON。
        解析失败时显式抛 ActionParseError，交给上层做降级处理。
        """
        if isinstance(raw, dict):
            return self._parse_json(raw)

        text = (raw or "").strip()
        if not text:
            raise ActionParseError("empty_action")

        if text.startswith("{") and text.endswith("}"):
            try:
                return self._parse_json(json.loads(text))
            except json.JSONDecodeError as exc:
                raise ActionParseError(f"invalid_json:{exc}") from exc

        match = self._call_pattern.match(text)
        if not match:
            raise ActionParseError(f"invalid_format:{text}")

        action_name = match.group(1).strip().upper()
        raw_args = match.group(2).strip()
        if action_name not in self._supported:
            raise ActionParseError(f"unsupported_action:{action_name}")

        if action_name in {"SCROLL_DOWN", "SCROLL_UP", "WAIT"}:
            if raw_args:
                raise ActionParseError(f"unexpected_args:{action_name}")
            return AgentAction(name=action_name)

        if action_name == "CLICK":
            parts = self._split_args(raw_args)
            if len(parts) != 1:
                raise ActionParseError("CLICK expects 1 argument")
            element_id = self._strip_quote(parts[0])
            if not element_id:
                raise ActionParseError("CLICK target is empty")
            return AgentAction(name="CLICK", element_id=element_id)

        if action_name == "TYPE":
            parts = self._split_args(raw_args)
            if len(parts) != 2:
                raise ActionParseError("TYPE expects 2 arguments")
            element_id = self._strip_quote(parts[0])
            text_arg = self._strip_quote(parts[1])
            if not element_id:
                raise ActionParseError("TYPE target is empty")
            return AgentAction(name="TYPE", element_id=element_id, text=text_arg)

        parts = self._split_args(raw_args)
        if len(parts) != 1:
            raise ActionParseError("ANSWER expects 1 argument")
        return AgentAction(name="ANSWER", text=self._strip_quote(parts[0]))

    def _parse_json(self, data: dict[str, Any]) -> AgentAction:
        """解析 JSON 结构动作。"""
        action_name = str(data.get("action") or "").strip().upper()
        if action_name not in self._supported:
            raise ActionParseError(f"unsupported_action:{action_name}")
        if action_name in {"SCROLL_DOWN", "SCROLL_UP", "WAIT"}:
            return AgentAction(name=action_name)
        if action_name == "CLICK":
            element_id = str(data.get("id") or data.get("element_id") or "").strip()
            if not element_id:
                raise ActionParseError("CLICK target is empty")
            return AgentAction(name="CLICK", element_id=element_id)
        if action_name == "TYPE":
            element_id = str(data.get("id") or data.get("element_id") or "").strip()
            text_value = str(data.get("text") or "")
            if not element_id:
                raise ActionParseError("TYPE target is empty")
            return AgentAction(name="TYPE", element_id=element_id, text=text_value)
        return AgentAction(name="ANSWER", text=str(data.get("text") or data.get("answer") or ""))

    @staticmethod
    def _strip_quote(value: str) -> str:
        """去除参数首尾引号（若存在）。"""
        value = (value or "").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            return value[1:-1]
        return value

    @staticmethod
    def _split_args(raw: str) -> list[str]:
        """按逗号拆分参数，同时处理引号与转义符。

        目的：避免 `TYPE(id, "a,b")` 这种场景被错误拆分。
        """
        parts: list[str] = []
        buf: list[str] = []
        quote: str | None = None
        escaped = False
        for ch in raw:
            if escaped:
                buf.append(ch)
                escaped = False
                continue
            if ch == "\\":
                buf.append(ch)
                escaped = True
                continue
            if quote:
                if ch == quote:
                    quote = None
                buf.append(ch)
                continue
            if ch in {'"', "'"}:
                quote = ch
                buf.append(ch)
                continue
            if ch == ",":
                parts.append("".join(buf).strip())
                buf = []
                continue
            buf.append(ch)
        if buf:
            parts.append("".join(buf).strip())
        return [item for item in parts if item]


class Reasoner(Protocol):
    """决策器协议：给定当前观测与历史，输出一条动作指令。"""

    def decide(
        self,
        *,
        goal: str,
        observation: Observation,
        history: Sequence[StepRecord],
        reflection_hint: str | None,
        negative_memory: Sequence[str],
    ) -> str:
        """返回单条结构化动作命令字符串。"""


class PromptCallbackReasoner:
    """回调式决策器（通常由外部 LLM API 驱动）。"""

    def __init__(self, callback: Callable[[str], str]) -> None:
        self._callback = callback

    def decide(
        self,
        *,
        goal: str,
        observation: Observation,
        history: Sequence[StepRecord],
        reflection_hint: str | None,
        negative_memory: Sequence[str],
    ) -> str:
        # 统一由 prompt 组装函数构建上下文，减少分散拼接导致的格式漂移。
        prompt = build_reasoner_prompt(
            goal=goal,
            observation=observation,
            history=history,
            reflection_hint=reflection_hint,
            negative_memory=negative_memory,
        )
        return self._callback(prompt)


class ListReasoner:
    """脚本式决策器（主要用于测试、演示或可复现流程）。"""

    def __init__(self, commands: Sequence[str], fallback: str = 'ANSWER("Unable to finish.")') -> None:
        self._commands = list(commands)
        self._fallback = fallback
        self._idx = 0

    def decide(
        self,
        *,
        goal: str,
        observation: Observation,
        history: Sequence[StepRecord],
        reflection_hint: str | None,
        negative_memory: Sequence[str],
    ) -> str:
        _ = (goal, observation, history, reflection_hint, negative_memory)
        if self._idx < len(self._commands):
            command = self._commands[self._idx]
            self._idx += 1
            return command
        return self._fallback


class DOMObserver:
    """页面观察器：提取“可交互 + 可读”的语义快照。"""

    def __init__(
        self,
        *,
        viewport_only: bool = True,
        max_elements: int = 80,
        wait_network_idle: bool = True,
        wait_timeout_ms: int = 5000,
    ) -> None:
        self.viewport_only = viewport_only
        self.max_elements = max_elements
        self.wait_network_idle = wait_network_idle
        self.wait_timeout_ms = wait_timeout_ms

    def observe(self, page: Any) -> Observation:
        """采集一次页面快照。

        流程：
        1. 可选等待 networkidle，降低“页面未稳定”导致的误读。
        2. 在浏览器执行 DOM_SNAPSHOT_SCRIPT，返回压缩结构。
        3. 做 Python 侧二次清洗与类型收敛。
        """
        if self.wait_network_idle and hasattr(page, "wait_for_load_state"):
            try:
                page.wait_for_load_state("networkidle", timeout=self.wait_timeout_ms)
            except Exception:
                # 观测阶段不允许“因等待失败而中断主循环”。
                pass

        payload = page.evaluate(
            DOM_SNAPSHOT_SCRIPT,
            {
                "viewportOnly": self.viewport_only,
                "maxElements": self.max_elements,
            },
        ) or {}

        elements_raw = payload.get("elements") or []
        elements: list[ElementSnapshot] = []
        for item in elements_raw:
            if not isinstance(item, dict):
                continue
            element_id = str(item.get("id") or "").strip()
            if not element_id:
                continue
            elements.append(
                ElementSnapshot(
                    id=element_id,
                    tag=str(item.get("tag") or ""),
                    text=str(item.get("text") or ""),
                    placeholder=str(item.get("placeholder") or ""),
                    role=str(item.get("role") or ""),
                    href=str(item.get("href") or ""),
                    disabled=bool(item.get("disabled", False)),
                    in_viewport=bool(item.get("in_viewport", True)),
                )
            )

        return Observation(
            url=str(payload.get("url") or ""),
            title=str(payload.get("title") or ""),
            elements=tuple(elements[: self.max_elements]),
        )


class PlaywrightActor:
    """执行器：把结构化动作映射为 Playwright 调用。"""

    def __init__(
        self,
        *,
        action_timeout_ms: int = 5000,
        wait_network_idle: bool = True,
        human_like: bool = True,
        min_action_delay_seconds: float = 1.0,
        max_action_delay_seconds: float = 3.0,
    ) -> None:
        self.action_timeout_ms = action_timeout_ms
        self.wait_network_idle = wait_network_idle
        self.human_like = human_like
        self.min_action_delay_seconds = max(0.0, float(min_action_delay_seconds))
        self.max_action_delay_seconds = max(0.0, float(max_action_delay_seconds))
        if self.max_action_delay_seconds < self.min_action_delay_seconds:
            self.max_action_delay_seconds = self.min_action_delay_seconds

    def execute(self, page: Any, action: AgentAction) -> ActorFeedback:
        """执行单个动作并返回反馈。

        约束：
        - 所有异常收敛成失败反馈，不向上抛，避免整轮任务崩掉。
        - ANSWER 作为终止动作由执行器标记 terminal=True。
        """
        try:
            if action.name == "CLICK":
                return self._click(page, action.element_id or "")
            if action.name == "TYPE":
                return self._type(page, action.element_id or "", action.text or "")
            if action.name == "SCROLL_DOWN":
                self._human_delay(page)
                page.evaluate("window.scrollBy(0, window.innerHeight * 0.8)")
                return ActorFeedback(success=True, message="scrolled_down")
            if action.name == "SCROLL_UP":
                self._human_delay(page)
                page.evaluate("window.scrollBy(0, -window.innerHeight * 0.8)")
                return ActorFeedback(success=True, message="scrolled_up")
            if action.name == "WAIT":
                self._wait(page, self._sample_wait_seconds(default_seconds=0.8))
                return ActorFeedback(success=True, message="waited")
            if action.name == "ANSWER":
                return ActorFeedback(
                    success=True,
                    message="answered",
                    terminal=True,
                    answer=action.text or "",
                )
            return ActorFeedback(success=False, message=f"unsupported_action:{action.name}")
        except Exception as exc:
            return ActorFeedback(success=False, message=f"execution_error:{self._compact_error(exc)}")

    def _click(self, page: Any, element_id: str) -> ActorFeedback:
        """执行点击动作。"""
        target = self._resolve_target(page, element_id)
        if target is None:
            return ActorFeedback(success=False, message=f"element_not_found:{element_id}")
        self._human_delay(page)
        if hasattr(target, "scroll_into_view_if_needed"):
            target.scroll_into_view_if_needed(timeout=self.action_timeout_ms)
        click_position = self._random_click_position(target)
        if not self._click_with_fallback(page, target, element_id, click_position):
            return ActorFeedback(success=False, message=f"click_timeout_or_blocked:{element_id}")
        self._wait_for_page_idle(page)
        return ActorFeedback(success=True, message=f"clicked:{element_id}")

    def _type(self, page: Any, element_id: str, text: str) -> ActorFeedback:
        """执行输入动作（fill 覆盖输入框内容）。"""
        target = self._resolve_target(page, element_id)
        if target is None:
            return ActorFeedback(success=False, message=f"element_not_found:{element_id}")
        self._human_delay(page)
        if hasattr(target, "scroll_into_view_if_needed"):
            target.scroll_into_view_if_needed(timeout=self.action_timeout_ms)
        target.fill(text, timeout=self.action_timeout_ms)
        self._wait_for_page_idle(page)
        return ActorFeedback(success=True, message=f"typed:{element_id}")

    def _click_with_fallback(
        self,
        page: Any,
        target: Any,
        element_id: str,
        click_position: dict[str, float] | None,
    ) -> bool:
        """点击动作的多级兜底。

        依次尝试：
        1) 常规点击
        2) force=True 点击
        3) 浏览器内脚本触发 click()
        """
        try:
            self._locator_click(target, click_position=click_position, force=False)
            return True
        except Exception:
            pass

        try:
            self._locator_click(target, click_position=click_position, force=True)
            return True
        except Exception:
            pass

        try:
            result = page.evaluate(
                """(id) => {
                  const el = document.querySelector(`[data-agent-id='${id}']`);
                  if (!el) return false;
                  if (el instanceof HTMLElement) {
                    el.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
                  }
                  (el).click();
                  return true;
                }""",
                element_id,
            )
            return bool(result)
        except Exception:
            return False

    def _locator_click(
        self,
        target: Any,
        *,
        click_position: dict[str, float] | None,
        force: bool,
    ) -> None:
        """兼容不同 locator.click 签名。"""
        kwargs: dict[str, Any] = {"timeout": self.action_timeout_ms}
        if force:
            kwargs["force"] = True
        if click_position is not None:
            kwargs["position"] = click_position
        try:
            target.click(**kwargs)
            return
        except TypeError:
            kwargs.pop("position", None)
            try:
                target.click(**kwargs)
                return
            except TypeError:
                kwargs.pop("force", None)
                target.click(**kwargs)
                return

    def _resolve_target(self, page: Any, element_id: str) -> Any | None:
        """根据 data-agent-id 定位目标元素。"""
        if not element_id:
            return None
        selector = f"[data-agent-id='{element_id}']"
        locator = page.locator(selector)
        if hasattr(locator, "count") and locator.count() == 0:
            return None
        return getattr(locator, "first", locator)

    def _wait_for_page_idle(self, page: Any) -> None:
        """动作后可选等待页面稳定。"""
        if self.wait_network_idle and hasattr(page, "wait_for_load_state"):
            page.wait_for_load_state("networkidle", timeout=self.action_timeout_ms)

    def _human_delay(self, page: Any) -> None:
        """模拟真人操作节奏：随机等待，避免固定频率。"""
        if not self.human_like:
            return
        self._wait(page, self._sample_wait_seconds(default_seconds=0.0))

    def _sample_wait_seconds(self, *, default_seconds: float) -> float:
        if not self.human_like:
            return max(0.0, default_seconds)
        return random.uniform(self.min_action_delay_seconds, self.max_action_delay_seconds)

    @staticmethod
    def _wait(page: Any, seconds: float) -> None:
        if seconds <= 0:
            return
        if hasattr(page, "wait_for_timeout"):
            page.wait_for_timeout(int(seconds * 1000))

    def _random_click_position(self, target: Any) -> dict[str, float] | None:
        """生成偏离中心的点击点，避免每次命中几何中心。"""
        if not self.human_like or not hasattr(target, "bounding_box"):
            return None
        box = target.bounding_box()
        if not isinstance(box, dict):
            return None
        width = float(box.get("width") or 0.0)
        height = float(box.get("height") or 0.0)
        if width < 2 or height < 2:
            return None
        pad_x = min(8.0, width * 0.2)
        pad_y = min(8.0, height * 0.2)
        min_x = max(1.0, pad_x)
        max_x = max(min_x, width - pad_x)
        min_y = max(1.0, pad_y)
        max_y = max(min_y, height - pad_y)
        return {
            "x": random.uniform(min_x, max_x),
            "y": random.uniform(min_y, max_y),
        }

    @staticmethod
    def _compact_error(exc: Exception) -> str:
        """压缩底层异常，避免把超长 Playwright call log 全量返回给前端。"""
        text = str(exc).strip()
        if not text:
            return exc.__class__.__name__
        line = text.splitlines()[0].strip()
        return line or exc.__class__.__name__


class BrowserAgent:
    """闭环编排器：串联观察、决策、执行与反馈。"""

    def __init__(
        self,
        *,
        reasoner: Reasoner,
        observer: DOMObserver | None = None,
        actor: PlaywrightActor | None = None,
        parser: ActionParser | None = None,
        max_steps: int = 12,
        max_no_change_steps: int = 3,
        memory_size: int = 8,
        min_successful_actions_before_answer: int = 0,
    ) -> None:
        self.reasoner = reasoner
        self.observer = observer or DOMObserver()
        self.actor = actor or PlaywrightActor()
        self.parser = parser or ActionParser()
        self.max_steps = max_steps
        self.max_no_change_steps = max_no_change_steps
        self.memory_size = memory_size
        self.min_successful_actions_before_answer = max(0, min_successful_actions_before_answer)

    def run(
        self,
        page: Any,
        goal: str,
        *,
        start_url: str | None = None,
        step_callback: Callable[[StepRecord, Any], None] | None = None,
    ) -> AgentRunResult:
        """运行 Agent 主循环，直到完成或达到最大步数。

        关键机制：
        - 页面变更检测：通过观测哈希判断动作是否真正产生效果。
        - 负面记忆：记录失败/无变化操作，帮助后续避坑。
        - 反思提示：连续多步无变化时，向决策器注入“换策略”信号。
        """
        if start_url and hasattr(page, "goto"):
            try:
                # 部分驱动支持 wait_until，少数 mock 不支持，故做兼容分支。
                page.goto(start_url, wait_until="domcontentloaded")
            except TypeError:
                page.goto(start_url)

        history: list[StepRecord] = []
        negative_memory: list[str] = []
        no_change_streak = 0
        successful_actions = 0
        blocked_hosts: set[str] = set()
        last_search_url: str | None = None
        opened_external_result = False

        def _emit_step(record: StepRecord) -> None:
            if step_callback is None:
                return
            try:
                step_callback(record, page)
            except Exception:
                # 回调仅用于观测/推送，不应反向影响主执行流程。
                pass

        for step in range(1, self.max_steps + 1):
            # 先观测“动作前状态”，用于后续差异对比。
            before = self.observer.observe(page)
            before_hash = observation_fingerprint(before)
            if is_search_result_page(before):
                last_search_url = before.url

            # 命中人机验证时直接终止，避免在同一页面持续 WAIT/SCROLL 死循环。
            if is_human_verification_page(before):
                msg = "human_verification_detected"
                record = StepRecord(
                    step=step,
                    command="BLOCKED_HUMAN_VERIFICATION",
                    action=AgentAction(name="WAIT"),
                    success=False,
                    message=msg,
                    page_changed=False,
                    before_url=before.url,
                    after_url=before.url,
                    reflection_hint_used=False,
                )
                history.append(record)
                _emit_step(record)
                return AgentRunResult(
                    status="blocked_human_verification",
                    answer=(
                        "检测到站点人机验证（CAPTCHA），已停止自动操作。"
                        "请手动通过验证后重试，或提供更直接的 start_url。"
                    ),
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

            # 命中登录墙时，自动跳过当前站点并切换其他结果。
            # 注意：搜索结果页常带“登录”入口，不应被识别为登录墙。
            if is_login_required_page(before) and not is_search_result_page(before):
                current_host = host_from_url(before.url)
                if current_host:
                    blocked_hosts.add(current_host)

                recovery_url = last_search_url or self._build_search_fallback_url(goal)
                if recovery_url and hasattr(page, "goto"):
                    try:
                        try:
                            page.goto(recovery_url, wait_until="domcontentloaded")
                        except TypeError:
                            page.goto(recovery_url)
                        after_url = self.observer.observe(page).url or recovery_url
                    except Exception:
                        after_url = before.url
                    changed = after_url != before.url
                    msg = "login_required_skipped" + (f":{current_host}" if current_host else "")
                    record = StepRecord(
                        step=step,
                        command="SKIP_LOGIN_REQUIRED_SITE",
                        action=AgentAction(name="WAIT"),
                        success=changed,
                        message=msg,
                        page_changed=changed,
                        before_url=before.url,
                        after_url=after_url,
                        reflection_hint_used=False,
                    )
                    history.append(record)
                    _emit_step(record)
                    negative_memory.append(
                        f"step={step} login_required host={current_host or '(unknown)'}"
                    )
                    no_change_streak = 0 if changed else (no_change_streak + 1)
                    continue

                record = StepRecord(
                    step=step,
                    command="SKIP_LOGIN_REQUIRED_SITE",
                    action=AgentAction(name="WAIT"),
                    success=False,
                    message="login_required_detected_no_recovery",
                    page_changed=False,
                    before_url=before.url,
                    after_url=before.url,
                    reflection_hint_used=False,
                )
                history.append(record)
                _emit_step(record)
                return AgentRunResult(
                    status="blocked_login_required",
                    answer=(
                        "当前页面需要登录且未找到可替代来源，已停止自动操作。"
                        "请提供无需登录的起始页面，或在目标站点先完成登录。"
                    ),
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

            reflection_hint = None
            if no_change_streak >= self.max_no_change_steps:
                # 当连续无变化达到阈值，显式引导决策器做路径切换。
                reflection_hint = (
                    "Recent steps did not change the page. "
                    "Choose a different strategy or new target element."
                )

            auto_action = self._select_auto_action(
                goal=goal,
                observation=before,
                blocked_hosts=blocked_hosts,
            )
            if auto_action is not None:
                command = f"AUTO_{auto_action.compact()}"
                action = auto_action
            else:
                command = self.reasoner.decide(
                    goal=goal,
                    observation=before,
                    history=tuple(history),
                    reflection_hint=reflection_hint,
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

                try:
                    action = self.parser.parse(command)
                except ActionParseError as exc:
                    # 解析失败按“软失败”处理：写历史 + 负面记忆，并继续下一步。
                    record = StepRecord(
                        step=step,
                        command=str(command),
                        action=AgentAction(name="WAIT"),
                        success=False,
                        message=f"parse_error:{exc}",
                        page_changed=False,
                        before_url=before.url,
                        after_url=before.url,
                        reflection_hint_used=reflection_hint is not None,
                    )
                    history.append(record)
                    _emit_step(record)
                    negative_memory.append(f"step={step} parse_error={exc}")
                    no_change_streak += 1
                    continue

            if action.name == "ANSWER":
                if is_search_result_page(before) and not opened_external_result:
                    msg = "answer_blocked_need_open_result"
                    record = StepRecord(
                        step=step,
                        command=command,
                        action=action,
                        success=False,
                        message=msg,
                        page_changed=False,
                        before_url=before.url,
                        after_url=before.url,
                        reflection_hint_used=reflection_hint is not None,
                    )
                    history.append(record)
                    _emit_step(record)
                    negative_memory.append(f"step={step} action={action.compact()} msg={msg}")
                    no_change_streak += 1
                    continue
                if successful_actions < self.min_successful_actions_before_answer:
                    msg = (
                        "answer_blocked_need_interaction:"
                        f"successful_actions={successful_actions}"
                    )
                    record = StepRecord(
                        step=step,
                        command=command,
                        action=action,
                        success=False,
                        message=msg,
                        page_changed=False,
                        before_url=before.url,
                        after_url=before.url,
                        reflection_hint_used=reflection_hint is not None,
                    )
                    history.append(record)
                    _emit_step(record)
                    negative_memory.append(f"step={step} action={action.compact()} msg={msg}")
                    no_change_streak += 1
                    continue
                # 决策器直接给出最终答案，视为完成。
                return AgentRunResult(
                    status="completed",
                    answer=action.text or "",
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

            if action.element_id and action.element_id not in before.element_id_set():
                # 执行前预检，避免点不存在元素造成无意义异常。
                msg = f"element_not_found:{action.element_id}"
                record = StepRecord(
                    step=step,
                    command=command,
                    action=action,
                    success=False,
                    message=msg,
                    page_changed=False,
                    before_url=before.url,
                    after_url=before.url,
                    reflection_hint_used=reflection_hint is not None,
                )
                history.append(record)
                _emit_step(record)
                negative_memory.append(f"step={step} action={action.compact()} msg={msg}")
                no_change_streak += 1
                continue

            feedback = self.actor.execute(page, action)
            after = self.observer.observe(page)
            changed = observation_fingerprint(after) != before_hash

            record = StepRecord(
                step=step,
                command=command,
                action=action,
                success=feedback.success,
                message=feedback.message,
                page_changed=changed,
                before_url=before.url,
                after_url=after.url,
                reflection_hint_used=reflection_hint is not None,
            )
            history.append(record)
            _emit_step(record)

            if feedback.terminal:
                # 执行器给出终止反馈（例如 ANSWER），直接结束。
                return AgentRunResult(
                    status="completed",
                    answer=feedback.answer or "",
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

            if feedback.success and action.name == "CLICK" and changed:
                before_host = host_from_url(before.url)
                after_host = host_from_url(after.url)
                if (
                    before_host
                    and after_host
                    and before_host != after_host
                    and before_host in SEARCH_ENGINE_HOSTS
                    and after_host not in SEARCH_ENGINE_HOSTS
                ):
                    opened_external_result = True

            if feedback.success and changed and action.name in {"CLICK", "TYPE"}:
                # 仅把“有效页面交互”计入成功动作，避免 WAIT/SCROLL 过早放行 ANSWER。
                no_change_streak = 0
                successful_actions += 1
            else:
                # 失败或无变化都进入负面记忆，提升下一轮决策质量。
                no_change_streak += 1
                negative_memory.append(
                    "step={step} action={action} success={success} changed={changed} msg={msg}".format(
                        step=step,
                        action=action.compact(),
                        success=feedback.success,
                        changed=changed,
                        msg=feedback.message,
                    )
                )

        # 达到最大步数后，做一次“最终回答”收敛尝试：
        # 通过强提示让决策器基于已收集证据直接给 ANSWER，避免空结果结束。
        final_observation = self.observer.observe(page)
        final_hint = (
            "Max steps reached. You MUST output ANSWER(text) now based on gathered evidence. "
            "Do not output CLICK/TYPE/SCROLL/WAIT."
        )
        try:
            final_command = self.reasoner.decide(
                goal=goal,
                observation=final_observation,
                history=tuple(history),
                reflection_hint=final_hint,
                negative_memory=tuple(negative_memory[-self.memory_size :]),
            )
            final_action = self.parser.parse(final_command)
            if final_action.name == "ANSWER":
                return AgentRunResult(
                    status="completed",
                    answer=final_action.text or "",
                    steps=self.max_steps,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )
        except Exception:
            # 最终收敛失败时，保持原 max_steps 语义返回。
            pass

        return AgentRunResult(
            status="max_steps",
            answer=None,
            steps=self.max_steps,
            history=tuple(history),
            negative_memory=tuple(negative_memory[-self.memory_size :]),
        )

    def _select_auto_action(
        self,
        *,
        goal: str,
        observation: Observation,
        blocked_hosts: set[str],
    ) -> AgentAction | None:
        """在搜索页基于目标语义选择高置信链接，减少盲目滚动/误点。"""
        if not is_search_result_page(observation):
            return None

        goal_tokens = self._extract_goal_tokens(goal)
        if not goal_tokens:
            return None

        best_element_id: str | None = None
        best_score = 0.0
        for item in observation.elements:
            if item.tag != "a" or not item.id:
                continue
            score = self._score_search_result(
                goal=goal,
                goal_tokens=goal_tokens,
                element=item,
                blocked_hosts=blocked_hosts,
            )
            if score > best_score:
                best_score = score
                best_element_id = item.id

        # 阈值控制：分数太低说明不确定，交回给 LLM 决策。
        if best_element_id and best_score >= 2.5:
            return AgentAction(name="CLICK", element_id=best_element_id)
        return None

    @staticmethod
    def _extract_goal_tokens(goal: str) -> list[str]:
        goal_lower = (goal or "").lower()
        # 中英文分离提取，避免 “python的安装方式” 被粘成一个无法匹配的 token。
        cjk_tokens = re.findall(r"[\u4e00-\u9fff]{2,}", goal_lower)
        latin_tokens = re.findall(r"[a-z0-9]{2,}", goal_lower)
        tokens = cjk_tokens + latin_tokens
        stop_words = {"我想知道", "怎么", "如何", "方式", "教程", "一下", "一个", "这个"}
        dedup: list[str] = []
        seen: set[str] = set()
        for item in tokens:
            if item in stop_words:
                continue
            if item not in seen:
                dedup.append(item)
                seen.add(item)
        return dedup

    def _score_search_result(
        self,
        *,
        goal: str,
        goal_tokens: Sequence[str],
        element: ElementSnapshot,
        blocked_hosts: set[str],
    ) -> float:
        href_raw = (element.href or "").strip()
        if not href_raw:
            return 0.0

        href = href_raw.lower()
        text = (element.text or "").lower()
        full = f"{text} {href}"
        parsed = urlparse(href_raw)
        host = (parsed.netloc or "").lower()
        if host and host in blocked_hosts:
            return 0.0

        # 过滤明显非目标结果或站内跳转链接。
        if href.startswith(("javascript:", "data:", "#")):
            return 0.0
        if any(marker in href for marker in ("google.com/search", "duckduckgo.com/?q=", "bing.com/search?")):
            return 0.0
        if any(marker in href for marker in ("/settings", "/preferences", "/support", "/intl/")) and (
            "google." in host or "duckduckgo.com" in host or "bing.com" in host
        ):
            return 0.0

        score = 0.0
        if href.startswith("https://"):
            score += 0.3
        if host and not any(engine in host for engine in ("google.", "duckduckgo.com", "bing.com")):
            score += 0.5

        for token in goal_tokens:
            if token in text:
                score += 2.2
            if token in href:
                score += 1.6

        goal_lower = (goal or "").lower()
        if any(key in goal_lower for key in ("install", "setup", "安装", "部署", "quickstart", "入门", "文档", "docs")):
            if any(key in full for key in ("install", "setup", "getting-started", "quickstart", "docs", "intro", "guide", "教程", "安装", "入门")):
                score += 1.4

        if any(key in full for key in ("ad", "sponsored", "广告")):
            score -= 1.5

        return score

    @staticmethod
    def _build_search_fallback_url(goal: str) -> str:
        query = quote_plus((goal or "").strip())
        if not query:
            return "https://www.google.com/"
        return (
            "https://www.google.com/search"
            f"?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q={query}"
        )


def build_reasoner_prompt(
    *,
    goal: str,
    observation: Observation,
    history: Sequence[StepRecord],
    reflection_hint: str | None,
    negative_memory: Sequence[str],
    history_limit: int = 5,
    element_limit: int = 80,
) -> str:
    """构建决策 Prompt。

    设计目标：
    - 明确目标、当前状态、可操作元素。
    - 注入近期动作与失败记忆，避免重复踩坑。
    - 强约束输出格式，降低解析失败率。
    """
    lines: list[str] = []
    lines.append("You are a browser automation agent.")
    lines.append(f"Goal: {goal}")
    lines.append(f"Current URL: {observation.url}")
    lines.append(f"Current Title: {observation.title}")
    lines.append("")
    lines.append("Interactive elements (id | tag | text | placeholder | role | href):")
    for item in observation.elements[:element_limit]:
        lines.append(
            f"- {item.id} | {item.tag} | {item.text[:120]} | {item.placeholder[:80]} | {item.role[:40]} | {item.href[:140]}"
        )
    if not observation.elements:
        lines.append("- (no interactive elements detected)")
    lines.append("")

    if history:
        lines.append("Recent actions:")
        for record in history[-history_limit:]:
            lines.append(
                "- step={step} action={action} success={success} changed={changed} msg={msg}".format(
                    step=record.step,
                    action=record.action.compact(),
                    success=record.success,
                    changed=record.page_changed,
                    msg=record.message[:160],
                )
            )
        lines.append("")

    if negative_memory:
        lines.append("Failed attempts to avoid:")
        for item in negative_memory[-history_limit:]:
            lines.append(f"- {item[:180]}")
        lines.append("")

    if reflection_hint:
        lines.append(f"Reflection hint: {reflection_hint}")
        lines.append("")

    lines.append(
        "Output exactly one action in this grammar: "
        "CLICK(id), TYPE(id, text), SCROLL_DOWN(), SCROLL_UP(), WAIT(), ANSWER(text)."
    )
    lines.append("Do not output explanations.")
    return "\n".join(lines)


def observation_fingerprint(observation: Observation) -> str:
    """计算观测指纹，用于判断页面是否发生实质变化。"""
    payload = {
        "url": observation.url,
        "title": observation.title,
        "elements": [
            {
                "id": item.id,
                "tag": item.tag,
                "text": item.text,
                "placeholder": item.placeholder,
                "role": item.role,
                "href": item.href,
                "disabled": item.disabled,
                "in_viewport": item.in_viewport,
            }
            for item in observation.elements
        ],
    }
    raw = json.dumps(payload, ensure_ascii=True, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_human_verification_page(observation: Observation) -> bool:
    """判断当前页面是否命中人机验证。"""
    url = (observation.url or "").lower()
    title = (observation.title or "").lower()
    tokens = [url, title]
    # 额外采样一部分元素文本，提升检测准确度。
    for item in observation.elements[:30]:
        if item.text:
            tokens.append(item.text.lower())

    haystack = " ".join(tokens)
    keywords = (
        "captcha",
        "verify you are human",
        "are you human",
        "human verification",
        "security check",
        "bot check",
        "cloudflare",
        "unusual traffic",
        "before you continue to google",
        "our systems have detected unusual traffic",
        "人机验证",
        "验证你是人类",
        "请完成验证",
        "验证码",
        "检测到异常流量",
    )
    if any(word in haystack for word in keywords):
        return True

    url_markers = (
        "/captcha",
        "captcha?",
        "/challenge",
        "challenge?",
        "/interstitial",
        "/sorry/",
    )
    return any(marker in url for marker in url_markers)


def is_search_result_page(observation: Observation) -> bool:
    """判断当前页面是否是常见搜索引擎结果页。"""
    url = (observation.url or "").lower()
    return (
        ("google." in url and "/search" in url)
        or ("duckduckgo.com" in url and "?q=" in url)
        or ("bing.com/search" in url)
    )


def host_from_url(raw_url: str) -> str:
    """解析 URL 的 host（失败时返回空字符串）。"""
    if not raw_url:
        return ""
    try:
        return (urlparse(raw_url).netloc or "").lower()
    except Exception:
        return ""


def is_login_required_page(observation: Observation) -> bool:
    """判断当前页面是否命中登录墙/登录页。"""
    # 搜索结果页通常会有“登录”入口，不应判定为“必须登录才能继续”。
    if is_search_result_page(observation):
        return False

    url = (observation.url or "").lower()
    title = (observation.title or "").lower()
    tokens = [url, title]
    for item in observation.elements[:40]:
        if item.text:
            tokens.append(item.text.lower())
        if item.placeholder:
            tokens.append(item.placeholder.lower())
    haystack = " ".join(tokens)

    login_keywords = (
        "sign in",
        "signin",
        "log in",
        "login",
        "sign up",
        "register",
        "create account",
        "continue with",
        "forgot password",
        "two-factor",
        "2fa",
        "登录",
        "登入",
        "注册",
        "账户",
        "手机号",
        "邮箱",
        "验证码登录",
        "继续使用",
        "请先登录",
    )
    if any(word in haystack for word in login_keywords):
        return True

    url_markers = (
        "/login",
        "/signin",
        "/sign-in",
        "/auth",
        "/account/login",
        "/accounts/login",
    )
    return any(marker in url for marker in url_markers)


def _apply_stealth_if_available(page: Any, use_stealth: bool) -> None:
    """尽力应用 playwright-stealth，失败时静默降级。

    设计原则：
    - `use_stealth=False` 时完全不执行。
    - 缺少依赖或注入失败时不影响主流程，保持浏览器任务可运行。
    """
    if not use_stealth:
        return
    try:
        from playwright_stealth import stealth_sync  # type: ignore
    except Exception:
        return
    try:
        stealth_sync(page)
    except Exception:
        return


def run_agent_with_playwright(
    *,
    goal: str,
    reasoner: Reasoner,
    start_url: str,
    headless: bool = True,
    max_steps: int = 12,
    keep_window_open_seconds: int = 0,
    min_successful_actions_before_answer: int = 0,
    step_callback: Callable[[StepRecord, Any], None] | None = None,
    use_stealth: bool = True,
    use_human_like: bool = True,
    min_action_delay_seconds: float = 1.0,
    max_action_delay_seconds: float = 3.0,
    user_agent: str | None = None,
    cookies: Sequence[dict[str, Any]] | None = None,
) -> AgentRunResult:
    """Playwright 同步 API 的便捷运行入口。

    Note:
    - This imports Playwright lazily.
    - Callers should run `playwright install` before first browser launch.
    """
    # 延迟导入：只在真正运行浏览器时要求安装 Playwright。
    from playwright.sync_api import sync_playwright  # type: ignore

    with sync_playwright() as pw:
        launch_args: list[str] = []
        if use_stealth:
            # 隐藏部分自动化特征，降低触发风控的概率。
            launch_args.append("--disable-blink-features=AutomationControlled")
        browser = pw.chromium.launch(headless=headless, args=launch_args or None)
        try:
            resolved_user_agent = (user_agent or "").strip()
            if not resolved_user_agent:
                browser_version = getattr(browser, "version", "") or ""
                if browser_version:
                    resolved_user_agent = (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        f"Chrome/{browser_version} Safari/537.36"
                    )

            context_kwargs: dict[str, Any] = {}
            if resolved_user_agent:
                context_kwargs["user_agent"] = resolved_user_agent
            context = browser.new_context(**context_kwargs)
            if cookies:
                try:
                    context.add_cookies(list(cookies))
                except Exception:
                    # cookies 格式不正确时不阻断主流程。
                    pass

            page = context.new_page()
            _apply_stealth_if_available(page, use_stealth=use_stealth)
            agent = BrowserAgent(
                reasoner=reasoner,
                actor=PlaywrightActor(
                    human_like=use_human_like,
                    min_action_delay_seconds=min_action_delay_seconds,
                    max_action_delay_seconds=max_action_delay_seconds,
                ),
                max_steps=max_steps,
                min_successful_actions_before_answer=min_successful_actions_before_answer,
            )
            result = agent.run(
                page=page,
                goal=goal,
                start_url=start_url,
                step_callback=step_callback,
            )
            # 仅在有头模式下保留窗口，便于人工观察执行结果。
            if not headless and keep_window_open_seconds > 0 and hasattr(page, "wait_for_timeout"):
                page.wait_for_timeout(int(keep_window_open_seconds * 1000))
            return result
        finally:
            browser.close()


__all__ = [
    "ActionParseError",
    "ActionParser",
    "AgentAction",
    "AgentRunResult",
    "ActorFeedback",
    "BrowserAgent",
    "DOMObserver",
    "ElementSnapshot",
    "ListReasoner",
    "Observation",
    "PlaywrightActor",
    "PromptCallbackReasoner",
    "Reasoner",
    "StepRecord",
    "build_reasoner_prompt",
    "host_from_url",
    "is_login_required_page",
    "is_search_result_page",
    "is_human_verification_page",
    "observation_fingerprint",
    "run_agent_with_playwright",
]
