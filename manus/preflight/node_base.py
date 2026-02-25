"""Pre-flight node protocol."""
from __future__ import annotations

from typing import Protocol

from manus.preflight.contracts import NodeMode, NodeRunResult, PreflightContext, PreflightInput


class PreflightNode(Protocol):
    @property
    def name(self) -> str: ...

    def applies(self, data: PreflightInput) -> bool: ...

    def run(
        self,
        data: PreflightInput,
        context: PreflightContext,
        mode: NodeMode,
    ) -> NodeRunResult: ...
