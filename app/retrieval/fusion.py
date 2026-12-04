"""Reciprocal rank fusion for independently scored rankings."""

from collections import defaultdict


def fuse(*rankings: list[tuple[int, float]], k: int = 60) -> list[tuple[int, float]]:
    """Sum reciprocal rank contributions for each candidate."""
    scores: defaultdict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, (index, _) in enumerate(ranking, start=1):
            scores[index] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda hit: (-hit[1], hit[0]))
