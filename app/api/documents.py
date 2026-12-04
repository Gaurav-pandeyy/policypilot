"""Upload, sample, status, deletion, and citation routes."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.errors import APIError
from app.api.session import get_session
from app.api.turnstile import protect_upload
from app.ingest.documents import Documents
from app.ingest.parsers import ALLOWED

router = APIRouter(prefix="/api")
SessionID = Annotated[str, Depends(get_session)]


def _queue(
    service: Documents, sid: str, uploads: list[tuple[str, bytes]], tasks: BackgroundTasks
) -> dict:
    queued = service.queue(sid, uploads)
    for doc in queued:
        tasks.add_task(service.process, sid, doc["doc_id"])
    return {"documents": queued}


@router.post("/documents", status_code=202, dependencies=[Depends(protect_upload)])
async def upload(
    request: Request, tasks: BackgroundTasks, sid: SessionID,
    files: Annotated[list[UploadFile], File()],
) -> dict:
    """Accept up to the number of remaining document slots."""
    service = request.app.state.documents
    if len(files) > service.settings.max_files:
        raise APIError(400, "file_limit",
                       f"Each session can hold up to {service.settings.max_files} files.")
    uploads = []
    for file in files:
        data = await file.read(service.settings.max_file_bytes + 1)
        uploads.append(await run_in_threadpool(service.prepare, file.filename or "", data))
    return await run_in_threadpool(_queue, service, sid, uploads, tasks)


@router.post("/documents/samples", status_code=202, dependencies=[Depends(protect_upload)])
def samples(request: Request, tasks: BackgroundTasks, sid: SessionID) -> dict:
    """Queue local sample documents in filename order."""
    service = request.app.state.documents
    sources = sorted(
        path for path in service.settings.samples_dir.glob("*")
        if path.is_file() and path.suffix.lower() in ALLOWED and not path.is_symlink()
        and path.name not in {"README.md", "SOURCES.md"}
    )
    if not sources and not service.settings.enable_example_document:
        raise APIError(404, "samples_missing", "Sample documents are not available yet.")
    remaining = service.settings.max_files - len(service.list(sid))
    if remaining <= 0:
        raise APIError(400, "file_limit", "Remove a document before loading samples.")
    if not sources:
        example = service.prepare(
            "Example audit log policy.txt",
            b"Fictional example policy. Audit logs are retained for 90 days after creation. "
            b"Only designated security staff may access them. Review access every quarter.",
        )
        return {**_queue(service, sid, [example], tasks),
                "suggested_question": "How long are audit logs retained?"}
    uploads = []
    for path in sources[:remaining]:
        with path.open("rb") as source:
            uploads.append(service.prepare(path.name, source.read(service.settings.max_file_bytes + 1)))
    return _queue(service, sid, uploads, tasks)


@router.get("/documents")
def list_documents(request: Request, sid: SessionID) -> dict:
    """Return queued, parsing, indexed, and failed files."""
    return {"documents": request.app.state.documents.list(sid)}


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: str, request: Request, sid: SessionID) -> None:
    """Delete a single document and update the index."""
    state = request.app.state
    with state.sessions.lock:
        state.documents.delete(sid, doc_id)
        state.conversations.clear(sid)


@router.get("/chunks/{chunk_id}")
def get_chunk(chunk_id: str, request: Request, sid: SessionID) -> dict:
    """Return the complete source passage for one citation."""
    return asdict(request.app.state.documents.chunk(sid, chunk_id))
