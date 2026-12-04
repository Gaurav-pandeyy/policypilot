"""Cosine search over an in-process embedding matrix."""

import numpy as np

from app.ingest.indexer import Matrix


def vector_search(vectors: Matrix, query: Matrix, limit: int = 20) -> list[tuple[int, float]]:
    """Return positive cosine matches, ordered by decreasing similarity."""
    if not len(vectors):
        return []
    norms = np.linalg.norm(vectors, axis=1) * np.linalg.norm(query)
    scores = np.divide(vectors @ query, norms, out=np.zeros_like(norms), where=norms > 0)
    order = np.argsort(-scores, kind="stable")[:limit]
    return [(int(i), float(scores[i])) for i in order if scores[i] > 0]
