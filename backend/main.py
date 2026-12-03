"""Entrypoint for running the CONTINUITY-X FastAPI application with Uvicorn."""

import uvicorn

from backend.api import create_app
from backend.config import get_settings

app = create_app(enable_background_loops=True)


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
    )


if __name__ == "__main__":
    run()
