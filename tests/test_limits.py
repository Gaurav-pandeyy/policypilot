from fastapi.testclient import TestClient

from app.api import turnstile
from app.config import Settings
from app.ingest.indexer import FakeEmbedder
from app.main import create_app


def test_rate_limit_per_ip(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, rate_ip_per_min=1))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.post("/api/session").json()["error"]["code"] == "ip_rate_limit"


def test_shared_cap_byo_exemption_and_session_limit(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, global_daily_cap=1, rate_session_per_hour=2))
    with TestClient(app) as client:
        client.post("/api/session")
        assert client.post("/api/chat", json={"question": "A"}).status_code == 200
        response = client.post("/api/chat", json={"question": "B"})
        assert response.status_code == 429 and "Come back tomorrow" in response.text
        headers = {"X-User-LLM-Key": "private-key"}
        assert client.post("/api/chat", json={"question": "C"}, headers=headers).status_code == 200
        response = client.post("/api/chat", json={"question": "D"}, headers=headers)
        assert response.json()["error"]["code"] == "session_rate_limit"


def test_body_cap_for_declared_and_streamed_payloads(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, max_files=1, max_file_mb=1))
    with TestClient(app) as client:
        content = b"X" * (1024**2 + 1)
        assert client.post("/api/chat", content=content).status_code == 413
        response = client.post("/api/chat", content=iter([content[:500], content[500:]]))
        assert response.json()["error"]["code"] == "request_too_large"


def test_turnstile_is_enabled_only_with_secret(tmp_path, monkeypatch):
    calls = []

    async def verify(token, secret):
        calls.append((token, secret))
        return token == "ok"

    monkeypatch.setattr(turnstile, "verify", verify)
    config = Settings(data_dir=tmp_path, turnstile_secret="secret", turnstile_site_key="public")
    with TestClient(create_app(config, embedder=FakeEmbedder())) as client:
        assert client.post("/api/session").json()["turnstile_site_key"] == "public"
        files = {"files": ("policy.txt", b"An example policy.")}
        assert client.post("/api/documents", files=files).status_code == 403
        assert client.post("/api/documents", files=files,
                           headers={"X-Turnstile-Token": "ok"}).status_code == 202
    assert calls == [("ok", "secret")]
