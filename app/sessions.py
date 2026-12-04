"""Session metadata, expiry, and disk cleanup."""

import asyncio
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from app.config import Settings

COOKIE = "policypilot_session"
CLEANUP_INTERVAL = 600


class SessionStore:
    """Manage UUID-keyed directories in one process."""

    def __init__(self, settings: Settings) -> None:
        self.root = settings.data_dir / "sessions"
        self.ttl = timedelta(hours=settings.session_ttl_hours)
        self.lock = RLock()
        self.on_delete: list[Callable[[str], None]] = []

    def create(self) -> tuple[str, dict]:
        """Create an empty session with a fixed expiration."""
        with self.lock:
            sid = str(uuid4())
            self.path(sid).mkdir(parents=True)
            meta = {"created_at": datetime.now(UTC).isoformat(), "documents": {}}
            self.save(sid, meta)
            return sid, meta

    def path(self, sid: str) -> Path:
        """Return the directory for a validated session ID."""
        return self.root / str(UUID(sid))

    def save(self, sid: str, meta: dict) -> None:
        """Replace metadata atomically while holding the store lock."""
        path = self.path(sid) / "meta.json"
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(meta), encoding="utf-8")
        pending.replace(path)

    def expires(self, meta: dict) -> datetime:
        """Calculate the expiry timestamp from the creation timestamp."""
        return datetime.fromisoformat(meta["created_at"]) + self.ttl

    def get(self, sid: str | None) -> dict | None:
        """Return metadata for a live session."""
        if not sid:
            return None
        with self.lock:
            try:
                if str(UUID(sid)) != sid:
                    return None
                self.finish_transaction(self.path(sid))
                meta = json.loads((self.path(sid) / "meta.json").read_text(encoding="utf-8"))
                if self.expires(meta) > datetime.now(UTC):
                    return meta
            except (ValueError, KeyError, FileNotFoundError):
                pass
        return None

    def delete(self, sid: str) -> None:
        """Remove a session directory and its data."""
        with self.lock:
            sid = str(UUID(sid))
            path = self.path(sid)
            if path.is_dir():
                shutil.rmtree(path)
            for callback in self.on_delete:
                callback(sid)

    def finish_transaction(self, path: Path) -> None:
        """Finish publishing an index transaction interrupted during replacement."""
        ready = path / ".index-ready"
        if ready.is_dir():
            for name in ("chunks.jsonl", "embeddings.npy", "meta.json"):
                file = ready / name
                if file.exists():
                    file.replace(path / name)
            ready.rmdir()

    def cleanup(self) -> None:
        """Delete expired or incomplete UUID-named session directories."""
        with self.lock:
            if not self.root.exists():
                return
            for path in self.root.iterdir():
                if not path.is_dir() or path.is_symlink():
                    continue
                try:
                    valid = str(UUID(path.name, version=None)) == path.name
                except ValueError:
                    valid = False
                if valid and self.get(path.name) is None:
                    self.delete(path.name)

    async def cleanup_loop(self) -> None:
        """Run periodic cleanup without blocking the event loop."""
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            await asyncio.to_thread(self.cleanup)
