"""Session-scoped retrieval traces."""

from fastapi import APIRouter, Request

from app.api.documents import SessionID

router = APIRouter(prefix="/api")


@router.get("/trace/{question_id}")
def get_trace(question_id: str, request: Request, sid: SessionID) -> dict:
    """Return the recorded retrieval stages for one question."""
    return request.app.state.conversations.trace(sid, question_id)
