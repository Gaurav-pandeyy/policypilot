"""Single-process request budgets and an ASGI body-size guard."""

from collections import deque
from datetime import UTC, datetime
from tempfile import SpooledTemporaryFile
from threading import Lock
from time import monotonic

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import APIError
from app.config import Settings


class RateLimits:
    """Track sliding windows and the shared UTC-day question cap."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.lock = Lock()
        self.ips: dict[str, deque[float]] = {}
        self.sessions: dict[str, deque[float]] = {}
        self.last_ip_sweep = 0.0
        self.day = datetime.now(UTC).date()
        self.questions = 0

    @staticmethod
    def _trim(window: deque[float], cutoff: float) -> None:
        while window and window[0] <= cutoff:
            window.popleft()

    def ip(self, address: str) -> None:
        """Charge an API request against the client IP's rolling minute."""
        with self.lock:
            now = monotonic()
            if now - self.last_ip_sweep >= 60:
                self.ips = {ip: times for ip, times in self.ips.items() if times[-1] > now - 60}
                self.last_ip_sweep = now
            window = self.ips.setdefault(address, deque())
            self._trim(window, now - 60)
            if len(window) >= self.settings.rate_ip_per_min:
                raise APIError(429, "ip_rate_limit", "Too many requests. Try again in a minute.")
            window.append(now)

    def chat(self, sid: str, byo_key: bool) -> None:
        """Charge an accepted question, exempting BYO requests from the shared cap."""
        with self.lock:
            today = datetime.now(UTC).date()
            if self.day != today:
                self.day, self.questions = today, 0
            if not byo_key and self.questions >= self.settings.global_daily_cap:
                raise APIError(429, "daily_cap",
                               "Today's shared question limit is full. Come back tomorrow or use your own key.")
            now = monotonic()
            window = self.sessions.setdefault(sid, deque())
            self._trim(window, now - 3600)
            if len(window) >= self.settings.rate_session_per_hour:
                raise APIError(429, "session_rate_limit",
                               "This session reached its hourly question limit. Try again later.")
            window.append(now)
            if not byo_key:
                self.questions += 1

    def clear(self, sid: str) -> None:
        """Forget a deleted session's question window."""
        with self.lock:
            self.sessions.pop(sid, None)


class RequestLimits:
    """Reject oversized request bodies before parsing and disable API caching."""

    def __init__(self, app: ASGIApp, limits: RateLimits, max_body_bytes: int) -> None:
        self.app = app
        self.limits = limits
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def api_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        too_large = APIError(413, "request_too_large",
                             "This upload is too large. Split it into smaller batches.")
        try:
            address = scope.get("client")
            self.limits.ip(address[0] if address else "unknown")
            length = Headers(scope=scope).get("content-length")
            if length is not None:
                try:
                    if not length.isascii() or not length.isdecimal() or len(length) > 20:
                        raise ValueError
                    length = int(length)
                except ValueError:
                    raise APIError(400, "invalid_length", "Invalid Content-Length header.") from None
                if length > self.max_body_bytes:
                    raise too_large
        except APIError as exc:
            await JSONResponse({"error": exc.detail}, exc.status_code)(scope, receive, api_send)
            return

        with SpooledTemporaryFile(max_size=1024**2) as body:
            total = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                data = message.get("body", b"")
                total += len(data)
                if total > self.max_body_bytes:
                    await JSONResponse({"error": too_large.detail}, 413)(scope, receive, api_send)
                    return
                body.write(data)
                if not message.get("more_body"):
                    break
            body.seek(0)
            remaining = total
            exhausted = False

            async def replay() -> Message:
                nonlocal remaining, exhausted
                if exhausted:
                    return await receive()
                data = body.read(65536)
                remaining -= len(data)
                exhausted = remaining == 0
                return {"type": "http.request", "body": data, "more_body": not exhausted}

            await self.app(scope, replay, api_send)
