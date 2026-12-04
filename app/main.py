"""FastAPI application entry point."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.api.chat import router as chat_router
from app.api.documents import router as documents_router
from app.api.errors import http_error, validation_error
from app.api.session import router as session_router
from app.api.trace import router as trace_router
from app.config import Settings
from app.ingest.documents import Documents
from app.ingest.indexer import Embedder, FastEmbedder
from app.limits import RateLimits, RequestLimits
from app.llm.base import LLMClient
from app.llm.openai_compat import OpenAICompatClient
from app.retrieval.pipeline import Conversations
from app.retrieval.rerank import FastReranker
from app.sessions import SessionStore

logger = logging.getLogger("policypilot")


def create_app(
    settings: Settings | None = None, *, embedder: Embedder | None = None,
    llm: LLMClient | None = None,
) -> FastAPI:
    """Build the HTTP application."""
    settings = settings or Settings()
    store = SessionStore(settings)
    documents = Documents(settings, store, embedder or FastEmbedder())
    limits = RateLimits(settings)
    store.on_delete.append(limits.clear)
    for name in ("openai", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(store.cleanup)
        await asyncio.to_thread(documents.recover)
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
    app.state.documents = documents
    app.state.limits = limits
    app.add_middleware(RequestLimits, limits=limits,
                       max_body_bytes=settings.max_files * settings.max_file_bytes)
    app.state.conversations = Conversations(store)
    app.state.reranker = FastReranker() if settings.enable_reranker else None
    app.state.llm_factory = lambda key: llm or OpenAICompatClient(settings, key)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.include_router(session_router)
    app.include_router(documents_router)
    app.include_router(trace_router)
    app.include_router(chat_router)
    static = Path(__file__).with_name("static")
    app.mount("/assets", StaticFiles(directory=static), name="assets")

    @app.get("/", include_in_schema=False)
    def playground() -> FileResponse:
        return FileResponse(static / "index.html")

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
