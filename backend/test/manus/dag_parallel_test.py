from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.contracts import CycleStatus, ExecutionResult
from backend.core.cycle import ManusCycle
from backend.core.executor import StepExecutor
from backend.core.planner import Planner
from backend.core.plan_act_flow import run_manus_cycle
from backend.core.runtime import OrchestrationConfig


def test_planner_parses_depends_on_from_payload() -> None:
    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "step_id": "A",
                    "objective": "step A",
                    "completion_criteria": "done A",
                },
                {
                    "step_id": "B",
                    "objective": "step B",
                    "completion_criteria": "done B",
                    "depends_on": ["A"],
                },
                {
                    "step_id": "C",
                    "objective": "step C",
                    "completion_criteria": "done C",
                    "depends_on": "2,A,missing",
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("test")
    assert [step.step_id for step in plan.steps] == ["A", "B", "C"]
    assert plan.steps[0].depends_on == []
    assert plan.steps[1].depends_on == ["A"]
    assert plan.steps[2].depends_on == ["B", "A"]


def test_planner_cycle_deps_fallback_to_linear_chain() -> None:
    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "step_id": "s1",
                    "objective": "step 1",
                    "completion_criteria": "done 1",
                    "depends_on": ["s2"],
                },
                {
                    "step_id": "s2",
                    "objective": "step 2",
                    "completion_criteria": "done 2",
                    "depends_on": ["s1"],
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("cyclic")
    assert [step.step_id for step in plan.steps] == ["s1", "s2"]
    assert plan.steps[0].depends_on == []
    assert plan.steps[1].depends_on == ["s1"]


def test_planner_infers_document_workflow_dependencies_when_model_leaves_all_empty() -> None:
    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "step_id": "s1",
                    "objective": "收集和整理技术原理资料",
                    "completion_criteria": "形成技术综述章节初稿",
                },
                {
                    "step_id": "s2",
                    "objective": "调研研究案例和数据集",
                    "completion_criteria": "形成研究进展章节初稿",
                },
                {
                    "step_id": "s3",
                    "objective": "整合法规与市场章节，形成完整的白皮书初稿",
                    "completion_criteria": "输出完整白皮书初稿",
                },
                {
                    "step_id": "s4",
                    "objective": "对白皮书进行校对和优化",
                    "completion_criteria": "输出润色后的最终白皮书",
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    plan = planner.create_plan("生成白皮书")

    assert [step.step_id for step in plan.steps] == ["s1", "s2", "s3", "s4"]
    assert plan.steps[0].depends_on == []
    assert plan.steps[1].depends_on == []
    assert plan.steps[2].depends_on == ["s1", "s2"]
    assert plan.steps[3].depends_on == ["s3"]


def test_cycle_fails_fast_for_resume_snapshot_cycle() -> None:
    snapshot = {
        "steps": [
            {
                "step_id": "s1",
                "objective": "step 1",
                "completion_criteria": "done 1",
                "status": "pending",
                "depends_on": ["s2"],
            },
            {
                "step_id": "s2",
                "objective": "step 2",
                "completion_criteria": "done 2",
                "status": "pending",
                "depends_on": ["s1"],
            },
        ]
    }

    state = run_manus_cycle(
        goal="resume cyclic plan",
        step_runner=lambda _action, _state: ExecutionResult(success=True, output="ok"),
        config=OrchestrationConfig(max_rounds=3),
        resume_plan_snapshot=snapshot,
    )
    assert state.status == CycleStatus.FAILED
    assert "cycle" in state.failure_reason


def test_cycle_runs_parallelizable_steps_in_same_round() -> None:
    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "step_id": "s1",
                    "objective": "collect A",
                    "completion_criteria": "done A",
                },
                {
                    "step_id": "s2",
                    "objective": "collect B",
                    "completion_criteria": "done B",
                },
                {
                    "step_id": "s3",
                    "objective": "merge A+B",
                    "completion_criteria": "done C",
                    "depends_on": ["s1", "s2"],
                },
            ]
        }

    planner = Planner(plan_generator=fake_generator)
    cycle = ManusCycle(
        planner=planner,
        executor=StepExecutor(
            step_runner=lambda action, _state: ExecutionResult(success=True, output=f"ok:{action.step_id}")
        ),
        config=OrchestrationConfig(max_rounds=6),
    )

    state = cycle.run(goal="parallel dag")
    assert state.status == CycleStatus.COMPLETED
    # s1/s2 first wave, s3 second wave => 2 rounds
    assert state.round_index == 2
    assert all(step.status.value == "done" for step in state.plan.steps)


def test_cycle_uses_langgraph_branch_when_available(monkeypatch) -> None:
    invoke_capture: dict[str, int] = {"max_concurrency": 0, "node_count": 0}

    class _FakeApp:
        def __init__(self, nodes):
            self._nodes = dict(nodes)

        def invoke(self, state, config=None):
            invoke_capture["max_concurrency"] = int((config or {}).get("max_concurrency") or 0)
            invoke_capture["node_count"] = len(self._nodes)
            merged: dict[str, dict] = {}
            for fn in self._nodes.values():
                out = fn(state)
                merged.update(dict((out or {}).get("results") or {}))
            return {"results": merged}

    class _FakeStateGraph:
        def __init__(self, _schema):
            self._nodes: dict[str, object] = {}

        def add_node(self, name, fn):
            self._nodes[name] = fn

        def add_edge(self, _src, _dst):
            return None

        def compile(self):
            return _FakeApp(self._nodes)

    import core.cycle as cycle_module

    monkeypatch.setattr(cycle_module, "StateGraph", _FakeStateGraph)

    def fake_generator(_goal: str, _tools):
        return {
            "steps": [
                {
                    "step_id": "s1",
                    "objective": "step 1",
                    "completion_criteria": "done 1",
                },
                {
                    "step_id": "s2",
                    "objective": "step 2",
                    "completion_criteria": "done 2",
                },
            ]
        }

    cycle = ManusCycle(
        planner=Planner(plan_generator=fake_generator),
        executor=StepExecutor(
            step_runner=lambda action, _state: ExecutionResult(success=True, output=f"ok:{action.step_id}")
        ),
        config=OrchestrationConfig(
            max_rounds=3,
            parallel_execution_enabled=True,
            parallel_max_workers=7,
        ),
    )
    state = cycle.run(goal="langgraph path")
    assert state.status == CycleStatus.COMPLETED
    assert invoke_capture["node_count"] == 2
    assert invoke_capture["max_concurrency"] == 7
