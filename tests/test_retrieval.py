import pytest

from app.ingest.chunker import Chunk
from app.ingest.indexer import FakeEmbedder, Index
from app.retrieval.fusion import fuse
from app.retrieval.pipeline import retrieve


def fixture_index():
    chunks = [
        Chunk("access", "Guide", 1, "Access", "Access controls require a security key."),
        Chunk("retention", "Guide", 2, "Retention", "Audit logs are retained for 90 days."),
    ]
    embedder = FakeEmbedder()
    return Index(chunks, embedder.passages([c.index_text for c in chunks])), embedder


def test_reciprocal_rank_fusion():
    hits = fuse([(1, 100), (2, 1)], [(2, 0.9), (3, 0.7)])
    assert [i for i, _ in hits] == [2, 1, 3]
    assert hits[0][1] == pytest.approx(1 / 61 + 1 / 62)


def test_rewrite_only_for_followups_and_trace():
    index, embedder = fixture_index()
    calls = []

    def rewrite(question, history):
        calls.append((question, history))
        return "audit log retention 90 days"

    assert retrieve(index, embedder, "security key", rewrite=rewrite).chunks[0].chunk_id == "access"
    assert not calls
    result = retrieve(index, embedder, "How long?", history=[("Previous?", "Audit logs.")],
                      rewrite=rewrite, top_k=1)
    assert len(calls) == 1 and len(result.chunks) == 1
    assert result.chunks[0].chunk_id == "retention"
    assert result.best_score > 0.025
    assert result.trace["rewritten_query"] == "audit log retention 90 days"
    assert result.trace["bm25_hits"] and result.trace["vector_hits"] and result.trace["fused"]
    assert set(result.trace["latency_ms"]) >= {"rewrite", "bm25", "vector", "fusion"}


def test_reranking_and_fallback():
    index, embedder = fixture_index()
    question = "access logs"
    fused = retrieve(index, embedder, question)
    reranked = retrieve(index, embedder, question, mode="hybrid_rerank",
                        reranker=lambda q, passages: list(range(len(passages))))
    assert reranked.chunks == fused.chunks[::-1]

    def failed(*args):
        raise RuntimeError

    fallback = retrieve(index, embedder, question, mode="hybrid_rerank", reranker=failed)
    assert fallback.chunks == fused.chunks
    assert fallback.best_score == fused.best_score
