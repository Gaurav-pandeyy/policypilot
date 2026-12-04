"""Retrieval, answer, cost, and latency metrics."""

from statistics import mean

import numpy as np

from app.ingest.chunker import Chunk


def retrieval_metrics(chunks: list[Chunk], gold: set[tuple[str, int]]) -> dict:
    """Score the top-k ranking against unique gold document-page pairs."""
    if not gold:
        return {"hit": None, "recall_at_k": None, "mrr": None}
    observed = [(chunk.doc_name, chunk.page) for chunk in chunks]
    rank = next((i for i, source in enumerate(observed, 1) if source in gold), None)
    return {"hit": int(rank is not None), "recall_at_k": len(gold.intersection(observed)) / len(gold),
            "mrr": 1 / rank if rank else 0.0}


def summarize(rows: list[dict]) -> dict:
    """Aggregate metrics over their eligible questions."""
    def avg(key: str) -> float | None:
        values = [row[key] for row in rows if row[key] is not None]
        return mean(values) if values else None

    latency = [row["latency_ms"] for row in rows]
    valid = sum(row["valid_citations"] for row in rows)
    attempted = sum(row["citation_markers"] for row in rows)
    return {
        "hit_rate": avg("hit"),
        "recall_at_k": avg("recall_at_k"),
        "mrr": avg("mrr"),
        "faithfulness": avg("faithfulness"),
        "correctness": avg("correctness"),
        "citation_validity_rate": valid / attempted if attempted else None,
        "correct_refusal_rate": avg("correct_refusal"),
        "false_refusal_rate": avg("false_refusal"),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "judge_input_tokens": sum(row["judge_input_tokens"] for row in rows),
        "judge_output_tokens": sum(row["judge_output_tokens"] for row in rows),
        "p50_latency_ms": float(np.percentile(latency, 50)),
        "p95_latency_ms": float(np.percentile(latency, 95)),
        "cost_usd_per_query": avg("cost_usd"),
    }
