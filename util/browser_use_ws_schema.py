"""browser_use WebSocket 消息结构定义。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class StepEvent(BaseModel):
    """单步执行事件。"""

    type: Literal["step"] = "step"
    step: int = Field(description="当前步骤序号（从 1 开始）")
    url: str | None = Field(default=None, description="当前页面 URL")
    title: str | None = Field(default=None, description="当前页面标题")
    thinking: str | None = Field(default=None, description="模型思考（如果可用）")
    next_goal: str | None = Field(default=None, description="模型下一步目标")
    actions: list[dict[str, Any]] | None = Field(default=None, description="模型动作列表")


class FrameEvent(BaseModel):
    """画面帧事件（base64 图片）。"""

    type: Literal["frame"] = "frame"
    step: int = Field(description="对应步骤序号")
    image_base64: str = Field(description="base64 编码的图片数据")
    url: str | None = Field(default=None, description="当前页面 URL")


class StatusEvent(BaseModel):
    """状态事件。"""

    type: Literal["status"] = "status"
    status: Literal["ready", "running", "done", "error"] = "ready"
    message: str | None = Field(default=None, description="状态说明")


class DoneEvent(BaseModel):
    """任务完成事件。"""

    type: Literal["done"] = "done"
    result: dict | None = Field(default=None, description="结构化结果")
