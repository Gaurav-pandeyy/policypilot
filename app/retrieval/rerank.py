"""Optional CPU cross-encoder reranking."""

from threading import Lock

RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


class FastReranker:
    """Lazily load a small cross-encoder and score retrieved passages."""

    def __init__(self) -> None:
        self._model = None
        self._lock = Lock()

    def __call__(self, query: str, passages: list[str]) -> list[float]:
        """Return reranking scores in passage order."""
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        with self._lock:
            if self._model is None:
                self._model = TextCrossEncoder(model_name=RERANKER_MODEL, threads=2)
            return [float(score) for score in self._model.rerank(query, passages)]
