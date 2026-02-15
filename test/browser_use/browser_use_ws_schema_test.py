from __future__ import annotations

# 简单测试：构造 WebSocket 事件结构并序列化
import json

from util.browser_use_ws_schema import FrameEvent, StatusEvent, StepEvent


def main() -> None:
    step = StepEvent(step=1, url="https://example.com", title="Example")
    frame = FrameEvent(step=1, image_base64="base64data")
    status = StatusEvent(status="running", message="task started")

    payloads = [step.model_dump(), frame.model_dump(), status.model_dump()]
    print(json.dumps(payloads, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
