"""Question answering over an SSE response."""

import json
import logging
from collections.abc import Iterator
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from app.api.documents import SessionID
from app.llm.answer import count_prompt, stream_answer
from app.llm.base import LLMError
from app.llm.prompts import rewrite_messages
from app.retrieval.pipeline import Mode, retrieve

router = APIRouter(prefix="/api")
logger = logging.getLogger("policypilot")


class ChatBody(BaseModel):
    """One trimmed question from the visitor."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat")
def chat(
    body: ChatBody, request: Request, sid: SessionID,
    x_user_llm_key: Annotated[str | None, Header(max_length=2048)] = None,
) -> StreamingResponse:
    """Stream retrieval-grounded answers for the active session."""
    state = request.app.state
    question_id = uuid4().hex
    key = (x_user_llm_key or "").strip() or None
    with state.sessions.lock:
        snapshot = state.documents.index(sid)
        history = state.conversations.history(sid)
        state.limits.chat(sid, bool(key))
    settings = state.settings
    use_passages = settings.enable_passage_answers and not (key or settings.llm_api_key.get_secret_value())
    client = None if use_passages else state.llm_factory(key)
    mode: Mode = "hybrid_rerank" if settings.enable_reranker else "hybrid"
    if settings.keyword_only or (snapshot.chunks and not snapshot.vectors.shape[1]):
        mode = "bm25"
    conversations = state.conversations
    rewrite_tokens = 0

    def rewrite(question: str, recent: list[tuple[str, str]]) -> str:
        nonlocal rewrite_tokens
        if client is None:
            return question
        messages = rewrite_messages(question, recent)
        rewrite_tokens = count_prompt(messages)
        try:
            return client.chat(messages, stream=False).strip()[:2000]
        except LLMError:
            return question

    def events() -> Iterator[str]:
        trace = None
        try:
            retrieval = retrieve(
                snapshot, state.documents.embedder, body.question, top_k=settings.top_k,
                mode=mode,
                reranker=state.reranker, history=history, rewrite=rewrite if client else None,
            )
            trace = retrieval.trace
            trace["rewrite_prompt_tokens"] = rewrite_tokens
            for name, payload in stream_answer(
                client, retrieval.trace["rewritten_query"], retrieval,
                min_score=settings.min_retrieval_score, claim_check=settings.enable_claim_check,
            ):
                if name == "done":
                    with state.sessions.lock:
                        current = state.documents.index(sid)
                        remaining = {chunk.chunk_id for chunk in current.chunks}
                        changed = any(chunk.chunk_id not in remaining for chunk in retrieval.chunks)
                        if not changed:
                            conversations.record(sid, question_id, trace,
                                                 (body.question, payload["answer"]))
                    if changed:
                        yield _sse("error", {"error": {"code": "sources_changed",
                                   "message": "The sources changed. Ask again."}})
                        return
                    payload["question_id"] = question_id
                yield _sse(name, payload)
        except Exception as exc:  # noqa: BLE001 - the stream needs a terminal error event
            if not isinstance(exc, LLMError):
                logger.warning("Answer failed (%s)", type(exc).__name__)
            if trace is not None:
                conversations.record(sid, question_id, trace)
            message = str(exc) if isinstance(exc, LLMError) else "The answer failed. Try again."
            yield _sse("error", {"error": {"code": "answer_unavailable", "message": message},
                                 "question_id": question_id})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
