"""MVP planner.

职责：
1. 把用户目标拆成可执行步骤（PlanStep）
2. 控制步骤数量与基础质量（objective/completion_criteria）
3. 在失败后按最小影响原则做 replan
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Sequence

from manus.contracts import Plan, PlanStep, StepStatus
from manus.dag import build_linear_dependencies, dag_cycle_error, normalize_dependencies
_SPLIT_PATTERN = re.compile(r"(?:\n+|[。；;]|然后|并且|接着|最后)")
_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")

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
            - Your plan must be simple and concise, don't add any unnecessary details.
            - Your steps must be atomic and independent, and the next executor can execute them one by one use the tools.
            - You need to determine whether a task can be broken down into multiple steps. If it can, return multiple steps; otherwise, return a single step.
            """
            "Greetings are simple to reply to greetings"
            "Return strict JSON, don't include markdown, don't include explanations.\n"
            "rule：\n"
            "- It is forbidden to use \"asking the user to wait for the user's confirmation to let the user add information\" as a step goal.\n"
            "- If the input parameters are missing, the step must be executed with minimal conservative assumptions based on the context.\n"
            "- The completion criterion should require the output of verifiable results and clearly list the hypothetical conditions.\n"
            "- Do not write code. You are a planning agent."
            "- If you don't know of a concept, use a web agent."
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
            from service.chat.llm_generation import generate_answer_with_tools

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

    @staticmethod
    def _is_web_build_and_run_goal(goal: str) -> bool:
        text = str(goal or "").strip()
        if not text:
            return False
        lower = text.lower()
        has_web = any(token in lower for token in ("html", "web", "网页", ".html"))
        has_run = any(token in lower for token in ("运行", "run", "打开", "open", "浏览器", "browser", "本地", "localhost"))
        has_build = any(token in lower for token in ("写", "实现", "开发", "制作", "build", "create", "code", "游戏", "game"))
        return has_web and has_run and has_build

    # def _enforce_web_build_run_multistep(
    #     self,
    #     goal: str,
    #     steps: list[PlanStep],
    # ) -> list[PlanStep]:
    #     """强制“网页开发并本地运行”任务至少拆为多步，避免一步写文件即结束。"""
    #     if not _bool_env("MANUS_ENFORCE_WEB_BUILD_RUN_MULTISTEP", True):
    #         return steps
    #     if not self._is_web_build_and_run_goal(goal):
    #         return steps
    #     if len(steps) >= 3:
    #         return steps
    #
    #     template: list[PlanStep] = [
    #         PlanStep(
    #             step_id="s1",
    #             objective="生成可直接运行的单文件 HTML 游戏代码（含 CSS/JS）",
    #             completion_criteria="输出完整 HTML 源码，包含核心交互逻辑",
    #             status=StepStatus.PENDING,
    #         ),
    #         PlanStep(
    #             step_id="s2",
    #             objective="将生成的 HTML 代码写入 index.html",
    #             completion_criteria="index.html 文件创建成功且内容非空",
    #             status=StepStatus.PENDING,
    #         ),
    #         PlanStep(
    #             step_id="s3",
    #             objective="启动本地静态服务以提供 index.html",
    #             completion_criteria="本地服务启动成功并可访问",
    #             status=StepStatus.PENDING,
    #         ),
    #         PlanStep(
    #             step_id="s4",
    #             objective="在本地浏览器打开并验证游戏可运行",
    #             completion_criteria="页面可打开且至少完成一次关键交互验证",
    #             status=StepStatus.PENDING,
    #         ),
    #     ]
    #     # 尊重 max_steps 上限。
    #     return template[: self._max_steps]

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
        # steps = self._enforce_web_build_run_multistep(
        #     goal=normalized,
        #     steps=steps,
        # )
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
                continue

            if seen_failed and step.status != StepStatus.DONE:
                # 失败步骤之后的未完成步骤全部回退等待重做。
                step.status = StepStatus.PENDING
                step.last_error = ""
                step.retry_count = 0
                step.fallback_count = 0
        return plan
