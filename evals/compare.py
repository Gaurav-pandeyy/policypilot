"""Compare numeric eval metrics and list per-question regressions."""

import argparse
import json
from pathlib import Path

LOWER_IS_BETTER = {"false_refusal", "latency_ms", "cost_usd"}
QUESTION_METRICS = (
    "hit", "recall_at_k", "mrr", "faithfulness", "correctness",
    "correct_refusal", "false_refusal", "citation_validity",
)


def _question_value(row: dict, key: str) -> float | None:
    if key == "citation_validity":
        return row["valid_citations"] / row["citation_markers"] if row["citation_markers"] else None
    return row.get(key)


def compare(before: dict, after: dict) -> tuple[dict[str, float | None], dict[str, list[str]]]:
    """Calculate after-minus-before summary changes and degraded questions."""
    old_metrics, new_metrics = before["metrics"], after["metrics"]
    deltas = {}
    for key in old_metrics.keys() | new_metrics.keys():
        old, new = old_metrics.get(key), new_metrics.get(key)
        deltas[key] = new - old if isinstance(old, (int, float)) and isinstance(new, (int, float)) else None
    old_questions = {row["id"]: row for row in before["questions"]}
    regressions = {}
    for row in after["questions"]:
        old_row = old_questions.get(row["id"])
        if old_row is None:
            continue
        worse = []
        for key in QUESTION_METRICS:
            old, new = _question_value(old_row, key), _question_value(row, key)
            if old is not None and new is not None:
                delta = new - old
                if (key in LOWER_IS_BETTER and delta > 0) or (key not in LOWER_IS_BETTER and delta < 0):
                    worse.append(key)
        if worse:
            regressions[row["id"]] = worse
    return deltas, regressions


def main(argv: list[str] | None = None) -> int:
    """Print the comparison to stdout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args(argv)
    before = json.loads(args.before.read_text(encoding="utf-8"))
    after = json.loads(args.after.read_text(encoding="utf-8"))
    deltas, regressions = compare(before, after)
    for key, delta in sorted(deltas.items()):
        print(f"{key:25} {delta:+.6g}" if delta is not None else f"{key:25} n/a")
    print("\nRegressions")
    if not regressions:
        print("None")
    for question_id, keys in sorted(regressions.items()):
        print(f"{question_id}: {', '.join(keys)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
