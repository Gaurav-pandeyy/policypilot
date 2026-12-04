"""Rank keyword matches with BM25."""

import re

from rank_bm25 import BM25Plus


def terms(text: str) -> list[str]:
    """Normalize text into case-insensitive search terms."""
    return re.findall(r"\w+", text.casefold())


class KeywordIndex:
    """Index normalized passages and exclude passages without a matching term."""

    def __init__(self, passages: list[str]) -> None:
        tokenized = [terms(text) for text in passages]
        self.words = [set(tokens) for tokens in tokenized]
        self.model = BM25Plus(tokenized) if tokenized else None

    def search(self, query: str, limit: int = 20) -> list[tuple[int, float]]:
        """Return the matching passage offsets and their BM25 scores."""
        if self.model is None:
            return []
        query_terms = list(dict.fromkeys(terms(query)))
        scores = self.model.get_scores(query_terms)
        candidates = [(i, float(score)) for i, score in enumerate(scores)
                      if self.words[i].intersection(query_terms)]
        return sorted(candidates, key=lambda hit: -hit[1])[:limit]
