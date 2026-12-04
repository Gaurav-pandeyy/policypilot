"""FastAPI application entry point."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api.errors import http_error, validation_error
from app.api.session import router as session_router
from app.config import Settings
from app.sessions import SessionStore

logger = logging.getLogger("policypilot")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the HTTP application."""
    settings = settings or Settings()
    store = SessionStore(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(store.cleanup)
        task = asyncio.create_task(store.cleanup_loop())
        logger.info("PolicyPilot ready")
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="PolicyPilot", lifespan=lifespan)
    app.state.settings = settings
    app.state.sessions = store
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.include_router(session_router)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Request failed (%s)", type(exc).__name__)
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "Something went wrong. Try again."}},
            500,
        )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
