"""Local tool for getting today's date."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from backend.service.common.tool_loader import ToolSpec


def get_today_date(timezone: str = "Asia/Shanghai", date_format: str = "%Y-%m-%d") -> dict:
    """Return today's date in the specified timezone."""
    tz_name = str(timezone or "").strip() or "Asia/Shanghai"
    fmt = str(date_format or "").strip() or "%Y-%m-%d"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        return {"error": f"invalid timezone: {tz_name}"}

    now = datetime.now(tz)
    try:
        today = now.strftime(fmt)
    except Exception as exc:
        return {"error": f"invalid date_format: {fmt}", "detail": str(exc)}

    return {
        "date": today,
        "timezone": tz_name,
        "iso_datetime": now.isoformat(timespec="seconds"),
    }


TOOL_SPECS = [
    ToolSpec(
        name="get_today_date",
        description="Get today's date in a timezone (default Asia/Shanghai).",
        input_schema={
            "type": "object",
            "properties": {
                "timezone": {"type": "string", "description": "IANA timezone, e.g. Asia/Shanghai"},
                "date_format": {
                    "type": "string",
                    "description": "Python strftime format, default %Y-%m-%d",
                },
            },
            "additionalProperties": False,
        },
        handler=get_today_date,
    )
]
