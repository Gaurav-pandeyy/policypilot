"""CPU embeddings and durable session index snapshots."""

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from app.ingest.chunker import Chunk
from app.retrieval.bm25 import KeywordIndex, terms

Matrix = NDArray[np.float32]
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


class Embedder(Protocol):
    """Encode indexed passages and retrieval queries."""

    def passages(self, texts: list[str]) -> Matrix:
        """Return one vector per passage."""

    def query(self, text: str) -> Matrix:
        """Return one query vector."""


class FastEmbedder:
    """Lazily load the CPU encoder and encode passages in batches."""

    def __init__(self, model_path: Path | None = None, *, low_memory: bool = False) -> None:
        self._model = None
        self._lock = Lock()
        self._model_path = model_path
        self._low_memory = low_memory

    @property
    def model(self):
        """Return a shared encoder, constructing it on first use."""
        from fastembed import TextEmbedding

        with self._lock:
            if self._model is None:
                self._model = TextEmbedding(
                    model_name=EMBEDDING_MODEL, threads=1 if self._low_memory else 2,
                    enable_cpu_mem_arena=not self._low_memory,
                    local_files_only=os.getenv("FASTEMBED_LOCAL_FILES_ONLY", "").lower() == "true",
                    specific_model_path=self._model_path,
                )
            return self._model

    def passages(self, texts: list[str]) -> Matrix:
        """Embed passage batches on CPU."""
        batch_size = 2 if self._low_memory else 16
        return np.asarray(list(self.model.passage_embed(texts, batch_size=batch_size)), dtype=np.float32)

    def query(self, text: str) -> Matrix:
        """Embed a search query."""
        return np.asarray(next(iter(self.model.query_embed(text))), dtype=np.float32)


class FakeEmbedder:
    """Deterministic lexical vectors for offline tests and fixture evaluation."""

    def query(self, text: str) -> Matrix:
        """Hash normalized terms into a fixed-size count vector."""
        vector = np.zeros(1024, dtype=np.float32)
        for term in terms(text):
            digest = hashlib.blake2s(term.encode(), digest_size=4).digest()
            vector[int.from_bytes(digest, "big") % vector.size] += 1
        return vector

    def passages(self, texts: list[str]) -> Matrix:
        """Build one fixture vector per passage."""
        return np.stack([self.query(text) for text in texts])


@dataclass(frozen=True)
class Index:
    """A snapshot of chunks and corresponding embedding rows."""

    chunks: list[Chunk]
    vectors: Matrix

    @cached_property
    def keyword(self) -> KeywordIndex:
        """Build the keyword index on the first query of this snapshot."""
        return KeywordIndex([chunk.index_text for chunk in self.chunks])

    def without(self, doc_id: str) -> "Index":
        """Return a snapshot without one document's chunks."""
        kept = [i for i, chunk in enumerate(self.chunks) if chunk.doc_id != doc_id]
        return Index([self.chunks[i] for i in kept], self.vectors[kept])

    def extend(self, chunks: list[Chunk], vectors: Matrix) -> "Index":
        """Append a validated set of chunks and matching rows."""
        if vectors.ndim != 2 or len(chunks) != len(vectors) or not np.isfinite(vectors).all():
            raise ValueError("Invalid passage embeddings.")
        rows = np.concatenate((self.vectors, vectors)) if self.chunks else vectors
        return Index(self.chunks + chunks, rows)

    @classmethod
    def load(cls, path: Path) -> "Index":
        """Load a snapshot from a session directory."""
        chunks_path = path / "chunks.jsonl"
        if not chunks_path.exists():
            return cls([], np.empty((0, 0), dtype=np.float32))
        with chunks_path.open(encoding="utf-8") as source:
            chunks = [Chunk(**json.loads(line)) for line in source]
        vectors = np.load(path / "embeddings.npy", allow_pickle=False)
        if vectors.ndim != 2 or len(chunks) != len(vectors):
            raise ValueError("Index rows and chunks differ.")
        return cls(chunks, vectors)

    def save(self, path: Path) -> None:
        """Write both index files to a staging directory."""
        with (path / "chunks.jsonl").open("w", encoding="utf-8") as target:
            for chunk in self.chunks:
                target.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")
        np.save(path / "embeddings.npy", self.vectors, allow_pickle=False)
