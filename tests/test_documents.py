import pymupdf
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingest.indexer import FakeEmbedder
from app.main import create_app
from app.sessions import COOKIE


def test_upload_limit_index_and_remove(tmp_path):
    app = create_app(Settings(data_dir=tmp_path), embedder=FakeEmbedder())
    with TestClient(app) as client:
        client.post("/api/session")
        files = [("files", (f"file-{i}.txt", b"Public records are retained for three years."))
                 for i in range(5)]
        response = client.post("/api/documents", files=files)
        assert response.status_code == 202
        assert all(doc["status"] == "queued" for doc in response.json()["documents"])
        assert client.post("/api/documents", files=files[:1]).json()["error"]["code"] == "file_limit"
        docs = client.get("/api/documents").json()["documents"]
        assert all(doc["status"] == "indexed" for doc in docs) and len(docs) == 5
        sid = client.cookies[COOKIE]
        path = app.state.sessions.path(sid)
        assert (path / "embeddings.npy").is_file()
        app.state.documents.cache.clear()
        snapshot = app.state.documents.index(sid)
        chunk = next(c for c in snapshot.chunks if c.doc_id == docs[0]["doc_id"])
        source_url = f"/api/chunks/{chunk.chunk_id}"
        assert client.get(source_url).json()["page"] == 1
        assert client.get(source_url, cookies={COOKIE: "invalid"}).status_code == 404
        assert client.delete(f"/api/documents/{chunk.doc_id}").status_code == 204
        assert client.get(source_url).status_code == 404
        assert not (path / f"{chunk.doc_id}.txt").exists()
        assert len(app.state.documents.index(sid).chunks) == 4


def test_bad_magic_size_and_scanned_failure(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, max_file_mb=1), embedder=FakeEmbedder())
    with TestClient(app) as client:
        client.post("/api/session")
        assert client.post("/api/documents", files={"files": ("fake.pdf", b"not a pdf")}).status_code == 400
        large = {"files": ("big.txt", b"a" * (1024**2 + 1))}
        assert client.post("/api/documents", files=large).status_code == 413
        with pymupdf.open() as pdf:
            pdf.new_page()
            response = client.post("/api/documents", files={"files": ("scan.pdf", pdf.tobytes())})
        assert response.status_code == 202
        doc, = client.get("/api/documents").json()["documents"]
        assert doc["status"] == "failed"
        assert "OCR is disabled" in doc["reason"]
