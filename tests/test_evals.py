import json
from pathlib import Path

from app.ingest.chunker import Chunk
from evals.compare import compare
from evals.gate import main as gate
from evals.metrics import retrieval_metrics
from evals.run import main as run

FIXTURES = Path(__file__).with_name("fixtures")


def test_retrieval_deduplicates_correct_pages():
    chunks = [Chunk("a", "a", 1, "", "x"), Chunk("b", "b", 1, "", "y"),
              Chunk("c", "b", 1, "", "z")]
    assert retrieval_metrics(chunks, {("b", 1), ("b", 2)}) == {
        "hit": 1, "recall_at_k": 0.5, "mrr": 0.5,
    }


def test_offline_cli_compare_and_gate(tmp_path):
    result = tmp_path / "result.json"
    args = ["--testset", str(FIXTURES / "testset.jsonl"), "--docs", str(FIXTURES),
            "--out", str(result), "--fake"]
    assert run(args) == 0
    assert gate(["--results", str(result)]) == 0
    before = json.loads(result.read_text(encoding="utf-8"))
    assert before["metrics"]["citation_validity_rate"] == 1
    assert before["metrics"]["correct_refusal_rate"] == 1
    assert run([*args, "--mode", "bm25", "--top-k", "1"]) == 0
    after = json.loads(result.read_text(encoding="utf-8"))
    deltas, regressions = compare(before, after)
    assert deltas["recall_at_k"] < 0
    assert "cross" in regressions
    assert gate(["--results", str(result), "--min-recall", "1"]) == 1
