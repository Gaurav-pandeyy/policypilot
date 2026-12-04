from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert "Get answers with receipts." in client.get("/").text
        assert client.get("/assets/app.js").status_code == 200
