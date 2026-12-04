"""FastAPI application entry point."""

import logging

from fastapi import FastAPI

from app.config import Settings

logger = logging.getLogger("policypilot")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the HTTP application."""
    app = FastAPI(title="PolicyPilot")
    app.state.settings = settings or Settings()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
