"""Adapt the PolicyPilot API to Catalyst's Python Advanced I/O runtime."""

import hashlib
import importlib
import json
import os
import sys
from collections import deque
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

BUNDLE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", "/tmp/policypilot"))
EXTERNAL_PACKAGES = {"fitz", "onnxruntime", "pymupdf"}
KEYWORD_ONLY = os.environ.get("KEYWORD_ONLY", "").lower() == "true"


class ArtifactError(RuntimeError):
    """A bootstrap error with details safe to report."""


def _runtime() -> Path:
    from fcntl import LOCK_EX, flock

    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    digest = os.environ.get("POLICYPILOT_RUNTIME_SHA256")
    if not digest:
        raise ArtifactError("The pinned runtime artifact is missing from function configuration.")
    full = DATA / f"runtime-{digest[:16]}"
    target = full.with_name(full.name + "-keyword") if KEYWORD_ONLY else full
    with (DATA / "runtime.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        if full.is_dir():
            return full
        if not target.is_dir():
            with TemporaryDirectory(dir=DATA) as scratch:
                archive = _download_runtime()
                if hashlib.sha256(archive).hexdigest() != digest:
                    raise ArtifactError("Runtime artifact checksum mismatch.")
                pending = Path(scratch) / "payload"
                with ZipFile(BytesIO(archive)) as package:
                    members = []
                    for item in package.namelist():
                        parts = item.split("/")
                        if KEYWORD_ONLY:
                            keep = parts[0] == "vendor" and parts[1] in {"fitz", "pymupdf"}
                        else:
                            keep = parts[0] == "model" or parts[1] in EXTERNAL_PACKAGES
                        if keep:
                            members.append(item)
                    package.extractall(pending, members)
                pending.rename(target)
    return target


def _download_runtime() -> bytes:
    try:
        import zcatalyst_sdk

        stratus = zcatalyst_sdk.initialize(scope="admin").stratus()
        bucket = stratus.bucket(os.environ["POLICYPILOT_RUNTIME_BUCKET"])
        signed = bucket.generate_presigned_url(
            os.environ["POLICYPILOT_RUNTIME_OBJECT"], url_action="GET", expiry_in_sec="120"
        )
        url = signed["signature"]
    except AttributeError as exc:
        raise ArtifactError(f"Could not sign the Stratus download (missing {exc.name}).") from None
    except Exception as exc:  # noqa: BLE001 - avoid reporting SDK credentials
        raise ArtifactError(f"Could not sign the Stratus download ({type(exc).__name__}).") from None
    try:
        with urlopen(url, timeout=12) as source:
            data = source.read(180 * 1024**2 + 1)
            if len(data) > 180 * 1024**2:
                raise ValueError("Unexpected artifact size")
            return data
    except Exception as exc:  # noqa: BLE001 - avoid reporting the signed URL
        status = getattr(exc, "code", type(exc).__name__)
        raise ArtifactError(f"Could not download the Stratus artifact ({status}).") from None


@lru_cache(maxsize=1)
def build_api():
    """Load the packaged dependencies and set up the function's local state."""
    runtime = _runtime()
    sys.path[:0] = [str(BUNDLE / "vendor"), str(runtime / "vendor")]
    os.environ.setdefault("FASTEMBED_CACHE_PATH", str(DATA / "model-cache"))
    # The SDK can import its typing extensions before the app's vendor path is available.
    if "typing_extensions" in sys.modules and not hasattr(sys.modules["typing_extensions"], "sentinel"):
        del sys.modules["typing_extensions"]
        importlib.import_module("typing_extensions")

    from a2wsgi import ASGIMiddleware

    from app.api.errors import APIError
    from app.config import Settings
    from app.ingest.indexer import FastEmbedder
    from app.main import create_app
    from app.retrieval.pipeline import Conversations

    class LocalConversations(Conversations):
        """Keep traces and recent turns between invocations on the same worker disk."""

        def _path(self, sid: str) -> Path:
            return self.sessions.path(sid) / "conversation.json"

        def _read(self, sid: str) -> dict:
            path = self._path(sid)
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

        def clear(self, sid: str) -> None:
            """Clear data from the worker's temporary disk."""
            self._path(sid).unlink(missing_ok=True)

        def history(self, sid: str) -> list[tuple[str, str]]:
            """Return recent exchanges from the active session."""
            return [tuple(pair) for pair in self._read(sid).get("history", [])]

        def record(self, sid: str, question_id: str, trace: dict,
                   exchange: tuple[str, str] | None = None) -> None:
            """Save a trace and, if supplied, the completed exchange."""
            if self.sessions.get(sid) is None:
                return
            data = self._read(sid)
            data.setdefault("traces", {})[question_id] = trace
            if exchange is not None:
                data["history"] = [*data.get("history", [])[-5:], exchange]
            path = self._path(sid)
            pending = path.with_suffix(".tmp")
            pending.write_text(json.dumps(data), encoding="utf-8")
            pending.replace(path)

        def trace(self, sid: str, question_id: str) -> dict:
            """Return the requested trace from the active session."""
            trace = self._read(sid).get("traces", {}).get(question_id)
            if trace is None or self.sessions.get(sid) is None:
                raise APIError(404, "trace_missing", "This answer trace is no longer available.")
            return trace

    api = create_app(
        Settings(data_dir=DATA, _env_file=None),
        embedder=FastEmbedder(model_path=runtime / "model", low_memory=True),
    )
    api.state.conversations = LocalConversations(api.state.sessions)
    return api, ASGIMiddleware(api)


def _load_limits(limits) -> None:
    path = DATA / "limits.json"
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8"))
        limits.ips = {key: deque(values) for key, values in saved["ips"].items() if values}
        limits.sessions = {key: deque(values) for key, values in saved["sessions"].items() if values}
        limits.last_ip_sweep = saved["last_ip_sweep"]
        limits.day = date.fromisoformat(saved["day"])
        limits.questions = saved["questions"]


def _save_limits(limits) -> None:
    pending = DATA / "limits.tmp"
    pending.write_text(json.dumps({
        "ips": {key: list(values) for key, values in limits.ips.items()},
        "sessions": {key: list(values) for key, values in limits.sessions.items()},
        "last_ip_sweep": limits.last_ip_sweep,
        "day": limits.day.isoformat(),
        "questions": limits.questions,
    }), encoding="utf-8")
    pending.replace(DATA / "limits.json")


def _environ(request) -> dict:
    environ = request.environ.copy()
    environ["wsgi.url_scheme"] = "https"
    if request.method in {"POST", "PUT", "PATCH"}:
        raw = request.get_data(cache=True)
        content_type = request.content_type
        if not raw and request.mimetype == "multipart/form-data" and request.files:
            import httpx

            files = [(name, (file.filename, file.stream, file.content_type))
                     for name, file in request.files.items(multi=True)]
            multipart = httpx.Request("POST", "http://localhost", files=files)
            raw = multipart.read()
            content_type = multipart.headers["Content-Type"]
        environ["wsgi.input"] = BytesIO(raw)
        environ["CONTENT_LENGTH"] = str(len(raw))
        if content_type:
            environ["CONTENT_TYPE"] = content_type
    return environ


def handler(request):
    """Invoke the API while serializing updates to the worker's temporary disk."""
    from fcntl import LOCK_EX, flock

    from flask import Response, jsonify

    try:
        api, wsgi = build_api()
    except Exception as exc:  # noqa: BLE001 - keep the private artifact URL out of logs
        import logging

        reason = str(exc) if isinstance(exc, ArtifactError) else type(exc).__name__
        if isinstance(exc, ImportError):
            reason = f"Native dependency import failed: {str(exc).strip()[:450]}"
        if isinstance(exc, OSError):
            free = disk_usage(DATA.parent).free // 1024**2
            stage = "imports" if any(DATA.glob("runtime-*")) else "extraction"
            reason = f"{reason} during {stage} (errno {exc.errno}, {free} MiB free)."
        logging.getLogger("policypilot").error("Catalyst runtime startup failed: %s", reason)
        return jsonify(error={"code": "runtime_unavailable",
                               "message": f"The API runtime is unavailable. {reason}"}), 503
    settings = api.state.settings
    if (request.content_length or 0) > settings.max_files * settings.max_file_bytes:
        return jsonify(error={"code": "request_too_large",
                               "message": "Split the upload into smaller batches."}), 413

    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (DATA / "request.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        _load_limits(api.state.limits)
        api.state.documents.cache.clear()
        api.state.sessions.cleanup()
        api.state.documents.recover()
        # Catalyst buffers responses. Complete upload jobs before returning the response.
        try:
            return Response.from_app(wsgi, _environ(request), buffered=True)
        finally:
            _save_limits(api.state.limits)
