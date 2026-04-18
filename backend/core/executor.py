"""MVP executor.

职责：
- 将 PlanStep 转换为可执行 Action
- 调用外部 runner 执行动作
- 不管 runner 返回什么，都统一包装为 ExecutionResult
"""
from __future__ import annotations

import hashlib
import os
import time
from typing import Any, Callable

from backend.core.contracts import Action, CycleState, ExecutionResult, PlanStep
from backend.core.tool_arg_resolver import RuntimeToolArgResolver
from backend.service.common.tool_runtime_events import bind_tool_event_context

StepRunner = Callable[[Action, CycleState], ExecutionResult | str]
ExecutionEventSink = Callable[[str, dict[str, Any]], None]


def _default_step_runner(action: Action, _: CycleState) -> ExecutionResult:
    """默认执行器：未注入 runner 时返回失败。"""
    return ExecutionResult(
        success=False,
        error_type="RunnerNotConfigured",
        error_message=f"no runner configured for step={action.step_id}",
    )


def _build_action_fingerprint(action: Action) -> str:
    """构建动作指纹。

    指纹用于循环检测：
    - 相同 tool + instruction + tool_args 会得到相同指纹
    """
    payload = (
        f"{action.tool}:{action.instruction.strip().lower()}:{action.tool_args}:"
        f"{action.execution_mode}:{action.max_internal_rounds}"
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


class StepExecutor:
    """单步执行器（不负责调度与重试策略）。"""

    def __init__(
        self,
        step_runner: StepRunner | None = None,
        event_sink: ExecutionEventSink | None = None,
        tool_arg_resolver: RuntimeToolArgResolver | None = None,
    ) -> None:
        self._step_runner = step_runner or _default_step_runner
        self._event_sink = event_sink
        self._tool_arg_resolver = tool_arg_resolver or RuntimeToolArgResolver()

    def bind_event_sink(self, event_sink: ExecutionEventSink | None) -> None:
        """绑定/替换事件接收器。

        设计目的：
        - 允许上层编排器在构造后统一接管事件出口；
        - 避免工具事件绕过编排层，造成事件入口分散。
        """
        self._event_sink = event_sink

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        """向上层派发执行事件（异常吞掉，避免影响主流程）。"""
        if self._event_sink is None:
            return
        try:
            self._event_sink(event_type, payload)
        except Exception:
            return

    @staticmethod
    def _trim_text(value: str | None, max_len: int = 1200) -> str:
        """统一文本清理：仅去首尾空白，不做长度截断。"""
        _ = max_len
        return (value or "").strip()
    # def _trim_text(value: str | None, max_len: int = 2000) -> str:
    #     text = (value or "").strip()
    #     if len(text) <= max_len:
    #         return text
    #     return f"{text[:max_len]}..."

    @staticmethod
    def _append_generated_file(state: CycleState, file_info: dict[str, Any]) -> None:
        """Collect generated files and dedupe by session+relative_path/path."""
        if not isinstance(file_info, dict):
            return
        path = str(file_info.get("path") or "").strip()
        rel = str(file_info.get("relative_path") or "").strip()
        session_id = str(file_info.get("session_id") or state.session_id or "").strip()
        run_id = str(file_info.get("run_id") or state.run_id or "").strip()
        if not path and not rel:
            return
        enriched = dict(file_info)
        enriched["session_id"] = session_id
        enriched["run_id"] = run_id
        signature = f"{session_id}|{run_id}|{rel}|{path}"
        for index, item in enumerate(state.generated_files):
            old_session = str(item.get("session_id") or "").strip()
            old_run = str(item.get("run_id") or "").strip()
            old_rel = str(item.get("relative_path") or "").strip()
            old_path = str(item.get("path") or "").strip()
            if signature == f"{old_session}|{old_run}|{old_rel}|{old_path}":
                state.generated_files[index] = enriched
                return
        state.generated_files.append(enriched)

    def build_action(self, step: PlanStep, state: CycleState | None = None) -> Action:
        """从步骤构建原子 Action（执行期动态解析参数）。"""
        tool_args = dict(step.tool_args or {})
        metadata: dict[str, Any] = {}
        if state is not None:
            resolved = self._tool_arg_resolver.resolve(step, state)
            tool_args = dict(resolved.tool_args or tool_args)
            metadata = dict(resolved.metadata or {})
        return Action(
            step_id=step.step_id,
            instruction=step.objective,
            tool=step.tool_name or "llm",
            tool_args=tool_args,
            execution_mode=step.execution_mode,
            max_internal_rounds=step.max_internal_rounds,
            metadata=metadata,
        )

    def execute(self, action: Action, state: CycleState) -> ExecutionResult:
        """执行 action，并标准化输出结构。

        保证：
        - 即使 runner 抛异常，也不会中断主循环
        - metadata 一定带有耗时和动作上下文字段
        """
        # 1) 预计算执行上下文（耗时起点、调用 ID、动作指纹、缓存开关）。
        started = time.perf_counter()
        call_id = f"{action.step_id}-{time.time_ns()}"
        action_fingerprint = _build_action_fingerprint(action)
        cache_enabled = _bool_env("MANUS_ACTION_CACHE_ENABLED", True)
        cache_failures = _bool_env("MANUS_ACTION_CACHE_INCLUDE_FAILURES", True)

        # 2) 发送 tool.request 事件，供上层 UI/日志实时展示本次调用。
        self._emit(
            "tool.request",
            {
                "call_id": call_id,
                "step_id": action.step_id,
                "round_index": state.round_index,
                "tool_name": action.tool,
                "request": {
                    "instruction": action.instruction,
                    "tool_args": dict(action.tool_args or {}),
                },
            },
        )

        # 3) 命中缓存则直接返回缓存结果（并补齐本次请求的诊断字段）。
        cached = state.action_result_cache.get(action_fingerprint) if cache_enabled else None
        if cached is not None:
            duration_ms = int((time.perf_counter() - started) * 1000)
            result = ExecutionResult(
                success=bool(cached.success),
                output=str(cached.output or ""),
                error_type=cached.error_type,
                error_message=cached.error_message,
                metadata=dict(cached.metadata or {}),
            )
            result.metadata.setdefault("duration_ms", duration_ms)
            result.metadata["cache_hit"] = True
            result.metadata.setdefault("step_id", action.step_id)
            result.metadata.setdefault("action_instruction", action.instruction)
            result.metadata.setdefault("action_tool", action.tool)
            result.metadata.setdefault("action_tool_args", dict(action.tool_args))
            result.metadata.setdefault("action_fingerprint", action_fingerprint)
            for key, value in dict(action.metadata or {}).items():
                result.metadata.setdefault(key, value)
            self._emit(
                "tool.response",
                {
                    "call_id": call_id,
                    "step_id": action.step_id,
                    "round_index": state.round_index,
                    "tool_name": action.tool,
                    "success": bool(result.success),
                    "duration_ms": duration_ms,
                    "response": {
                        "output": self._trim_text(result.output),
                        "error_type": result.error_type,
                        "error_message": self._trim_text(result.error_message),
                        "metadata": dict(result.metadata or {}),
                    },
                },
            )
            return result

        # 4) 未命中缓存：调用注入的 _step_runner 执行动作。
        #    bind_tool_event_context 用于把工具内部事件与 generated_files 回流到当前 state。
        try:
            with bind_tool_event_context(
                emitter=self._emit,
                step_id=action.step_id,
                round_index=state.round_index,
                session_id=state.session_id,
                run_id=state.run_id,
                scope_run_id=(state.root_task_id or state.run_id),
                generated_file_sink=lambda row: self._append_generated_file(state, row),
            ):
                raw = self._step_runner(action, state)
            if isinstance(raw, ExecutionResult):
                result = raw
            else:
                # 兼容 runner 仅返回字符串的简化实现。
                text = str(raw or "")
                result = ExecutionResult(success=bool(text.strip()), output=text)
        except Exception as exc:
            # 5) runner 异常统一收敛为失败结果，避免异常打断编排主循环。
            result = ExecutionResult(
                success=False,
                error_type=exc.__class__.__name__,
                error_message=str(exc),
            )

        # 统一补齐诊断字段，供 cycle/trace/缓存层使用。
        duration_ms = int((time.perf_counter() - started) * 1000)
        result.metadata.setdefault("duration_ms", duration_ms)
        result.metadata.setdefault("step_id", action.step_id)
        result.metadata.setdefault("action_instruction", action.instruction)
        result.metadata.setdefault("action_tool", action.tool)
        result.metadata.setdefault("action_tool_args", dict(action.tool_args))
        result.metadata.setdefault("action_fingerprint", action_fingerprint)
        for key, value in dict(action.metadata or {}).items():
            result.metadata.setdefault(key, value)
        result.metadata["cache_hit"] = False

        # 7) 按配置回写缓存（默认成功/失败都可缓存，可通过环境变量关闭失败缓存）。
        should_cache = bool(result.success) or cache_failures
        if cache_enabled and should_cache:
            state.action_result_cache[action_fingerprint] = ExecutionResult(
                success=bool(result.success),
                output=str(result.output or ""),
                error_type=result.error_type,
                error_message=result.error_message,
                metadata=dict(result.metadata or {}),
            )

        # 8) 发送 tool.response 事件并返回标准化结果。
        self._emit(
            "tool.response",
            {
                "call_id": call_id,
                "step_id": action.step_id,
                "round_index": state.round_index,
                "tool_name": action.tool,
                "success": bool(result.success),
                "duration_ms": duration_ms,
                "response": {
                    "output": self._trim_text(result.output),
                    "error_type": result.error_type,
                    "error_message": self._trim_text(result.error_message),
                    "metadata": dict(result.metadata or {}),
                },
            },
        )
        return result
