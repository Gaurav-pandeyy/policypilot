"""Coordinate uploads, background processing, and index updates."""

import json
import logging
import shutil
from pathlib import Path
from threading import Lock
from uuid import uuid4

import numpy as np

from app.api.errors import APIError
from app.config import Settings
from app.ingest.chunker import Chunk, chunk_document
from app.ingest.indexer import Embedder, Index
from app.ingest.parsers import ParseError, parse_document, validate_type
from app.sessions import SessionStore

logger = logging.getLogger("policypilot")
pdf_lock = Lock()


class Documents:
    """Manage uploads and cached index snapshots for live sessions."""

    def __init__(self, settings: Settings, sessions: SessionStore, embedder: Embedder) -> None:
        self.settings = settings
        self.sessions = sessions
        self.embedder = embedder
        self.cache: dict[str, Index] = {}
        sessions.on_delete.append(lambda sid: self.cache.pop(sid, None))

    def meta(self, sid: str) -> dict:
        """Require live session metadata under the store lock."""
        meta = self.sessions.get(sid)
        if meta is None:
            raise APIError(404, "session_missing", "Start a new session to continue.")
        return meta

    def _raw(self, sid: str, doc: dict) -> Path:
        return self.sessions.path(sid) / f"{doc['doc_id']}{Path(doc['doc_name']).suffix.lower()}"

    def prepare(self, name: str, data: bytes) -> tuple[str, bytes]:
        """Validate one incoming filename and file payload."""
        name = name.replace("\\", "/").split("/")[-1]
        if len(name) > 255 or any(ord(char) < 32 for char in name):
            raise APIError(400, "invalid_filename", "Choose a shorter, printable filename.")
        if len(data) > self.settings.max_file_bytes:
            raise APIError(413, "file_too_large",
                           f"Each file must be {self.settings.max_file_mb} MB or smaller.")
        try:
            validate_type(name, data)
        except ParseError as exc:
            raise APIError(400, "invalid_document", str(exc)) from exc
        return name, data

    def queue(self, sid: str, uploads: list[tuple[str, bytes]]) -> list[dict]:
        """Reserve slots and atomically register a validated upload batch."""
        with self.sessions.lock:
            meta = self.meta(sid)
            documents = meta["documents"]
            if len(uploads) > self.settings.max_files - len(documents):
                raise APIError(400, "file_limit",
                               f"Each session can hold up to {self.settings.max_files} files.")
            queued = []
            try:
                for name, data in uploads:
                    doc = {"doc_id": uuid4().hex, "doc_name": name, "status": "queued"}
                    queued.append(doc)
                    self._raw(sid, doc).write_bytes(data)
                    documents[doc["doc_id"]] = doc
                self.sessions.save(sid, meta)
            except OSError:
                for doc in queued:
                    self._raw(sid, doc).unlink(missing_ok=True)
                raise
            return queued

    def list(self, sid: str) -> list[dict]:
        """List the session's document statuses."""
        with self.sessions.lock:
            return list(self.meta(sid)["documents"].values())

    def index(self, sid: str) -> Index:
        """Load and cache the current immutable index snapshot."""
        with self.sessions.lock:
            self.meta(sid)
            snapshot = self.cache.get(sid)
            if snapshot is None:
                snapshot = self.cache[sid] = Index.load(self.sessions.path(sid))
            return snapshot

    def chunk(self, sid: str, chunk_id: str) -> Chunk:
        """Find a source chunk belonging to the active session."""
        chunk = next((c for c in self.index(sid).chunks if c.chunk_id == chunk_id), None)
        if chunk is None:
            raise APIError(404, "chunk_missing", "This source is no longer available.")
        return chunk

    def _commit(self, sid: str, meta: dict, index: Index) -> None:
        path = self.sessions.path(sid)
        pending = path / ".index-write"
        if pending.exists():
            shutil.rmtree(pending)
        pending.mkdir()
        index.save(pending)
        (pending / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self.cache.pop(sid, None)
        pending.rename(path / ".index-ready")
        self.sessions.finish_transaction(path)
        self.cache[sid] = index

    def delete(self, sid: str, doc_id: str) -> None:
        """Remove a document and its indexed rows using one store transaction."""
        with self.sessions.lock:
            meta = self.meta(sid)
            doc = meta["documents"].pop(doc_id, None)
            if doc is None:
                raise APIError(404, "document_missing", "This document is no longer available.")
            index = self.index(sid).without(doc_id)
            self._commit(sid, meta, index)
            self._raw(sid, doc).unlink(missing_ok=True)

    def recover(self) -> None:
        """Mark jobs interrupted by a restart and discard orphaned raw files."""
        with self.sessions.lock:
            if not self.sessions.root.exists():
                return
            for path in self.sessions.root.iterdir():
                sid = path.name
                if not path.is_dir() or path.is_symlink() or (meta := self.sessions.get(sid)) is None:
                    continue
                changed = False
                raw_files = set()
                for doc in meta["documents"].values():
                    raw_files.add(self._raw(sid, doc))
                    if doc["status"] in {"queued", "parsing"}:
                        doc.update(status="failed", reason="Indexing was interrupted. Upload again.")
                        changed = True
                if changed:
                    self.sessions.save(sid, meta)
                for raw in path.glob("*.*"):
                    if raw not in raw_files and raw.name not in {
                        "meta.json", "chunks.jsonl", "embeddings.npy", "conversation.json"
                    } and raw.is_file():
                        raw.unlink()

    def process(self, sid: str, doc_id: str) -> None:
        """Parse and index a queued file, or record a safe failure reason."""
        try:
            with self.sessions.lock:
                meta = self.sessions.get(sid)
                doc = meta["documents"].get(doc_id) if meta else None
                if not doc or doc["status"] != "queued":
                    return
                doc["status"] = "parsing"
                self.sessions.save(sid, meta)
                data = self._raw(sid, doc).read_bytes()
            name = doc["doc_name"]
            if Path(name).suffix.lower() == ".pdf":
                with pdf_lock:
                    pages = parse_document(name, data, self.settings.max_pages,
                                           self.settings.enable_ocr)
            else:
                pages = parse_document(name, data, self.settings.max_pages)
            chunks = chunk_document(name, pages, doc_id=doc_id)
            if self.settings.keyword_only:
                vectors = np.empty((len(chunks), 0), dtype=np.float32)
            else:
                vectors = self.embedder.passages([chunk.index_text for chunk in chunks])
            with self.sessions.lock:
                meta = self.sessions.get(sid)
                doc = meta["documents"].get(doc_id) if meta else None
                if doc:
                    doc["status"] = "indexed"
                    snapshot = self.index(sid)
                    if snapshot.chunks and not (snapshot.vectors.shape[1] and vectors.shape[1]):
                        # A live keyword-only index stays searchable across a mode change.
                        snapshot = Index(snapshot.chunks, snapshot.vectors[:, :0])
                        vectors = vectors[:, :0]
                    self._commit(sid, meta, snapshot.extend(chunks, vectors))
        except Exception as exc:  # noqa: BLE001 - queued jobs must reach a terminal status
            if not isinstance(exc, ParseError):
                logger.warning("Indexing failed (%s)", type(exc).__name__)
            reason = str(exc) if isinstance(exc, ParseError) else "Indexing failed. Try again."
            with self.sessions.lock:
                meta = self.sessions.get(sid)
                doc = meta["documents"].get(doc_id) if meta else None
                if doc and doc["status"] != "indexed":
                    doc.update(status="failed", reason=reason)
                    self.sessions.save(sid, meta)
