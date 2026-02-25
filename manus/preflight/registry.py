"""Pre-flight node registry."""
from __future__ import annotations

from typing import Callable

from manus.preflight.config import PreflightConfig
from manus.preflight.node_base import PreflightNode


class NodeRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[PreflightConfig], PreflightNode]] = {}

    def register(self, name: str, factory: Callable[[PreflightConfig], PreflightNode]) -> None:
        node_name = (name or "").strip()
        if not node_name:
            raise ValueError("node name cannot be empty")
        self._factories[node_name] = factory

    def build(self, node_names: tuple[str, ...], config: PreflightConfig) -> list[PreflightNode]:
        nodes: list[PreflightNode] = []
        for node_name in node_names:
            factory = self._factories.get(node_name)
            if factory is None:
                continue
            nodes.append(factory(config))
        return nodes


def build_default_registry() -> NodeRegistry:
    from manus.preflight.nodes.date_arg_guard import DateArgGuardNode
    from manus.preflight.nodes.time_sync import TimeSyncNode

    registry = NodeRegistry()
    registry.register("time_sync", lambda cfg: TimeSyncNode(cfg))
    registry.register("date_arg_guard", lambda cfg: DateArgGuardNode(cfg))
    return registry
