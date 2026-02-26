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
from service.common.langchain_factory import build_default_chat_llm


_SPLIT_PATTERN = re.compile(r"(?:\n+|[。；;]|然后|并且|接着|最后)")
_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")
_ARG_PLACEHOLDER_HINTS = ("上一步", "前一步", "步骤", "结果", "待补充", "placeholder")

# 可注入自定义计划生成器，便于测试或替换实现。
PlanGenerator = Callable[[str, Sequence[Any] | None], dict[str, Any] | str | None]


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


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


def _arg_is_placeholder(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    norm = value.strip().lower()
    if not norm:
        return True
    return any(token.lower() in norm for token in _ARG_PLACEHOLDER_HINTS)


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
    def _normalize_tools(tools: Sequence[Any] | None) -> list[dict[str, Any]]:
        """提取可供 planner prompt 使用的可序列化工具描述。"""
        out: list[dict[str, Any]] = []
        if not tools:
            return out
        for item in tools:
            if isinstance(item, dict):
                name = str(item.get("name", "") or "").strip()
                if not name:
                    continue
                row: dict[str, Any] = {
                    "name": name,
                    "description": str(item.get("description", "") or "").strip()[:300],
                }
                if "input_schema" in item:
                    row["input_schema"] = item.get("input_schema")
                if "args_schema" in item:
                    row["args_schema"] = item.get("args_schema")
                if "metadata" in item:
                    row["metadata"] = item.get("metadata")
                out.append(row)
                continue

            name = str(getattr(item, "name", "") or "").strip()
            if not name:
                continue
            row: dict[str, Any] = {
                "name": name,
                "description": str(getattr(item, "description", "") or "").strip()[:300],
            }
            input_schema = getattr(item, "input_schema", None)
            if input_schema is not None:
                row["input_schema"] = input_schema
            args_schema = getattr(item, "args_schema", None)
            if args_schema is not None and hasattr(args_schema, "model_json_schema"):
                try:
                    row["args_schema"] = args_schema.model_json_schema()
                except Exception:
                    row["args_schema"] = str(args_schema)
            metadata = getattr(item, "metadata", None)
            if isinstance(metadata, dict) and metadata:
                row["metadata"] = dict(metadata)
            out.append(row)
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
        return build_default_chat_llm()

    def _generate_plan_by_llm(
        self, goal: str, available_tools: Sequence[Any] | None
    ) -> dict[str, Any] | None:
        """通过 Agent 生成结构化计划（严格 JSON，不走 llm.invoke 兜底）。"""
        # tool_defs = self._normalize_tools(available_tools)
        # strict_tool_rule = (
        #     "存在可用工具时，必须为每个步骤输出非 llm 的 tool，且 tool_args 不能为空对象。\n"
        #     if tool_defs and _bool_env("MANUS_FORCE_PLANNER_TOOL_ARGS", True)
        #     else ""
        # )
        prompt = (
            "你是任务规划器。请把用户目标拆分为可执行步骤，并为每个步骤决定是否需要调用工具。\n"
            "注意：若参数能从当前用户目标直接确定，请在 tool_args 回填具体值；"
            "若参数依赖前序步骤结果，仅填写来源提示，具体值在执行阶段动态解析。\n"
            "如果需要涉及自驾/驾车规划，先获取出发城市/到达城市的坐标信息"
            "返回严格 JSON，不要包含 markdown，不要包含解释。\n"
            # f"{strict_tool_rule}"
            "JSON 格式:\n"
            "{\n"
            '  "steps": [\n'
            "    {\n"
            '      "objective": "步骤目标",\n'
            '      "completion_criteria": "完成判据基本合理即可",\n'
            '      "tool": "llm或工具名",\n'
            '      "tool_args": {"参数名": "参数值"}\n'
            "    }\n"
            "  ]\n"
            "}\n"
            f"用户目标: {goal}\n"
            f"步骤数量控制在 1 到 {self._max_steps} 之间。"
        )
        try:
            from service.chat.llm_generation import generate_answer_with_tools

            content = generate_answer_with_tools(
                system_prompt="你是任务规划器。你可以调用可用工具了解参数形态，但最终只输出严格 JSON。",
                user_prompt=prompt,
                tool_specs=list(available_tools or []),
                session_id=None,
                max_rounds=max(1, int(os.getenv("MANUS_PLANNER_TOOL_MAX_ROUNDS", "2"))),
            )
        except Exception:
            return None
        return self._extract_json(str(content or ""))

    def _assign_step_tools_by_llm(
        self,
        goal: str,
        steps: list[PlanStep],
        available_tools: Sequence[Any] | None,
    ) -> dict[str, dict[str, Any]]:
        """对缺失工具信息的步骤进行二次工具分配。"""
        if not available_tools:
            return {}
        tools_json = json.dumps(self._normalize_tools(available_tools), ensure_ascii=False, default=str)
        steps_json = json.dumps(
            [
                {
                    "step_id": step.step_id,
                    "objective": step.objective,
                    "completion_criteria": step.completion_criteria,
                }
                for step in steps
            ],
            ensure_ascii=False,
        )
        prompt = (
            "你是步骤工具分配器。请为每个步骤选择一个最合适的工具并生成 tool_args。\n"
            "要求：\n"
            "1) 每个步骤必须选择可用工具列表中的工具名；\n"
            "2) tool_args 必须是非空 JSON 对象；\n"
            "3) 若参数可由当前用户目标直接确定，请填写具体值；"
            "若依赖前序步骤结果，请写参数来源提示；\n"
            "4) 输出严格 JSON，不要 markdown，不要解释。\n"
            "JSON 格式:\n"
            "{\n"
            '  "assignments": [\n'
            '    {"step_id":"s1","tool":"tool_name","tool_args":{"k":"v"}}\n'
            "  ]\n"
            "}\n"
            f"用户目标: {goal}\n"
            f"可用工具: {tools_json}\n"
            f"步骤列表: {steps_json}"
        )
        try:
            from service.chat.llm_generation import generate_answer_with_tools

            content = generate_answer_with_tools(
                system_prompt="你是步骤工具分配器。你可以调用工具了解参数格式，但最终只输出严格 JSON。",
                user_prompt=prompt,
                tool_specs=list(available_tools or []),
                session_id=None,
                max_rounds=max(1, int(os.getenv("MANUS_PLANNER_TOOL_MAX_ROUNDS", "2"))),
            )
        except Exception:
            return {}
        payload = self._extract_json(str(content or ""))
        if not payload:
            return {}
        raw = payload.get("assignments")
        if not isinstance(raw, list):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for row in raw:
            if not isinstance(row, dict):
                continue
            step_id = str(row.get("step_id") or "").strip()
            tool = str(row.get("tool") or "").strip()
            tool_args = row.get("tool_args")
            if not step_id or not tool or not isinstance(tool_args, dict) or not tool_args:
                continue
            out[step_id] = {"tool": tool, "tool_args": tool_args}
        return out

    @staticmethod
    def _heuristic_tool_args(step: PlanStep) -> dict[str, Any]:
        """LLM 分配失败时的参数兜底。"""
        return {
            "instruction": step.objective,
            "goal": step.completion_criteria or step.objective,
        }

    def _force_steps_tool_args(
        self,
        goal: str,
        steps: list[PlanStep],
        tool_defs: Sequence[Any] | None,
    ) -> list[PlanStep]:
        """强制为步骤补齐 tool + tool_args（当存在可用工具时）。"""
        normalized_tools = self._normalize_tools(tool_defs)
        if not steps or not normalized_tools or not _bool_env("MANUS_FORCE_PLANNER_TOOL_ARGS", True):
            return steps
        tool_names = {str(item.get("name") or "") for item in normalized_tools if item.get("name")}
        default_tool = str(normalized_tools[0].get("name") or "llm")
        missing_steps = [
            step
            for step in steps
            if step.tool_name == "llm" or step.tool_name not in tool_names or not isinstance(step.tool_args, dict) or not step.tool_args
        ]
        if not missing_steps:
            return steps

        llm_assignments = self._assign_step_tools_by_llm(
            goal=goal,
            steps=missing_steps,
            available_tools=tool_defs,
        )
        for step in steps:
            assign = llm_assignments.get(step.step_id, {})
            tool = str(assign.get("tool") or "").strip()
            tool_args = assign.get("tool_args")
            if tool in tool_names and isinstance(tool_args, dict) and tool_args:
                step.tool_name = tool
                step.tool_args = dict(tool_args)
                continue
            if step.tool_name not in tool_names or step.tool_name == "llm":
                step.tool_name = default_tool
            if not isinstance(step.tool_args, dict) or not step.tool_args:
                step.tool_args = self._heuristic_tool_args(step)
        return steps

    def _backfill_known_args_by_llm(
        self,
        goal: str,
        steps: list[PlanStep],
        tool_defs: Sequence[Any] | None,
    ) -> dict[str, dict[str, Any]]:
        """在计划阶段回填“可由当前目标直接确定”的参数值。"""
        if not steps or not tool_defs:
            return {}

        candidates = [
            step
            for step in steps
            if step.tool_name != "llm" and isinstance(step.tool_args, dict)
        ]
        if not candidates:
            return {}

        payload = {
            "goal": goal,
            "tools": self._normalize_tools(tool_defs),
            "steps": [
                {
                    "step_id": step.step_id,
                    "objective": step.objective,
                    "completion_criteria": step.completion_criteria,
                    "tool_name": step.tool_name,
                    "tool_args": dict(step.tool_args or {}),
                }
                for step in candidates
            ],
        }
        prompt = (
            "你是计划参数回填器。请基于用户目标判断每一步 tool_args 中哪些参数可以直接确定具体值。\n"
            "规则：\n"
            "1) 仅回填当前目标中已经明确给出的值；\n"
            "2) 依赖前序步骤结果的参数不要臆造，保留原提示值；\n"
            "3) 输出严格 JSON，不要 markdown。\n"
            "JSON 格式:\n"
            "{\n"
            '  "assignments": [\n'
            '    {"step_id":"s1","tool_args":{"k":"v"}}\n'
            "  ]\n"
            "}\n"
            f"输入: {json.dumps(payload, ensure_ascii=False, default=str)}"
        )
        try:
            from service.chat.llm_generation import generate_answer_with_tools

            content = generate_answer_with_tools(
                system_prompt="你是计划参数回填器。你可以调用工具理解参数定义，但最终只输出严格 JSON。",
                user_prompt=prompt,
                tool_specs=list(tool_defs or []),
                session_id=None,
                max_rounds=max(1, int(os.getenv("MANUS_PLANNER_TOOL_MAX_ROUNDS", "2"))),
            )
        except Exception:
            return {}
        parsed = self._extract_json(str(content or ""))
        if not isinstance(parsed, dict):
            return {}
        rows = parsed.get("assignments")
        if not isinstance(rows, list):
            return {}

        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            step_id = str(row.get("step_id") or "").strip()
            tool_args = row.get("tool_args")
            if not step_id or not isinstance(tool_args, dict):
                continue
            out[step_id] = dict(tool_args)
        return out

    def _plan_phase_backfill_tool_args(
        self,
        goal: str,
        steps: list[PlanStep],
        tool_defs: Sequence[Any] | None,
    ) -> list[PlanStep]:
        """计划阶段参数回填：只补可确定参数，不覆盖已确定值。"""
        if not steps or not tool_defs:
            return steps
        if not _bool_env("MANUS_PLAN_ARG_BACKFILL_ENABLED", True):
            return steps

        backfills = self._backfill_known_args_by_llm(goal, steps, tool_defs)
        if not backfills:
            return steps

        for step in steps:
            patch = backfills.get(step.step_id)
            if not isinstance(patch, dict):
                continue
            current = dict(step.tool_args or {})
            merged = dict(current)
            for key, value in patch.items():
                if key not in merged:
                    merged[key] = value
                    continue
                if _arg_is_placeholder(merged.get(key)) and not _arg_is_placeholder(value):
                    merged[key] = value
            step.tool_args = merged
        return steps

    def _steps_from_payload(
        self, goal: str, payload: dict[str, Any], tool_defs: Sequence[Any] | None
    ) -> list[PlanStep]:
        """把模型 payload 转为 PlanStep 列表并做安全校验。"""
        normalized_tools = self._normalize_tools(tool_defs)
        tool_names = {str(item.get("name") or "") for item in normalized_tools if item.get("name")}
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
        # tool_defs = self._normalize_tools(available_tools)

        payload: dict[str, Any] | None = None
        if self._plan_generator is not None:
            generated = self._plan_generator(normalized, available_tools)
            if isinstance(generated, dict):
                payload = generated
            elif isinstance(generated, str):
                payload = self._extract_json(generated)
        else:
            payload = self._generate_plan_by_llm(normalized, available_tools)

        if payload is not None:
            steps = self._steps_from_payload(normalized, payload, available_tools)
        else:
            steps = self._fallback_steps(normalized)
        steps = self._plan_phase_backfill_tool_args(
            goal=normalized,
            steps=steps,
            tool_defs=available_tools,
        )
        steps = self._force_steps_tool_args(
            goal=normalized,
            steps=steps,
            tool_defs=available_tools,
        )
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
