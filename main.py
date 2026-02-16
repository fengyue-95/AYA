from __future__ import annotations

import os

import uvicorn

APP_HOST = os.getenv("BROWSER_USE_WS_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("BROWSER_USE_WS_PORT", "8000"))


def main() -> None:
    uvicorn.run(
        "service.browser_use_ws:app",
        host=APP_HOST,
        port=APP_PORT,
        reload=False,
    )


if __name__ == "__main__":
    main()
