"""Session lifecycle endpoints."""

from fastapi import APIRouter, Request, Response

from app.api.errors import APIError
from app.sessions import COOKIE

router = APIRouter(prefix="/api/session")


def get_session(request: Request) -> str:
    """Require a live session cookie."""
    sid = request.cookies.get(COOKIE)
    if not sid or request.app.state.sessions.get(sid) is None:
        raise APIError(404, "session_missing", "Start a new session to continue.")
    return sid


@router.post("")
def open_session(request: Request, response: Response) -> dict:
    """Return the live session or establish a fresh one for the visitor."""
    settings = request.app.state.settings
    store = request.app.state.sessions
    sid = request.cookies.get(COOKIE)
    meta = store.get(sid)
    if not meta:
        sid, meta = store.create()
        response.set_cookie(
            COOKIE,
            sid,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            max_age=max(1, int(store.ttl.total_seconds())),
        )
    return {
        "expires_at": store.expires(meta),
        "turnstile_site_key": (
            settings.turnstile_site_key if settings.turnstile_secret.get_secret_value() else ""
        ),
        "limits": {
            "max_files": settings.max_files,
            "max_file_mb": settings.max_file_mb,
            "max_pages": settings.max_pages,
            "session_ttl_hours": settings.session_ttl_hours,
            "rate_session_per_hour": settings.rate_session_per_hour,
            "rate_ip_per_min": settings.rate_ip_per_min,
            "global_daily_cap": settings.global_daily_cap,
        },
    }


@router.delete("", status_code=204)
def delete_session(request: Request, response: Response) -> None:
    """Remove the visitor's data and clear their cookie."""
    sid = request.cookies.get(COOKIE)
    if sid:
        try:
            request.app.state.sessions.delete(sid)
        except ValueError:
            pass
    response.delete_cookie(COOKIE)
