import time
from uuid import UUID

from fastapi.testclient import TestClient

from app import sessions
from app.config import Settings
from app.main import create_app
from app.sessions import COOKIE


def test_session_cookie_reuse_and_delete(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        response = client.post("/api/session")
        sid = client.cookies[COOKIE]
        assert UUID(sid).version == 4
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "SameSite=lax" in response.headers["set-cookie"]
        assert client.post("/api/session").json() == response.json()
        assert app.state.sessions.path(sid).is_dir()
        assert client.delete("/api/session").status_code == 204
        assert COOKIE not in client.cookies
        assert not app.state.sessions.path(sid).exists()


def test_cleanup_on_startup_and_periodically(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "CLEANUP_INTERVAL", 0.01)
    app = create_app(Settings(data_dir=tmp_path, session_ttl_hours=0.00002))
    store = app.state.sessions
    old_sid, _ = store.create()
    time.sleep(0.09)
    with TestClient(app) as client:
        assert not store.path(old_sid).exists()
        client.post("/api/session")
        path = store.path(client.cookies[COOKIE])
        deadline = time.monotonic() + 1
        while path.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not path.exists()
