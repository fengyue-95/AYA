from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.needs_user_input import normalize_needs_user_input_payload


def test_normalize_needs_user_input_payload_uses_backend_template_for_weather_city() -> None:
    payload = normalize_needs_user_input_payload(
        {
            "reason": "查询天气前缺少城市信息。",
            "missing_slots": ["city"],
            "questions": [
                {
                    "slot": "city",
                    "question": '需要补充的内容是 "city"。',
                    "required": True,
                }
            ],
            "user_message": '需要补充的内容是 "city"。',
        }
    )

    assert payload is not None
    assert payload["missing_slots"] == ["city"]
    assert payload["user_message"] == "请告诉我要查询哪个城市的天气。"
    assert payload["questions"] == [
        {
            "slot": "city",
            "question": "请告诉我要查询哪个城市的天气。",
            "required": True,
        }
    ]
    assert payload["raw_user_message"] == '需要补充的内容是 "city"。'


def test_normalize_needs_user_input_payload_infers_departure_city_display_name() -> None:
    payload = normalize_needs_user_input_payload(
        {
            "reason": "缺少出发城市信息。",
            "missing_slots": ["city"],
            "questions": [
                {
                    "slot": "city",
                    "question": '需要补充的内容是 "city"。',
                    "required": True,
                }
            ],
            "user_message": '需要补充的内容是 "city"。',
        }
    )

    assert payload is not None
    assert payload["user_message"] == "请告诉我出发城市。"
    assert payload["questions"][0]["question"] == "请告诉我出发城市。"
