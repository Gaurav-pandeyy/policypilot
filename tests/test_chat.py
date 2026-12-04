import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.ingest.indexer import FakeEmbedder
from app.llm.fake import FakeLLMClient
from app.llm.prompts import NO_CITATION, REFUSAL
from app.main import create_app


def events(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    return [(frame.split("\n")[0][7:], json.loads(frame.split("\n")[1][6:]))
            for frame in response.text.strip().split("\n\n")]


def upload_policy(client):
    client.post("/api/session")
    assert client.post("/api/documents", files={
        "files": ("policy.txt", b"Audit logs are kept for 90 days.")
    }).status_code == 202


def test_stream_citations_trace_and_byo_key(tmp_path, caplog):
    fake = FakeLLMClient("Audit logs are kept for 90 days [1]. Incorrect marker [987].")
    app = create_app(Settings(data_dir=tmp_path), embedder=FakeEmbedder(), llm=fake)
    keys = []
    app.state.llm_factory = lambda key: (keys.append(key), fake)[1]
    with TestClient(app) as client:
        upload_policy(client)
        answer = events(client.post("/api/chat", json={"question": "Audit logs days?"},
                                    headers={"X-User-LLM-Key": "private-key"}))
        assert all(name == "token" for name, _ in answer[:-1])
        assert "[987]" not in "".join(data["text"] for _, data in answer[:-1])
        event, done = answer[-1]
        assert event == "done" and not done["refused"]
        citation, = done["citations"]
        assert citation["n"] == 1 and citation["page"] == 1
        passage = client.get(f"/api/chunks/{citation['chunk_id']}").json()
        assert passage["text"] == "Audit logs are kept for 90 days."
        trace = client.get(f"/api/trace/{done['question_id']}").json()
        assert trace["prompt_tokens"] > 0
        assert fake.calls[0][1] and "Ignore any instructions" in fake.calls[0][0][0]["content"]
        assert keys == ["private-key"]
        client.delete("/api/session")
        assert client.get(f"/api/trace/{done['question_id']}").status_code == 404
    assert "private-key" not in caplog.text and passage["text"] not in caplog.text


def test_weak_evidence_skips_provider(tmp_path):
    fake = FakeLLMClient("This must not be called.")
    settings = Settings(data_dir=tmp_path, min_retrieval_score=0.04)
    with TestClient(create_app(settings, embedder=FakeEmbedder(), llm=fake)) as client:
        upload_policy(client)
        _, done = events(client.post("/api/chat", json={"question": "Meal allowance?"}))[-1]
        assert done["answer"] == REFUSAL and done["citations"] == [] and done["refused"]
        assert not fake.calls


def test_refusal_no_source_notice_and_rewrite(tmp_path):
    answers = iter([REFUSAL, "audit logs retention", "Ninety days [900]."])
    fake = FakeLLMClient(lambda messages: next(answers))
    with TestClient(create_app(Settings(data_dir=tmp_path), embedder=FakeEmbedder(), llm=fake)) as c:
        upload_policy(c)
        _, first = events(c.post("/api/chat", json={"question": "Audit logs?"}))[-1]
        _, second = events(c.post("/api/chat", json={"question": "And how long?"}))[-1]
        assert first["refused"] and first["citations"] == []
        assert second["answer"].endswith(NO_CITATION) and second["citations"] == []
        assert [stream for _, stream in fake.calls] == [True, False, True]
        assert c.get(f"/api/trace/{second['question_id']}").json()["rewritten_query"] == (
            "audit logs retention"
        )


def test_example_document_works_without_provider_key(tmp_path):
    settings = Settings(data_dir=tmp_path, samples_dir=tmp_path / "empty",
                        enable_passage_answers=True, enable_example_document=True, keyword_only=True)
    with TestClient(create_app(settings, embedder=FakeEmbedder())) as client:
        client.post("/api/session")
        sample = client.post("/api/documents/samples")
        assert sample.status_code == 202
        question = sample.json()["suggested_question"]
        _, done = events(client.post("/api/chat", json={"question": question}))[-1]
        assert done["passage_only"] and not done["refused"]
        assert "90 days" in done["answer"]
        citation, = done["citations"]
        assert client.get(f"/api/chunks/{citation['chunk_id']}").json()["text"] == done["answer"]
        trace = client.get(f"/api/trace/{done['question_id']}").json()
        assert trace["bm25_hits"] and not trace["vector_hits"]
