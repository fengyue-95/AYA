from __future__ import annotations

import os

import uvicorn

APP_HOST = os.getenv("AYA_APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("AYA_APP_PORT", "18000"))


def main() -> None:
    uvicorn.run(
        "service.app:app",
        host=APP_HOST,
        port=APP_PORT,
        reload=False,
    )


if __name__ == "__main__":
    main()
