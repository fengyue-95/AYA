"""Local tool for asking human for help."""
from __future__ import annotations

from backend.service.common.tool_loader import ToolSpec


def ask_human(inquire: str) -> dict:
    """Ask human for help.

    This tool displays a question to the human and waits for their input.
    Use this when you need human assistance or clarification.

    Args:
        inquire: The question you want to ask human
    """
    if not inquire:
        return {"error": "inquire 不能为空"}

    try:
        response = input(f"""Bot: {inquire}

You: """).strip()

        if not response:
            return {
                "status": "empty",
                "inquire": inquire,
                "response": "",
                "message": "人类未提供回答",
            }

        return {
            "status": "ok",
            "inquire": inquire,
            "response": response,
        }
    except EOFError:
        return {"error": "输入已关闭（EOF）"}
    except KeyboardInterrupt:
        return {"error": "用户中断输入（Ctrl+C）"}
    except Exception as exc:
        return {"error": f"获取输入失败: {exc}"}


TOOL_SPECS = [
    ToolSpec(
        name="ask_human",
        description="Ask human for help when you need assistance or clarification",
        input_schema={
            "type": "object",
            "properties": {
                "inquire": {"type": "string", "description": "The question you want to ask human"},
            },
            "required": ["inquire"],
            "additionalProperties": False,
        },
        handler=ask_human,
    )
]
