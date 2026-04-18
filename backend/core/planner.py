"""MVP planner.

职责：
1. 把用户目标拆成可执行步骤（PlanStep）
2. 控制步骤数量与基础质量（objective/completion_criteria）
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Sequence

from backend.core.contracts import Plan, PlanStep, StepStatus
from backend.core.dag import build_linear_dependencies, dag_cycle_error, normalize_dependencies
from backend.service.common.langchain_tool_loader import summarize_langchain_tools

_SPLIT_PATTERN = re.compile(r"(?:\n+|[。；;]|然后|并且|接着|最后)")
_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")
_ALL_PREVIOUS_DEPENDENCY_HINTS = (
    "整合",
    "汇总",
    "汇编",
    "形成完整",
    "完整文档",
    "完整白皮书",
    "完整报告",
    "综合所有",
    "all sections",
    "integrate",
    "consolidate",
    "merge all",
    "final draft",
    "complete draft",
)
_REVIEW_DEPENDENCY_HINTS = (
    "校对",
    "润色",
    "优化",
    "审阅",
    "修订",
    "review",
    "proofread",
    "polish",
    "revise",
    "finalize",
)
_DELIVERABLE_SOURCE_HINTS = (
    "白皮书",
    "报告",
    "文档",
    "初稿",
    "草稿",
    "手册",
    "方案",
    "markdown",
    "ppt",
    "article",
    "document",
    "report",
    "draft",
    "outline",
)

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

    def _generate_plan_by_llm(
        self,
        goal: str,
        available_tools: Sequence[Any] | None,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        """通过 Agent 生成结构化计划（严格 JSON，不走 llm.invoke 兜底）。"""
        _ = available_tools
        prompt = (
            """You are now creating a plan based on the user's message:"""
            f"{goal}\n"
            f"步骤数量尽量少一点，不要超过 {self._max_steps} 步。"
            """
            Note:
            - **You must use the language provided by user's message to execute the task**
            - Keep the plan concise and outcome-oriented. Prefer the fewest meaningful steps needed to complete the task.
            - Plan at the level of user-visible deliverables, not low-level UI or tool operations.
            - Only split into multiple steps when there is a real dependency boundary, a distinct intermediate deliverable, or a necessary context switch.
            - If one coherent executor run can reasonably complete the task end-to-end, return a single step.
            - Do not decompose tasks into micro-steps such as opening a browser, typing a URL, clicking buttons, searching, scrolling, or reading obvious intermediate states.
            - If a later step depends on outputs from earlier steps, you must fill depends_on explicitly.
            - Research/collection steps can run in parallel when independent.
            - Integration/merge/final-draft steps should usually depend on all prerequisite content steps.
            - Review/proofread/polish/finalize steps should usually depend on the draft-generation step they are refining.
            """
            "Return strict JSON, don't include markdown, don't include explanations.\n"
            "rule：\n"
            "- It is forbidden to use \"asking the user to wait for the user's confirmation to let the user add information\" as a step goal.\n"
            "- If the input parameters are missing, the step must be executed with minimal conservative assumptions based on the context.\n"
            "- The completion criterion should require verifiable outcomes, not execution mechanics.\n"
            "- Do not write code. You are a planning agent.\n"
            "- If you don't know of a concept, use a web agent.\n"
            "JSON 格式:\n"
            "{\n"
            '  "steps": [\n'
            "    {\n"
            '      "step_id": "s1",\n'
            '      "objective": "步骤目标",\n'
            '      "completion_criteria": "完成判据基本合理即可",\n'
            '      "depends_on": []\n'
            "    }\n"
            "  ]\n"
            "}\n"

        )
        try:
            from backend.service.chat.llm_generation import generate_answer_with_tools

            content = generate_answer_with_tools(
                system_prompt="You are the task planner. Don't actually call the tool, just output strict JSON。",
                user_prompt=prompt,
                tool_specs=[],
                session_id=session_id,
                max_rounds=1,
            )
        except Exception:
            return None
        return self._extract_json(str(content or ""))

    @staticmethod
    def _build_available_tools_prompt(available_tools: Sequence[Any] | None) -> str:
        """构造供 planner 使用的工具能力摘要。

        目标：
        - 让规划模型看到“有哪些工具可用”；
        - 明确哪些工具是高层宏工具，优先单步绑定；
        - 只提供短摘要，避免把完整 schema 塞进 prompt 导致噪声过大。
        """
        summaries = summarize_langchain_tools(list(available_tools or []))
        if not summaries:
            return "可用工具摘要：无。若任务需要外部能力，请谨慎规划为最少步骤。\n"

        rows: list[str] = ["可用工具摘要："]
        for summary in summaries[:20]:
            name = str(summary.get("name") or "").strip()
            if not name:
                continue
            description = str(summary.get("description") or "").strip()
            required_params = [
                str(item).strip() for item in list(summary.get("required_params") or []) if str(item).strip()
            ]
            optional_params = [
                str(item).strip() for item in list(summary.get("optional_params") or []) if str(item).strip()
            ]
            parameter_hint = ""
            if required_params:
                parameter_hint += f" 必填参数: {', '.join(required_params)}。"
            if optional_params:
                parameter_hint += f" 可选参数: {', '.join(optional_params[:4])}。"

            macro_hint = ""
            normalized_name = name.lower().replace("-", "_")
            if normalized_name == "browser_session_start":
                macro_hint = (
                    " 这是高层浏览器宏工具，适合把完整网页任务作为单一步骤执行，"
                    "不要拆成打开浏览器、输入网址、点击搜索等微步骤。"
                )
            elif normalized_name == "ask_user":
                macro_hint = " 当关键信息缺失且无法合理推断时，使用它请求用户补充，而不是把追问写进步骤目标。"

        rows.append(f"- {name}: {description}{parameter_hint}{macro_hint}")
        return "\n".join(rows) + "\n"

    @staticmethod
    def _step_text(step: PlanStep) -> str:
        return "\n".join(
            part.strip().lower()
            for part in (step.objective, step.completion_criteria)
            if str(part or "").strip()
        )

    @classmethod
    def _looks_like_aggregate_step(cls, step: PlanStep) -> bool:
        text = cls._step_text(step)
        return any(keyword in text for keyword in _ALL_PREVIOUS_DEPENDENCY_HINTS)

    @classmethod
    def _looks_like_review_step(cls, step: PlanStep) -> bool:
        text = cls._step_text(step)
        return any(keyword in text for keyword in _REVIEW_DEPENDENCY_HINTS)

    @classmethod
    def _looks_like_deliverable_source_step(cls, step: PlanStep) -> bool:
        text = cls._step_text(step)
        return any(keyword in text for keyword in _DELIVERABLE_SOURCE_HINTS)

    @classmethod
    def _infer_missing_dependencies(cls, steps: list[PlanStep]) -> None:
        """在模型未给出依赖时，用轻量规则补齐明显的前后关系。

        目标：
        - 保留独立资料收集步骤的并行能力；
        - 至少把“整合/成稿/校对”这类天然后置步骤串起来；
        - 不在 planner 阶段绑定具体工具。
        """
        if len(steps) <= 1:
            return

        for index, step in enumerate(steps):
            if index == 0 or step.depends_on:
                continue
            previous = steps[:index]
            previous_ids = [item.step_id for item in previous]
            if not previous_ids:
                continue

            if cls._looks_like_aggregate_step(step):
                step.depends_on = previous_ids
                continue

            if cls._looks_like_review_step(step):
                review_target = next(
                    (
                        item.step_id
                        for item in reversed(previous)
                        if cls._looks_like_aggregate_step(item) or cls._looks_like_deliverable_source_step(item)
                    ),
                    previous[-1].step_id,
                )
                step.depends_on = [review_target]

        normalize_dependencies(steps)

    def _steps_from_payload(
        self, goal: str, payload: dict[str, Any]
    ) -> list[PlanStep]:
        """把模型 payload 转为 PlanStep 列表并做安全校验。"""
        raw_steps = payload.get("steps") if isinstance(payload, dict) else None
        if not isinstance(raw_steps, list):
            return self._fallback_steps(goal)

        steps: list[PlanStep] = []
        seen_ids: set[str] = set()
        original_to_final_id: dict[str, str] = {}
        step_rows: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_steps[: self._max_steps], start=1):
            if not isinstance(item, dict):
                continue
            objective = str(item.get("objective") or "").strip()
            if not objective:
                continue
            completion = str(item.get("completion_criteria") or "").strip() or f"完成：{objective}"
            raw_step_id = str(item.get("step_id") or item.get("id") or f"s{idx}").strip() or f"s{idx}"
            tool_name = str(item.get("tool_name") or item.get("tool") or "llm").strip() or "llm"
            raw_tool_args = item.get("tool_args")
            tool_args = dict(raw_tool_args) if isinstance(raw_tool_args, dict) else {}
            execution_mode = str(item.get("execution_mode") or "").strip()
            candidate_step_id = raw_step_id
            if candidate_step_id in seen_ids:
                suffix = 2
                while f"{candidate_step_id}_{suffix}" in seen_ids:
                    suffix += 1
                candidate_step_id = f"{candidate_step_id}_{suffix}"
            seen_ids.add(candidate_step_id)
            original_to_final_id[raw_step_id] = candidate_step_id
            step_rows.append(item)
            steps.append(
                PlanStep(
                    step_id=candidate_step_id,
                    objective=objective,
                    completion_criteria=completion,
                    tool_name=tool_name,
                    tool_args=tool_args,
                    execution_mode=execution_mode or "decide_once",
                    status=StepStatus.PENDING,
                )
            )
        if not steps:
            return self._fallback_steps(goal)

        # 第二遍绑定依赖关系，兼容依赖写法：step_id / 序号 / 逗号分隔字符串。
        step_id_order = [step.step_id for step in steps]
        for step, row in zip(steps, step_rows):
            raw_deps = row.get("depends_on")
            deps: list[str] = []
            if isinstance(raw_deps, list):
                candidates = raw_deps
            elif isinstance(raw_deps, str):
                candidates = [part.strip() for part in raw_deps.split(",")]
            elif raw_deps is None:
                candidates = []
            else:
                candidates = [raw_deps]

            for dep in candidates:
                dep_id = str(dep or "").strip()
                if not dep_id:
                    continue
                normalized_dep = original_to_final_id.get(dep_id, dep_id)
                if dep_id.isdigit():
                    dep_index = int(dep_id) - 1
                    if 0 <= dep_index < len(step_id_order):
                        normalized_dep = step_id_order[dep_index]
                if normalized_dep and normalized_dep not in deps:
                    deps.append(normalized_dep)
            step.depends_on = deps

        normalize_dependencies(steps)
        self._infer_missing_dependencies(steps)
        if dag_cycle_error(steps):
            # 模型产出非法 DAG 时兜底为线性链，保证稳定可执行。
            build_linear_dependencies(steps)
        return steps

    def _fallback_steps(self, goal: str) -> list[PlanStep]:
        """规则拆分兜底（无模型依赖）。"""
        normalized = (goal or "").strip() or "完成用户请求"
        parts = [x.strip(" ,，") for x in _SPLIT_PATTERN.split(normalized) if x.strip(" ,，")]
        if not parts:
            parts = [normalized]
        parts = parts[: self._max_steps]
        steps = [
            PlanStep(
                step_id=f"s{index + 1}",
                objective=part,
                completion_criteria=f"输出与“{part}”直接相关的有效结果",
                status=StepStatus.PENDING,
            )
            for index, part in enumerate(parts)
        ]
        build_linear_dependencies(steps)
        return steps


    def create_plan(
        self,
        goal: str,
        available_tools: Sequence[Any] | None = None,
        session_id: str | None = None,
    ) -> Plan:
        """创建计划主入口。

        流程：
        1) 标准化目标
        2) 优先使用可注入 generator 或 LLM 生成 payload
        3) payload -> steps；失败则 fallback
        """
        normalized = (goal or "").strip() or "完成用户请求"

        payload: dict[str, Any] | None = None
        if self._plan_generator is not None:
            generated = self._plan_generator(normalized, available_tools)
            if isinstance(generated, dict):
                payload = generated
            elif isinstance(generated, str):
                payload = self._extract_json(generated)
        else:
            payload = self._generate_plan_by_llm(
                normalized,
                available_tools,
                session_id=session_id,
            )

        if payload is not None:
            steps = self._steps_from_payload(normalized, payload)
        else:
            steps = self._fallback_steps(normalized)
        return Plan(goal=normalized, steps=steps)
