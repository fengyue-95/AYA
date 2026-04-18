"""Runtime tool-args resolver.

设计目标：
1) Planner 仅给“参数意图/hint”，不在规划阶段固化最终参数值
2) Executor 在执行当前步骤前，结合已完成步骤结果动态生成 tool_args
3) 优先 LLM 结构化解析；失败时回退轻量规则
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from backend.core.contracts import CycleState, PlanStep, StepStatus
from backend.service.common.langchain_factory import build_default_chat_llm

_JSON_BLOCK_PATTERN = re.compile(r"\{[\s\S]*\}")
_PLACEHOLDER_HINTS = ("上一步", "前一步", "步骤", "结果", "待补充", "placeholder")


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`")
        lines = [line for line in text.splitlines() if line.strip().lower() != "json"]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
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


def _contains_placeholder(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    norm = value.strip().lower()
    if not norm:
        return False
    return any(token.lower() in norm for token in _PLACEHOLDER_HINTS)


def _collect_previous_results(
    state: CycleState,
    current_step_id: str,
    max_items: int = 8,
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for step in state.plan.steps:
        if step.step_id == current_step_id:
            continue
        if step.status != StepStatus.DONE:
            continue
        summary = (state.outputs.get(step.step_id) or step.result_summary or "").strip()
        artifact = state.step_artifacts.get(step.step_id)
        # artifact 是首选依赖面，因为里面是结构化字段；
        # outputs/result_summary 只保留为兼容旧步骤的文本兜底。
        artifact_view = _artifact_prompt_view(artifact)
        if not summary and not artifact_view:
            continue
        row: dict[str, str] = {
            "step_id": step.step_id,
            "objective": step.objective,
            "result_summary": summary[:2000],
        }
        if artifact_view:
            row["artifact"] = json.dumps(artifact_view, ensure_ascii=False)
        items.append(row)
    return items[-max_items:]


def _artifact_prompt_view(artifact: Any) -> dict[str, Any]:
    payload = artifact if isinstance(artifact, dict) else {}
    if not payload:
        return {}
    out: dict[str, Any] = {}
    for key in (
        "tool_name",
        "clean_text",
        "screenshot_url",
        "raw_ref",
        "browser_session_id",
        "browser_session_status",
        "assumptions",
        "generated_files",
        "url",
    ):
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            out[key] = value[:2000]
        elif isinstance(value, list):
            out[key] = value[:3]
        else:
            out[key] = value
    return out


def _build_llm() -> Any | None:
    """构建参数解析专用 LLM。"""
    return build_default_chat_llm()


@dataclass
class ToolArgResolveResult:
    tool_args: dict[str, Any]
    metadata: dict[str, Any]


class RuntimeToolArgResolver:
    """执行期参数解析器：用已完成步骤结果动态生成工具参数。"""

    def __init__(self, enabled: bool | None = None) -> None:
        self._enabled = _bool_env("MANUS_RUNTIME_ARG_RESOLVE_ENABLED", True) if enabled is None else bool(enabled)

    def _resolve_by_llm(
        self,
        *,
        step: PlanStep,
        previous_results: list[dict[str, str]],
        unresolved_keys: list[str],
    ) -> dict[str, Any] | None:
        llm = _build_llm()
        if llm is None:
            return None
        prompt = (
            "你是工具参数解析器。请根据当前步骤与已完成步骤结果，输出当前步骤工具调用的最终入参。\n"
            "要求：\n"
            "1) 只输出 JSON 对象；\n"
            "2) 必须给出可执行的具体值，不要出现“上一步结果/某字段待补充”等占位文本；\n"
            "3) 优先补全 unresolved_keys；不要覆盖已确定的参数；\n"
            "4) 仅输出当前工具需要的参数。\n"
            f"当前步骤: {json.dumps({'step_id': step.step_id, 'objective': step.objective, 'completion_criteria': step.completion_criteria, 'tool_name': step.tool_name}, ensure_ascii=False)}\n"
            f"规划阶段参数提示: {json.dumps(dict(step.tool_args or {}), ensure_ascii=False)}\n"
            f"待补参数键: {json.dumps(unresolved_keys, ensure_ascii=False)}\n"
            f"已完成步骤结果: {json.dumps(previous_results, ensure_ascii=False)}\n"
        )
        try:
            response = llm.invoke(prompt)
        except Exception:
            return None
        payload = _extract_json(str(getattr(response, "content", "") or ""))
        return payload if isinstance(payload, dict) and payload else None

    def resolve(self, step: PlanStep, state: CycleState) -> ToolArgResolveResult:
        planned_args = dict(step.tool_args or {})
        if step.tool_name == "llm":
            return ToolArgResolveResult(
                tool_args=planned_args,
                metadata={
                    "arg_resolution_source": "skip_llm_step",
                    "arg_resolution_used_history": False,
                },
            )
        if not self._enabled:
            return ToolArgResolveResult(
                tool_args=planned_args,
                metadata={
                    "arg_resolution_source": "disabled",
                    "arg_resolution_used_history": False,
                },
            )

        unresolved_keys = [
            key for key, value in planned_args.items()
            if value is None or _contains_placeholder(value)
        ]
        if not planned_args:
            unresolved_keys = ["*"]

        previous_results = _collect_previous_results(state, step.step_id)
        if previous_results and unresolved_keys:
            resolved_by_llm = self._resolve_by_llm(
                step=step,
                previous_results=previous_results,
                unresolved_keys=unresolved_keys,
            )
        else:
            resolved_by_llm = None

        merged = dict(planned_args)
        if isinstance(resolved_by_llm, dict):
            if not merged:
                merged = dict(resolved_by_llm)
            else:
                for key, value in resolved_by_llm.items():
                    if key not in merged:
                        merged[key] = value
                        continue
                    if key in unresolved_keys and value is not None and not _contains_placeholder(value):
                        merged[key] = value
        source = "llm" if isinstance(resolved_by_llm, dict) else "planned_hint"
        unresolved_count = sum(1 for value in merged.values() if _contains_placeholder(value))

        return ToolArgResolveResult(
            tool_args=merged,
            metadata={
                "arg_resolution_source": source,
                "arg_resolution_used_history": bool(previous_results),
                "arg_resolution_history_count": len(previous_results),
                "arg_unresolved_placeholders": unresolved_count,
                "planned_tool_args": planned_args,
                "arg_unresolved_keys": unresolved_keys,
            },
        )
