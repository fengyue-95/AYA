"""MVP planner.

职责：
1. 把用户目标拆成可执行步骤（PlanStep）
2. 为步骤补齐 tool/tool_args 建议
3. 在失败后按最小影响原则做 replan
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Sequence

from manus.contracts import Plan, PlanStep, StepStatus
from service.common.langchain_factory import build_chat_llm


_SPLIT_PATTERN = re.compile(r"(?:\n+|[。；;]|然后|并且|接着|最后)")
_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")

# 可注入自定义计划生成器，便于测试或替换实现。
PlanGenerator = Callable[[str, list[dict[str, str]]], dict[str, Any] | str | None]


def _resolve_max_steps(max_steps: int | None) -> int:
    """解析 planner 最大步骤数配置。

    优先级：
    1) 显式传入 max_steps
    2) 环境变量 MANUS_MAX_STEPS
    3) 默认值 4
    """
    if max_steps is not None:
        return max(1, int(max_steps))
    raw = os.getenv("MANUS_MAX_STEPS", "").strip()
    if not raw:
        return 4
    try:
        return max(1, int(raw))
    except ValueError:
        return 4


class Planner:
    """最小可用规划器。

    默认策略：
    - 先走 LLM 规划（可注入自定义 generator）
    - 若 LLM 不可用或输出不可解析，回退规则拆分
    """

    def __init__(
        self,
        max_steps: int | None = None,
        plan_generator: PlanGenerator | None = None,
    ) -> None:
        self._max_steps = _resolve_max_steps(max_steps)
        self._plan_generator = plan_generator

    @staticmethod
    def _normalize_tools(tools: Sequence[Any] | None) -> list[dict[str, str]]:
        """提取可供 planner 使用的工具描述。

        仅保留 name / description，防止把复杂对象直接塞进 prompt。
        """
        out: list[dict[str, str]] = []
        if not tools:
            return out
        for item in tools:
            name = str(getattr(item, "name", "") or "").strip()
            if not name:
                continue
            description = str(getattr(item, "description", "") or "").strip()
            out.append({"name": name, "description": description[:300]})
        return out

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        """从模型输出中提取 JSON 对象。

        兼容场景：
        - 纯 JSON 文本
        - ```json fenced block
        - 文本里夹杂一个 JSON 对象
        """
        text = (raw or "").strip()
        if not text:
            return None
        if text.startswith("```"):
            text = text.strip("`")
            # 兼容 ```json ... ``` 场景
            lines = [line for line in text.splitlines() if line.strip().lower() != "json"]
            text = "\n".join(lines).strip()
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

        match = _JSON_BLOCK_PATTERN.search(raw or "")
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    @staticmethod
    def _build_planner_llm() -> Any | None:
        """构建 Planner 专用 LLM 客户端。

        关键点：
        - 使用 temperature=0 降低规划随机性
        - 未配置 API key 时直接返回 None（触发回退策略）
        """
        provider = os.getenv("CHAT_PROVIDER", "openai").strip().lower()
        if provider == "deepseek":
            api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
            base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip() or None
            model = os.getenv("DEEPSEEK_CHAT_MODEL", "").strip() or os.getenv(
                "DEEPSEEK_MODEL", "deepseek-chat"
            )
        else:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
            base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
            model = os.getenv("CHAT_MODEL", "").strip() or os.getenv(
                "OPENAI_MODEL", "gpt-4o-mini"
            )
        if not api_key:
            return None
        return build_chat_llm(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=0.0,
            max_tokens=900,
            session_id=None,
            callbacks=None,
        )

    def _generate_plan_by_llm(
        self, goal: str, tool_defs: list[dict[str, str]]
    ) -> dict[str, Any] | None:
        """调用 LLM 生成结构化计划（严格 JSON）。"""
        llm = self._build_planner_llm()
        if llm is None:
            return None

        tools_json = json.dumps(tool_defs, ensure_ascii=False)
        prompt = (
            "你是任务规划器。请把用户目标拆分为可执行步骤，并为每个步骤决定是否需要调用工具。\n"
            "返回严格 JSON，不要包含 markdown，不要包含解释。\n"
            "JSON 格式:\n"
            "{\n"
            '  "steps": [\n'
            "    {\n"
            '      "objective": "步骤目标",\n'
            '      "completion_criteria": "完成判据",\n'
            '      "tool": "llm或工具名",\n'
            '      "tool_args": {"参数名": "参数值"}\n'
            "    }\n"
            "  ]\n"
            "}\n"
            f"用户目标: {goal}\n"
            f"可用工具: {tools_json}\n"
            f"步骤数量控制在 1 到 {self._max_steps} 之间。"
        )
        try:
            response = llm.invoke(prompt)
        except Exception:
            # 规划失败不抛异常，交由 fallback 逻辑兜底。
            return None
        content = str(getattr(response, "content", "") or "")
        return self._extract_json(content)

    def _steps_from_payload(
        self, goal: str, payload: dict[str, Any], tool_defs: list[dict[str, str]]
    ) -> list[PlanStep]:
        """把模型 payload 转为 PlanStep 列表并做安全校验。"""
        tool_names = {item["name"] for item in tool_defs}
        raw_steps = payload.get("steps") if isinstance(payload, dict) else None
        if not isinstance(raw_steps, list):
            return self._fallback_steps(goal)

        steps: list[PlanStep] = []
        for idx, item in enumerate(raw_steps[: self._max_steps], start=1):
            if not isinstance(item, dict):
                continue
            objective = str(item.get("objective") or "").strip()
            if not objective:
                continue
            completion = str(item.get("completion_criteria") or "").strip() or f"完成：{objective}"
            tool_name = str(item.get("tool") or "llm").strip() or "llm"
            if tool_name != "llm" and tool_name not in tool_names:
                # 防止模型“幻想工具名”：不在白名单则回退 llm。
                tool_name = "llm"
            raw_args = item.get("tool_args")
            tool_args = raw_args if isinstance(raw_args, dict) else {}
            steps.append(
                PlanStep(
                    step_id=f"s{idx}",
                    objective=objective,
                    completion_criteria=completion,
                    tool_name=tool_name,
                    tool_args=tool_args,
                    status=StepStatus.PENDING,
                )
            )
        return steps or self._fallback_steps(goal)

    def _fallback_steps(self, goal: str) -> list[PlanStep]:
        """规则拆分兜底（无模型依赖）。"""
        normalized = (goal or "").strip() or "完成用户请求"
        parts = [x.strip(" ,，") for x in _SPLIT_PATTERN.split(normalized) if x.strip(" ,，")]
        if not parts:
            parts = [normalized]
        parts = parts[: self._max_steps]
        return [
            PlanStep(
                step_id=f"s{index + 1}",
                objective=part,
                completion_criteria=f"输出与“{part}”直接相关的有效结果",
                tool_name="llm",
                tool_args={},
                status=StepStatus.PENDING,
            )
            for index, part in enumerate(parts)
        ]

    def create_plan(self, goal: str, available_tools: Sequence[Any] | None = None) -> Plan:
        """创建计划主入口。

        流程：
        1) 标准化目标与工具定义
        2) 优先使用可注入 generator 或 LLM 生成 payload
        3) payload -> steps；失败则 fallback
        """
        normalized = (goal or "").strip() or "完成用户请求"
        tool_defs = self._normalize_tools(available_tools)

        payload: dict[str, Any] | None = None
        if self._plan_generator is not None:
            generated = self._plan_generator(normalized, tool_defs)
            if isinstance(generated, dict):
                payload = generated
            elif isinstance(generated, str):
                payload = self._extract_json(generated)
        else:
            payload = self._generate_plan_by_llm(normalized, tool_defs)

        if payload is not None:
            steps = self._steps_from_payload(normalized, payload, tool_defs)
        else:
            steps = self._fallback_steps(normalized)
        return Plan(goal=normalized, steps=steps)

    def replan(self, plan: Plan, failed_step_id: str, reason: str) -> Plan:
        """仅重写失败步骤及其后续步骤；已完成步骤保持不变。

        设计目标：
        - 最大化保留已完成工作，避免“全盘推倒重来”
        - 对失败链路进行最小化重置
        """
        seen_failed = False
        for step in plan.steps:
            if step.step_id == failed_step_id:
                seen_failed = True
                if step.status != StepStatus.DONE:
                    detail = reason.strip() or "上一步失败"
                    step.objective = f"{step.objective}（修正：{detail}）"
                    step.status = StepStatus.PENDING
                    step.last_error = detail
                    step.retry_count = 0
                    step.fallback_count = 0
                    if step.tool_name != "llm" and not step.tool_args:
                        step.tool_args = {}
                continue

            if seen_failed and step.status != StepStatus.DONE:
                # 失败步骤之后的未完成步骤全部回退等待重做。
                step.status = StepStatus.PENDING
                step.last_error = ""
                step.retry_count = 0
                step.fallback_count = 0
        return plan
