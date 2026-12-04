"""Hybrid retrieval and in-memory question traces."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import isfinite
from time import perf_counter
from typing import Literal

from app.api.errors import APIError
from app.ingest.chunker import Chunk
from app.ingest.indexer import Embedder, Index
from app.retrieval.fusion import fuse
from app.retrieval.vector import vector_search
from app.sessions import SessionStore

Mode = Literal["vector", "bm25", "hybrid", "hybrid_rerank"]
Rewriter = Callable[[str, list[tuple[str, str]]], str]
Reranker = Callable[[str, list[str]], list[float]]


@dataclass(frozen=True)
class Retrieval:
    """Ranked source passages and the stages that produced them."""

    chunks: list[Chunk]
    scores: list[float]
    best_score: float
    trace: dict


def retrieve(
    index: Index,
    embedder: Embedder,
    question: str,
    *,
    top_k: int = 6,
    mode: Mode = "hybrid",
    reranker: Reranker | None = None,
    history: list[tuple[str, str]] | None = None,
    rewrite: Rewriter | None = None,
) -> Retrieval:
    """Rewrite follow-ups, rank candidates, and record stage timings."""
    latency: dict[str, float] = {}

    def timed(stage, fn):
        start = perf_counter()
        try:
            return fn()
        finally:
            latency[stage] = round((perf_counter() - start) * 1000, 3)

    query = question
    if history and rewrite:
        query = timed("rewrite", lambda: rewrite(question, history)) or question

    def keyword():
        return timed("bm25", lambda: index.keyword.search(query))

    def vector():
        return timed("vector", lambda: vector_search(index.vectors, embedder.query(query)))

    bm25_hits, vector_hits = [], []
    if index.chunks:
        if mode == "vector":
            vector_hits = vector()
        elif mode == "bm25":
            bm25_hits = keyword()
        else:
            with ThreadPoolExecutor(max_workers=2) as pool:
                keyword_future = pool.submit(keyword)
                vector_future = pool.submit(vector)
                bm25_hits, vector_hits = keyword_future.result(), vector_future.result()
    fused = timed("fusion", lambda: fuse(bm25_hits, vector_hits))
    ranked = {"vector": vector_hits, "bm25": bm25_hits}.get(mode, fused)
    best = ranked[0][1] if ranked else 0.0
    reranked = []
    if mode == "hybrid_rerank" and reranker and fused:
        candidates = fused[:max(20, top_k)]
        try:
            scores = timed("rerank", lambda: reranker(
                query, [index.chunks[i].index_text for i, _ in candidates]
            ))
            if len(scores) == len(candidates) and all(map(isfinite, scores)):
                reranked = sorted(zip((i for i, _ in candidates), scores), key=lambda hit: -hit[1])
                ranked = reranked + fused[len(candidates):]
        except Exception:  # noqa: BLE001 - the optional model may fail to load or infer
            reranked = []
    final = ranked[:top_k]

    def rows(hits: list[tuple[int, float]]) -> list[dict]:
        return [
            {"chunk_id": chunk.chunk_id, "doc_name": chunk.doc_name, "page": chunk.page,
             "section_path": chunk.section_path, "score": score}
            for (i, score) in hits for chunk in [index.chunks[i]]
        ]

    return Retrieval(
        [index.chunks[i] for i, _ in final], [score for _, score in final], best,
        {"rewritten_query": query, "bm25_hits": rows(bm25_hits), "vector_hits": rows(vector_hits),
         "fused": rows(fused), "reranked": rows(reranked), "final_chunks": rows(final),
         "prompt_tokens": 0, "latency_ms": latency},
    )


class Conversations:
    """Hold only live sessions' follow-up context and debug traces."""

    def __init__(self, sessions: SessionStore) -> None:
        self.sessions = sessions
        self._history: dict[str, list[tuple[str, str]]] = {}
        self._traces: dict[str, dict[str, dict]] = {}
        sessions.on_delete.append(self.clear)

    def clear(self, sid: str) -> None:
        """Remove the conversation and retrieval traces."""
        with self.sessions.lock:
            self._history.pop(sid, None)
            self._traces.pop(sid, None)

    def history(self, sid: str) -> list[tuple[str, str]]:
        """Return a snapshot of recent completed exchanges."""
        with self.sessions.lock:
            return self._history.get(sid, []).copy()

    def record(self, sid: str, question_id: str, trace: dict,
               exchange: tuple[str, str] | None = None) -> None:
        """Store a trace and optionally a completed exchange for a live session."""
        with self.sessions.lock:
            if self.sessions.get(sid) is None:
                return
            self._traces.setdefault(sid, {})[question_id] = trace
            if exchange is not None:
                self._history[sid] = [*self._history.get(sid, [])[-5:], exchange]

    def trace(self, sid: str, question_id: str) -> dict:
        """Return one question's trace within the active session."""
        with self.sessions.lock:
            trace = self._traces.get(sid, {}).get(question_id)
            if trace is None or self.sessions.get(sid) is None:
                raise APIError(404, "trace_missing", "This answer trace is no longer available.")
            return trace
