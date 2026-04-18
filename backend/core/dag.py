"""DAG utilities for core planning/execution."""
from __future__ import annotations

from collections import deque

from backend.core.contracts import PlanStep, StepStatus


def normalize_dependencies(steps: list[PlanStep]) -> None:
    """Normalize step dependency ids in-place."""
    step_ids = {step.step_id for step in steps}
    for step in steps:
        sanitized: list[str] = []
        seen: set[str] = set()
        for dep in list(step.depends_on or []):
            dep_id = str(dep or "").strip()
            if not dep_id or dep_id == step.step_id:
                continue
            if dep_id not in step_ids:
                continue
            if dep_id in seen:
                continue
            seen.add(dep_id)
            sanitized.append(dep_id)
        step.depends_on = sanitized


def dag_cycle_error(steps: list[PlanStep]) -> str | None:
    """Return cycle error if DAG is invalid, otherwise None."""
    if not steps:
        return None
    step_map = {step.step_id: step for step in steps}
    indegree: dict[str, int] = {step_id: 0 for step_id in step_map}
    graph: dict[str, set[str]] = {step_id: set() for step_id in step_map}
    for step in steps:
        for dep in step.depends_on:
            if dep not in step_map:
                continue
            if step.step_id in graph[dep]:
                continue
            graph[dep].add(step.step_id)
            indegree[step.step_id] += 1

    queue = deque([step_id for step_id, degree in indegree.items() if degree == 0])
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for nxt in graph[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if visited == len(step_map):
        return None

    cyclic_nodes = sorted([step_id for step_id, degree in indegree.items() if degree > 0])
    return f"plan has dependency cycle: {', '.join(cyclic_nodes)}"


def build_linear_dependencies(steps: list[PlanStep]) -> None:
    """Force linear dependency chain in-place."""
    previous: str | None = None
    for step in steps:
        step.depends_on = [previous] if previous else []
        previous = step.step_id


def ready_steps(steps: list[PlanStep]) -> list[PlanStep]:
    """Return executable steps whose dependencies are satisfied."""
    status_map = {step.step_id: step.status for step in steps}
    result: list[PlanStep] = []
    for step in steps:
        if step.status not in {StepStatus.PENDING, StepStatus.ACTIVE}:
            continue
        if all(status_map.get(dep) == StepStatus.DONE for dep in step.depends_on):
            result.append(step)
    return result
