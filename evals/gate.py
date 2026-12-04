"""Fail CI when recall or faithfulness falls below a configured threshold."""

import argparse
import json
from math import isfinite
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Apply thresholds to a saved evaluation report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--min-recall", type=float, default=0.8)
    parser.add_argument("--min-faithfulness", type=float, default=0.85)
    args = parser.parse_args(argv)
    metrics = json.loads(args.results.read_text(encoding="utf-8"))["metrics"]
    failed = False
    for metric, threshold in [("recall_at_k", args.min_recall),
                              ("faithfulness", args.min_faithfulness)]:
        value = metrics.get(metric)
        passed = (
            isinstance(value, (int, float)) and isfinite(value) and 0 <= threshold <= value <= 1
        )
        failed |= not passed
        print(f"{metric}: {value} (minimum {threshold}) {'PASS' if passed else 'FAIL'}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
