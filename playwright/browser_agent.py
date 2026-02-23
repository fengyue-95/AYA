"""基于 Playwright 的浏览器 Agent（不依赖 browser-use）。

设计目标：
1. 通过“感知 -> 决策 -> 执行 -> 反馈”闭环实现可迭代网页操作。
2. 保持实现可测试、可替换（Reasoner/Observer/Actor 都是可插拔组件）。
3. 优先工程可用性：失败可恢复、行为可追踪、结果可审计。
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import random
import re
from typing import Any, Callable, Protocol, Sequence
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlsplit, urlunsplit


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

# Set-of-Mark 可视化标注脚本：
# - 在视口内给每个可交互元素绘制半透明框和编号标签
# - 返回真实绘制成功的元素 ID 顺序（该顺序即视觉编号顺序）
SOM_DRAW_SCRIPT = """
(args) => {
  const ids = Array.isArray(args && args.ids) ? args.ids : [];
  const rootId = "__aya_som_overlay_root__";
  const old = document.getElementById(rootId);
  if (old && old.parentNode) old.parentNode.removeChild(old);

  const root = document.createElement("div");
  root.id = rootId;
  root.style.position = "fixed";
  root.style.left = "0";
  root.style.top = "0";
  root.style.width = "100vw";
  root.style.height = "100vh";
  root.style.pointerEvents = "none";
  root.style.zIndex = "2147483647";
  document.documentElement.appendChild(root);

  const drawnIds = [];
  let visualIndex = 1;

  for (const id of ids) {
    const el = document.querySelector(`[data-agent-id='${id}']`);
    if (!(el instanceof HTMLElement)) continue;
    const rect = el.getBoundingClientRect();
    if (!rect || rect.width < 2 || rect.height < 2) continue;
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const inViewport =
      centerX >= 0 &&
      centerX <= window.innerWidth &&
      centerY >= 0 &&
      centerY <= window.innerHeight;
    if (!inViewport) continue;

    const box = document.createElement("div");
    box.style.position = "fixed";
    box.style.left = `${Math.max(0, rect.left)}px`;
    box.style.top = `${Math.max(0, rect.top)}px`;
    box.style.width = `${Math.max(2, Math.min(rect.width, window.innerWidth - Math.max(0, rect.left)))}px`;
    box.style.height = `${Math.max(2, Math.min(rect.height, window.innerHeight - Math.max(0, rect.top)))}px`;
    box.style.border = "2px solid rgba(0, 190, 255, 0.95)";
    box.style.background = "rgba(0, 190, 255, 0.20)";
    box.style.borderRadius = "6px";
    box.style.boxSizing = "border-box";
    root.appendChild(box);

    const tag = document.createElement("div");
    tag.textContent = String(visualIndex);
    tag.style.position = "fixed";
    tag.style.left = `${Math.max(0, rect.left)}px`;
    tag.style.top = `${Math.max(0, rect.top - 20)}px`;
    tag.style.background = "rgba(0, 190, 255, 0.96)";
    tag.style.color = "#04141e";
    tag.style.font = "700 12px/1.2 -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
    tag.style.padding = "2px 6px";
    tag.style.borderRadius = "4px";
    tag.style.boxShadow = "0 1px 4px rgba(0,0,0,0.24)";
    root.appendChild(tag);

    drawnIds.push(id);
    visualIndex += 1;
  }

  return drawnIds;
}
"""

SOM_CLEAR_SCRIPT = """
() => {
  const root = document.getElementById("__aya_som_overlay_root__");
  if (root && root.parentNode) root.parentNode.removeChild(root);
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
    som_index: int | None = None


@dataclass(frozen=True)
class Observation:
    """一次页面观测结果（传给决策器的最小上下文）。"""

    url: str
    title: str
    elements: tuple[ElementSnapshot, ...]
    som_image_base64: str | None = None

    def element_id_set(self) -> set[str]:
        """返回当前页面可用元素 ID 集合，用于动作预检。"""
        return {item.id for item in self.elements}

    def id_from_som_index(self, index: int) -> str | None:
        """根据视觉编号找到对应元素 ID。"""
        if index <= 0:
            return None
        for item in self.elements:
            if item.som_index == index:
                return item.id
        return None


@dataclass(frozen=True)
class AgentAction:
    """结构化动作对象。"""

    name: str
    element_id: str | None = None
    som_index: int | None = None
    text: str | None = None

    def compact(self) -> str:
        """输出单行动作签名，便于日志和历史记录展示。"""
        if self.name == "CLICK":
            if self.element_id:
                return f"CLICK({self.element_id})"
            if self.som_index:
                return f"CLICK({self.som_index})"
            return "CLICK()"
        if self.name == "TYPE":
            if self.element_id:
                return f"TYPE({self.element_id}, {self.text!r})"
            if self.som_index:
                return f"TYPE({self.som_index}, {self.text!r})"
            return f"TYPE(?, {self.text!r})"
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
    final_url: str | None = None
    final_title: str | None = None
    final_content_snippets: tuple[str, ...] = ()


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
            element_id, som_index = self._parse_target(parts[0])
            if not element_id and som_index is None:
                raise ActionParseError("CLICK target is empty")
            return AgentAction(name="CLICK", element_id=element_id, som_index=som_index)

        if action_name == "TYPE":
            parts = self._split_args(raw_args)
            if len(parts) != 2:
                raise ActionParseError("TYPE expects 2 arguments")
            element_id, som_index = self._parse_target(parts[0])
            text_arg = self._strip_quote(parts[1])
            if not element_id and som_index is None:
                raise ActionParseError("TYPE target is empty")
            return AgentAction(
                name="TYPE",
                element_id=element_id,
                som_index=som_index,
                text=text_arg,
            )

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
            target_raw = data.get("id")
            if target_raw is None:
                target_raw = data.get("element_id")
            if target_raw is None:
                target_raw = data.get("index")
            element_id, som_index = self._parse_target(target_raw)
            if not element_id and som_index is None:
                raise ActionParseError("CLICK target is empty")
            return AgentAction(name="CLICK", element_id=element_id, som_index=som_index)
        if action_name == "TYPE":
            target_raw = data.get("id")
            if target_raw is None:
                target_raw = data.get("element_id")
            if target_raw is None:
                target_raw = data.get("index")
            element_id, som_index = self._parse_target(target_raw)
            text_value = str(data.get("text") or "")
            if not element_id and som_index is None:
                raise ActionParseError("TYPE target is empty")
            return AgentAction(
                name="TYPE",
                element_id=element_id,
                som_index=som_index,
                text=text_value,
            )
        return AgentAction(name="ANSWER", text=str(data.get("text") or data.get("answer") or ""))

    @staticmethod
    def _strip_quote(value: str) -> str:
        """去除参数首尾引号（若存在）。"""
        value = (value or "").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            return value[1:-1]
        return value

    def _parse_target(self, value: Any) -> tuple[str | None, int | None]:
        """解析动作目标：支持 element_id 与视觉编号两种格式。"""
        token = self._strip_quote(str(value or ""))
        if not token:
            return None, None
        # 支持 CLICK(5)、CLICK(#5)、CLICK(index_5) 这三种视觉编号写法。
        if token.isdigit():
            number = int(token)
            return (None, number) if number > 0 else (None, None)
        if token.startswith("#") and token[1:].isdigit():
            number = int(token[1:])
            return (None, number) if number > 0 else (None, None)
        lowered = token.lower()
        if lowered.startswith("index_") and lowered[6:].isdigit():
            number = int(lowered[6:])
            return (None, number) if number > 0 else (None, None)
        return token, None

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
        enable_set_of_mark: bool = False,
    ) -> None:
        self.viewport_only = viewport_only
        self.max_elements = max_elements
        self.wait_network_idle = wait_network_idle
        self.wait_timeout_ms = wait_timeout_ms
        self.enable_set_of_mark = enable_set_of_mark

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

        som_image_base64: str | None = None
        if self.enable_set_of_mark and elements:
            # SoM 仅用于感知输入给多模态模型，不改变页面业务状态。
            index_map = self._build_som_index_map(page, [item.id for item in elements])
            if index_map:
                elements = [
                    ElementSnapshot(
                        id=item.id,
                        tag=item.tag,
                        text=item.text,
                        placeholder=item.placeholder,
                        role=item.role,
                        href=item.href,
                        disabled=item.disabled,
                        in_viewport=item.in_viewport,
                        som_index=index_map.get(item.id),
                    )
                    for item in elements
                ]
                som_image_base64 = self._capture_som_screenshot(page)
            else:
                self._clear_som_overlay(page)

        return Observation(
            url=str(payload.get("url") or ""),
            title=str(payload.get("title") or ""),
            elements=tuple(elements[: self.max_elements]),
            som_image_base64=som_image_base64,
        )

    def _build_som_index_map(self, page: Any, ids: Sequence[str]) -> dict[str, int]:
        """绘制 SoM 覆盖层并返回 ID -> 视觉编号映射。"""
        drawn_ids: list[str] = []
        try:
            result = page.evaluate(SOM_DRAW_SCRIPT, {"ids": list(ids)})
            if isinstance(result, list):
                for item in result:
                    sid = str(item or "").strip()
                    if sid:
                        drawn_ids.append(sid)
        except Exception:
            drawn_ids = []
        return {sid: idx for idx, sid in enumerate(drawn_ids, start=1)}

    def _capture_som_screenshot(self, page: Any) -> str | None:
        """截图并在返回前清理 SoM 覆盖层。"""
        try:
            image_bytes = page.screenshot(type="png", full_page=False)
            if isinstance(image_bytes, (bytes, bytearray)) and image_bytes:
                return base64.b64encode(image_bytes).decode("ascii")
            return None
        except Exception:
            return None
        finally:
            self._clear_som_overlay(page)

    @staticmethod
    def _clear_som_overlay(page: Any) -> None:
        try:
            page.evaluate(SOM_CLEAR_SCRIPT)
        except Exception:
            pass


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
            try:
                page.wait_for_load_state("networkidle", timeout=self.action_timeout_ms)
            except Exception:
                # 某些站点会长期保持网络连接（轮询/流式），
                # 此时 networkidle 超时不应把已执行成功的动作判为失败。
                pass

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
        blocked_search_hosts: set[str] = set()
        visited_url_keys: set[str] = set()
        auto_scroll_counts: dict[str, int] = {}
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
            else:
                current_key = self._url_cache_key(before.url)
                if current_key:
                    visited_url_keys.add(current_key)
            login_page_info_hint: str | None = None

            # 命中人机验证时，优先回退到搜索结果并换源继续，避免直接中断整任务。
            if is_human_verification_page(before):
                current_host = host_from_url(before.url)
                if current_host:
                    self._add_blocked_host_tokens(blocked_hosts, current_host)
                    blocked_search_hosts.add(current_host)
                for recent_host in self._collect_recent_external_hosts(history=history):
                    self._add_blocked_host_tokens(blocked_hosts, recent_host)

                recovery_url = self._select_recovery_search_url(
                    goal=goal,
                    last_search_url=last_search_url,
                    blocked_search_hosts=blocked_search_hosts,
                )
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
                    msg = "human_verification_skipped" + (f":{current_host}" if current_host else "")
                    record = StepRecord(
                        step=step,
                        command="SKIP_HUMAN_VERIFICATION_SITE",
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
                        f"step={step} human_verification host={current_host or '(unknown)'}"
                    )
                    no_change_streak = 0 if changed else (no_change_streak + 1)
                    continue

                record = StepRecord(
                    step=step,
                    command="SKIP_HUMAN_VERIFICATION_SITE",
                    action=AgentAction(name="WAIT"),
                    success=False,
                    message="human_verification_detected_no_recovery",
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
                        "检测到站点人机验证（CAPTCHA），且无法回退到可用搜索页。"
                        "请手动通过验证后重试，或提供更直接的 start_url。"
                    ),
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                )

            # 命中登录墙时，自动跳过当前站点并切换其他结果。
            # 注意：搜索结果页常带“登录”入口，不应被识别为登录墙。
            if is_login_required_page(before) and not is_search_result_page(before):
                if self._is_page_info_sufficient_for_goal(goal=goal, observation=before):
                    # 页面虽可能要求登录继续深挖，但当前可见信息已足以回答问题，
                    # 此时不应直接回退搜索页，应优先让决策器尝试总结。
                    login_page_info_hint = (
                        "This page may require login for deeper browsing, "
                        "but visible content already contains relevant evidence. "
                        "Prefer ANSWER when information is sufficient."
                    )
                else:
                    current_host = host_from_url(before.url)
                    if current_host:
                        self._add_blocked_host_tokens(blocked_hosts, current_host)
                    for recent_host in self._collect_recent_external_hosts(history=history):
                        self._add_blocked_host_tokens(blocked_hosts, recent_host)

                    recovery_url = self._select_recovery_search_url(
                        goal=goal,
                        last_search_url=last_search_url,
                        blocked_search_hosts=blocked_search_hosts,
                    )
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
            if login_page_info_hint:
                reflection_hint = (
                    f"{reflection_hint} {login_page_info_hint}".strip()
                    if reflection_hint
                    else login_page_info_hint
                )

            # 若当前页面信息已足够回答目标，优先尝试提前收敛为 ANSWER，
            # 避免在已拿到证据后仍重复点击直到 max_steps。
            early_answer = self._try_early_answer_from_observation(
                goal=goal,
                observation=before,
                history=history,
                negative_memory=negative_memory,
                successful_actions=successful_actions,
            )
            if early_answer is not None:
                return AgentRunResult(
                    status="completed",
                    answer=early_answer,
                    steps=step,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                    final_url=before.url,
                    final_title=before.title,
                    final_content_snippets=observation_content_snippets(before),
                )

            auto_scroll = self._select_auto_scroll_action(
                goal=goal,
                observation=before,
                history=history,
                no_change_streak=no_change_streak,
                auto_scroll_counts=auto_scroll_counts,
            )
            if auto_scroll is not None:
                command = f"AUTO_{auto_scroll.compact()}"
                action = auto_scroll
                page_key = self._url_cache_key(before.url) or (before.url or "")
                auto_scroll_counts[page_key] = auto_scroll_counts.get(page_key, 0) + 1
            else:
                auto_action = self._select_auto_action(
                    goal=goal,
                    observation=before,
                    blocked_hosts=blocked_hosts,
                    visited_url_keys=visited_url_keys,
                    avoided_element_ids=self._collect_stuck_click_ids(
                        history=history,
                        current_url=before.url,
                    ),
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
                if (
                    not self._goal_requests_link(goal)
                    and self._is_link_only_answer(action.text or "")
                ):
                    msg = "answer_blocked_link_only"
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
                if self._goal_requires_procedural_answer(goal):
                    required_actions = max(self.min_successful_actions_before_answer, 2)
                    if successful_actions < required_actions:
                        msg = (
                            "answer_blocked_need_more_evidence:"
                            f"successful_actions={successful_actions},required={required_actions}"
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
                    final_url=before.url,
                    final_title=before.title,
                    final_content_snippets=observation_content_snippets(before),
                )

            action = self._resolve_som_action(action, before)
            if action.som_index is not None and not action.element_id:
                msg = f"som_index_not_found:{action.som_index}"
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

            if action.name == "CLICK" and is_search_result_page(before):
                target_url = self._extract_click_target_url(before, action.element_id or "")
                target_key = self._url_cache_key(target_url)
                if target_key and target_key in visited_url_keys:
                    msg = f"skip_revisit_url:{target_key}"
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
                    final_url=after.url,
                    final_title=after.title,
                    final_content_snippets=observation_content_snippets(after),
                )

            if feedback.success and action.name == "CLICK" and changed:
                before_host = host_from_url(before.url)
                after_host = host_from_url(after.url)
                after_key = self._url_cache_key(after.url)
                if after_key:
                    visited_url_keys.add(after_key)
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
                if (
                    not self._goal_requests_link(goal)
                    and self._is_link_only_answer(final_action.text or "")
                ):
                    raise ValueError("final_answer_link_only")
                return AgentRunResult(
                    status="completed",
                    answer=final_action.text or "",
                    steps=self.max_steps,
                    history=tuple(history),
                    negative_memory=tuple(negative_memory[-self.memory_size :]),
                    final_url=final_observation.url,
                    final_title=final_observation.title,
                    final_content_snippets=observation_content_snippets(final_observation),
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
            final_url=final_observation.url,
            final_title=final_observation.title,
            final_content_snippets=observation_content_snippets(final_observation),
        )

    def _select_auto_action(
        self,
        *,
        goal: str,
        observation: Observation,
        blocked_hosts: set[str],
        visited_url_keys: set[str] | None = None,
        avoided_element_ids: set[str] | None = None,
    ) -> AgentAction | None:
        """在搜索页基于目标语义选择高置信链接，减少盲目滚动/误点。"""
        if not is_search_result_page(observation):
            return None

        avoided_ids = avoided_element_ids or set()
        visited_keys = visited_url_keys or set()
        goal_tokens = self._extract_goal_tokens(goal)
        if not goal_tokens:
            return None

        best_element_id: str | None = None
        best_score = 0.0
        for item in observation.elements:
            if item.tag != "a" or not item.id:
                continue
            if item.id in avoided_ids:
                continue
            href_key = self._url_cache_key(item.href)
            if href_key and href_key in visited_keys:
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

    def _select_auto_scroll_action(
        self,
        *,
        goal: str,
        observation: Observation,
        history: Sequence[StepRecord],
        no_change_streak: int,
        auto_scroll_counts: dict[str, int],
    ) -> AgentAction | None:
        """在内容页连续卡住时自动下探滚动，避免停在首屏。"""
        if is_search_result_page(observation):
            return None
        if not self._goal_requires_procedural_answer(goal):
            return None
        if no_change_streak < self.max_no_change_steps:
            return None

        page_key = self._url_cache_key(observation.url) or (observation.url or "")
        if auto_scroll_counts.get(page_key, 0) >= 3:
            return None

        # 避免出现“连续空转滚动”。
        recent = list(history[-2:])
        if recent and all(item.action.name == "SCROLL_DOWN" and not item.page_changed for item in recent):
            return None
        return AgentAction(name="SCROLL_DOWN")

    @staticmethod
    def _collect_stuck_click_ids(*, history: Sequence[StepRecord], current_url: str, window: int = 6) -> set[str]:
        """收集近期“同页点击但无变化”的元素，供 auto-click 避让。"""
        blocked: set[str] = set()
        for item in history[-window:]:
            if item.action.name != "CLICK":
                continue
            if not item.action.element_id:
                continue
            if item.page_changed:
                continue
            if (item.before_url or "") != (current_url or ""):
                continue
            blocked.add(item.action.element_id)
        return blocked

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
        if host and self._host_matches_blocked(host, blocked_hosts):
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
    def _host_matches_blocked(host: str, blocked_hosts: set[str]) -> bool:
        """判断 host 是否命中已阻塞域名（支持子域匹配）。"""
        normalized = (host or "").lower().strip(".")
        if not normalized:
            return False
        for token in blocked_hosts:
            item = (token or "").lower().strip(".")
            if not item:
                continue
            if normalized == item or normalized.endswith(f".{item}"):
                return True
        return False

    def _add_blocked_host_tokens(self, blocked_hosts: set[str], host: str) -> None:
        """把 host 及其 www 变体加入阻塞集合。"""
        normalized = (host or "").lower().strip(".")
        if not normalized:
            return
        blocked_hosts.add(normalized)
        if normalized.startswith("www."):
            blocked_hosts.add(normalized[4:])
        else:
            blocked_hosts.add(f"www.{normalized}")

    @staticmethod
    def _collect_recent_external_hosts(*, history: Sequence[StepRecord], window: int = 6) -> set[str]:
        """回收近期从搜索页点进外站的 host，用于登录/验证码后的整站避让。"""
        hosts: set[str] = set()
        for item in history[-window:]:
            if item.action.name != "CLICK" or not item.success or not item.page_changed:
                continue
            before_host = host_from_url(item.before_url)
            after_host = host_from_url(item.after_url)
            if (
                before_host in SEARCH_ENGINE_HOSTS
                and after_host
                and after_host not in SEARCH_ENGINE_HOSTS
            ):
                hosts.add(after_host)
        return hosts

    @staticmethod
    def _extract_click_target_url(observation: Observation, element_id: str) -> str:
        if not element_id:
            return ""
        for item in observation.elements:
            if item.id == element_id:
                return item.href or ""
        return ""

    @staticmethod
    def _url_cache_key(raw_url: str) -> str:
        """构建 URL 缓存键，过滤常见跟踪参数，避免同页重复进入。"""
        source = (raw_url or "").strip()
        if not source:
            return ""
        try:
            parsed = urlsplit(source)
        except Exception:
            return ""
        if parsed.scheme not in {"http", "https"}:
            return ""

        netloc = (parsed.netloc or "").lower()
        path = parsed.path or "/"

        # Google 常见跳转链接：/url?q=target，缓存时使用真实 target。
        if "google." in netloc and path == "/url":
            params = dict(parse_qsl(parsed.query, keep_blank_values=False))
            target = (params.get("q") or "").strip()
            if target:
                return BrowserAgent._url_cache_key(target)

        skip_keys = {
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_term",
            "utm_content",
            "gclid",
            "fbclid",
            "source",
            "ref",
            "sei",
            "ved",
            "sa",
            "ei",
        }
        kept_items: list[tuple[str, str]] = []
        for key, value in parse_qsl(parsed.query, keep_blank_values=False):
            name = (key or "").lower()
            if not name:
                continue
            if name in skip_keys or name.startswith("utm_"):
                continue
            kept_items.append((name, value))
        kept_items.sort()
        clean_query = urlencode(kept_items, doseq=True)
        return urlunsplit((parsed.scheme.lower(), netloc, path, clean_query, ""))

    @staticmethod
    def _select_recovery_search_url(
        *,
        goal: str,
        last_search_url: str | None,
        blocked_search_hosts: set[str],
    ) -> str:
        """选择回退搜索页，优先用上次搜索页，否则切换到未被封锁的搜索引擎。"""
        if last_search_url:
            last_host = host_from_url(last_search_url)
            if not last_host or last_host not in blocked_search_hosts:
                return last_search_url
        return BrowserAgent._build_search_fallback_url(goal, excluded_hosts=blocked_search_hosts)

    @staticmethod
    def _build_search_fallback_url(goal: str, excluded_hosts: set[str] | None = None) -> str:
        query = quote_plus((goal or "").strip())
        excluded = {item.lower() for item in (excluded_hosts or set())}
        if not query:
            # 无查询词时，退化到任一未被排除的搜索首页。
            for host, url in (
                ("www.google.com", "https://www.google.com/"),
                ("www.bing.com", "https://www.bing.com/"),
                ("duckduckgo.com", "https://duckduckgo.com/"),
            ):
                if host not in excluded:
                    return url
            return "https://www.google.com/"

        candidates = [
            (
                "www.google.com",
                "https://www.google.com/search"
                f"?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q={query}",
            ),
            ("www.bing.com", f"https://www.bing.com/search?q={query}"),
            ("duckduckgo.com", f"https://duckduckgo.com/?q={query}"),
        ]
        for host, url in candidates:
            if host not in excluded:
                return url
        # 全部命中排除时兜底返回 google，保证函数总能返回 URL。
        return candidates[0][1]

    @staticmethod
    def _resolve_som_action(action: AgentAction, observation: Observation) -> AgentAction:
        """把视觉编号动作映射为真实 element_id。"""
        if action.som_index is None or action.element_id:
            return action
        resolved_id = observation.id_from_som_index(action.som_index)
        return AgentAction(
            name=action.name,
            element_id=resolved_id,
            som_index=action.som_index,
            text=action.text,
        )

    def _is_page_info_sufficient_for_goal(self, *, goal: str, observation: Observation) -> bool:
        """判断当前可见内容是否已足以回答目标问题。

        用于登录页分流：避免“误判登录页后直接跳回搜索”，导致丢失可用信息。
        """
        goal_tokens = self._extract_goal_tokens(goal)
        goal_tokens = self._expand_goal_tokens(goal, goal_tokens)
        if not goal_tokens:
            return False

        title_text = (observation.title or "").strip().lower()
        rich_texts: list[str] = []
        for item in observation.elements:
            text = (item.text or "").strip()
            # 输入框、按钮上的短词通常不构成可回答证据。
            if item.tag in {"input", "textarea", "select", "button"} and len(text) < 20:
                continue
            if len(text) >= 12:
                rich_texts.append(text.lower())

        if len(rich_texts) < 2:
            return False

        haystack = " ".join([title_text, *rich_texts]).strip()
        if not haystack:
            return False

        matched_tokens = 0
        for token in goal_tokens:
            if token and token in haystack:
                matched_tokens += 1

        # “相关度”与“信息量”双阈值，尽量降低误放行。
        coverage = matched_tokens / max(1, len(goal_tokens))
        content_chars = sum(len(item) for item in rich_texts)
        return (matched_tokens >= 2 and content_chars >= 120) or (
            coverage >= 0.55 and content_chars >= 90
        )

    def _is_answer_grounded_and_detailed(self, *, goal: str, answer: str, observation: Observation) -> bool:
        """校验 ANSWER 质量：需具备一定详细度，并与页面可见内容存在关联。"""
        text = (answer or "").strip()
        if len(text) < 48:
            return False

        if self._goal_requires_procedural_answer(goal):
            has_steps = bool(re.search(r"(^|\n)\s*(\d+\.)\s*", text))
            has_sequence_words = any(word in text for word in ("首先", "然后", "最后", "接着", "步骤"))
            if not (has_steps or has_sequence_words):
                return False

        evidence_text = " ".join(
            [observation.title or ""]
            + [item.text for item in observation.elements[:24] if (item.text or "").strip()]
        ).strip()
        if not evidence_text:
            # 无可见证据可比对时，仅做长度约束。
            return len(text) >= 64

        answer_tokens = set(self._expand_goal_tokens(text, self._extract_goal_tokens(text)))
        evidence_tokens = set(self._expand_goal_tokens(evidence_text, self._extract_goal_tokens(evidence_text)))
        overlap = [token for token in answer_tokens if token in evidence_tokens and len(token) >= 2]
        if overlap:
            return True

        # 回退：至少包含页面标题里的一个非停用短语。
        title_tokens = self._expand_goal_tokens(observation.title or "", self._extract_goal_tokens(observation.title or ""))
        return any(token in text for token in title_tokens if len(token) >= 2)

    def _try_early_answer_from_observation(
        self,
        *,
        goal: str,
        observation: Observation,
        history: Sequence[StepRecord],
        negative_memory: Sequence[str],
        successful_actions: int,
    ) -> str | None:
        """基于当前页面尝试提前收敛答案。

        策略：
        1) 仅在非搜索结果页触发，避免“还没点进结果就总结”。
        2) 仅在页面信息量与目标相关性达到阈值时触发。
        3) 强提示决策器输出 ANSWER，并对答案做“非链接化 + 证据关联”校验。
        """
        # 脚本回放模式不做提前收敛，避免消费既定动作序列。
        if isinstance(self.reasoner, ListReasoner):
            return None
        if is_search_result_page(observation):
            return None
        if not self._is_page_info_sufficient_for_goal(goal=goal, observation=observation):
            return None

        # 保留最小交互门槛，避免过早总结；流程类问题默认至少完成 1 次有效交互。
        required_actions = self.min_successful_actions_before_answer
        if self._goal_requires_procedural_answer(goal):
            required_actions = max(required_actions, 1)
        if successful_actions < required_actions:
            return None

        try:
            command = self.reasoner.decide(
                goal=goal,
                observation=observation,
                history=tuple(history),
                reflection_hint=(
                    "Information appears sufficient for the goal. "
                    "Output ANSWER(text) now with concrete steps/facts based on visible page evidence. "
                    "Do not output CLICK/TYPE/SCROLL/WAIT."
                ),
                negative_memory=tuple(negative_memory[-self.memory_size :]),
            )
            action = self.parser.parse(command)
        except Exception:
            return None

        if action.name != "ANSWER":
            return None

        answer = (action.text or "").strip()
        if not answer:
            return None
        if not self._goal_requests_link(goal) and self._is_link_only_answer(answer):
            return None
        if not self._is_answer_grounded_and_detailed(
            goal=goal,
            answer=answer,
            observation=observation,
        ):
            return None
        return answer

    @staticmethod
    def _goal_requires_procedural_answer(goal: str) -> bool:
        """目标是否倾向于“步骤/方法类”回答。"""
        text = (goal or "").lower()
        keywords = (
            "install",
            "setup",
            "how to",
            "step",
            "guide",
            "tutorial",
            "安装",
            "怎么",
            "如何",
            "步骤",
            "方式",
            "教程",
            "方案",
            "流程",
        )
        return any(word in text for word in keywords)

    @staticmethod
    def _goal_requests_link(goal: str) -> bool:
        """目标是否明确要求“只要链接/网址”。"""
        text = (goal or "").lower()
        keywords = (
            "link",
            "url",
            "website",
            "official site",
            "官网链接",
            "网址",
            "链接",
            "官网地址",
        )
        return any(word in text for word in keywords)

    @staticmethod
    def _is_link_only_answer(answer: str) -> bool:
        """识别“仅推荐去某链接查看”的低信息量回答。"""
        text = (answer or "").strip()
        if not text:
            return True
        lower = text.lower()
        has_url = ("http://" in lower) or ("https://" in lower) or ("www." in lower)
        if not has_url:
            return False
        has_steps = bool(re.search(r"(^|\n)\s*(\d+\.)\s*", text))
        has_action_words = any(
            word in text
            for word in ("首先", "然后", "最后", "执行", "命令", "1.", "2.", "3.")
        )
        referral_words = any(
            word in text
            for word in ("访问", "查看", "详见", "官网", "获取安装步骤", "参考", "请看", "跳转")
        )
        is_short = len(text) <= 220
        return has_url and is_short and referral_words and not (has_steps or has_action_words)

    @staticmethod
    def _expand_goal_tokens(goal: str, base_tokens: Sequence[str]) -> list[str]:
        """补充分词：对中文长串做连接词拆分，提升匹配覆盖率。"""
        raw = (goal or "").lower()
        stop_words = {
            "我想知道",
            "怎么",
            "如何",
            "方式",
            "教程",
            "一下",
            "一个",
            "这个",
            "什么",
            "请问",
            "帮我",
            "告诉我",
            "方案",
        }
        tokens: list[str] = []
        seen: set[str] = set()

        def _push(value: str) -> None:
            item = (value or "").strip()
            # 去除中文结构助词前缀，避免产生“的安装方式”这类低质量 token。
            item = re.sub(r"^的+", "", item)
            if len(item) < 2 or item in stop_words or item in seen:
                return
            seen.add(item)
            tokens.append(item)

        for item in base_tokens:
            _push(item)
            # 对“安装方式/安装步骤/安装教程”类词做后缀拆分，
            # 提升目标词与页面证据的匹配概率。
            for suffix in ("方式", "步骤", "教程", "方法", "流程", "指南"):
                if item.endswith(suffix) and len(item) - len(suffix) >= 2:
                    _push(item[: -len(suffix)])

        # 先提取中文段，再按常见连接词拆开。
        for segment in re.split(r"[^\u4e00-\u9fff]+", raw):
            text = (segment or "").strip()
            if len(text) < 2:
                continue
            _push(text)
            for suffix in ("方式", "步骤", "教程", "方法", "流程", "指南"):
                if text.endswith(suffix) and len(text) - len(suffix) >= 2:
                    _push(text[: -len(suffix)])
            for piece in re.split(r"(?:到|和|与|或|及|的|是|在|去|从|以及)", text):
                _push(piece)
                for suffix in ("方式", "步骤", "教程", "方法", "流程", "指南"):
                    if piece.endswith(suffix) and len(piece) - len(suffix) >= 2:
                        _push(piece[: -len(suffix)])

        for latin in re.findall(r"[a-z0-9]{2,}", raw):
            _push(latin)
        return tokens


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
    if any(item.som_index for item in observation.elements):
        lines.append("Visual SoM index is available. Prefer referring to numeric index when helpful.")
        lines.append("")
    lines.append("Interactive elements (id | tag | text | placeholder | role | href):")
    for item in observation.elements[:element_limit]:
        som_part = f"#{item.som_index} | " if item.som_index else ""
        lines.append(
            f"- {som_part}{item.id} | {item.tag} | {item.text[:120]} | {item.placeholder[:80]} | {item.role[:40]} | {item.href[:140]}"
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


def build_visual_reasoner_prompt(
    *,
    goal: str,
    observation: Observation,
    history: Sequence[StepRecord],
    reflection_hint: str | None,
    negative_memory: Sequence[str],
    history_limit: int = 5,
    element_limit: int = 80,
) -> str:
    """构建多模态视觉推理 Prompt（Set-of-Mark 版本）。"""
    lines: list[str] = []
    lines.append("You are a browser automation agent with visual Set-of-Mark (SoM) input.")
    lines.append(f"Goal: {goal}")
    lines.append(f"Current URL: {observation.url}")
    lines.append(f"Current Title: {observation.title}")
    lines.append("")
    lines.append(
        "The screenshot contains numbered boxes. Use the number as target index. "
        "Output exactly one action: CLICK(index), TYPE(index, text), SCROLL_DOWN(), SCROLL_UP(), WAIT(), ANSWER(text)."
    )
    lines.append("Do not output explanations.")
    lines.append("")
    lines.append("Indexed hints (index | id | tag | text | placeholder | href):")
    for item in observation.elements[:element_limit]:
        index = item.som_index if item.som_index is not None else -1
        lines.append(
            f"- {index} | {item.id} | {item.tag} | {item.text[:120]} | {item.placeholder[:80]} | {item.href[:140]}"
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


def observation_content_snippets(observation: Observation, limit: int = 6) -> tuple[str, ...]:
    """提取页面可见内容片段，用于最终总结阶段的证据注入。"""
    snippets: list[str] = []
    seen: set[str] = set()
    for item in observation.elements:
        text = (item.text or "").strip()
        if len(text) < 16:
            continue
        compact = re.sub(r"\s+", " ", text)
        if compact in seen:
            continue
        seen.add(compact)
        snippets.append(compact[:220])
        if len(snippets) >= limit:
            break
    return tuple(snippets)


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
    url_markers = (
        "/login",
        "/signin",
        "/sign-in",
        "/auth",
        "/account/login",
        "/accounts/login",
    )
    url_login_hit = any(marker in url for marker in url_markers)

    auth_keywords = (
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
        "请先登录",
        "继续使用",
        "立即登录",
    )
    wall_keywords = (
        "please sign in to continue",
        "login to continue",
        "you must sign in",
        "requires sign in",
        "请先登录后查看",
        "登录后可见",
        "登录后查看",
        "需要登录",
        "仅登录用户可见",
        "仅限会员",
    )
    password_keywords = ("password", "密码")
    id_keywords = ("email", "phone", "手机号", "邮箱", "account", "用户名", "username")

    auth_keyword_hits = 0
    strong_wall_hit = any(word in title for word in wall_keywords)
    password_field_hit = False
    identity_field_hit = False
    auth_cta_hits = 0
    content_chars = 0

    for item in observation.elements[:80]:
        text = (item.text or "").strip().lower()
        placeholder = (item.placeholder or "").strip().lower()
        combined = f"{text} {placeholder}".strip()
        if not combined:
            continue

        if any(word in combined for word in auth_keywords):
            auth_keyword_hits += 1
        if any(word in combined for word in wall_keywords):
            strong_wall_hit = True
        if any(word in combined for word in password_keywords):
            password_field_hit = True
        if any(word in combined for word in id_keywords):
            identity_field_hit = True
        if item.tag in {"button", "a"} and any(word in text for word in ("登录", "sign in", "login", "continue")):
            auth_cta_hits += 1

        # 将正文型文本视为“可直接访问的信息量”。
        if len(text) >= 24 and not any(word in text for word in auth_keywords):
            content_chars += len(text)

    # 强门禁信号：直接判定为登录墙。
    if strong_wall_hit:
        return True
    if url_login_hit and (password_field_hit or identity_field_hit or auth_cta_hits >= 1):
        return True
    if password_field_hit and identity_field_hit:
        return True

    # 弱信号：仅当正文信息很少时才判定登录墙，避免“有登录按钮的内容页”误伤。
    weak_auth_signal = auth_keyword_hits >= 2 or auth_cta_hits >= 2
    if weak_auth_signal and content_chars < 100:
        return True
    return False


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
    enable_set_of_mark: bool = False,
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
                observer=DOMObserver(enable_set_of_mark=enable_set_of_mark),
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
    "build_visual_reasoner_prompt",
    "host_from_url",
    "is_login_required_page",
    "is_search_result_page",
    "is_human_verification_page",
    "observation_fingerprint",
    "run_agent_with_playwright",
]
