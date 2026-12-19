import json
from pathlib import Path

import pytest

from evaluation.data import read_rows
from evaluation.evaluate import run
from evaluation.metrics import compare, summarize


def test_partial_hits_duplicates_and_empty_targets():
    with pytest.raises(ValueError):
        compare([1, 2, 3, 4, 5, 6], [6])
    partial = compare([3, 5, 28, 1], [3, 5, 28, 29])
    assert partial["missed"] == [29] and partial["extra"] == [1]
    assert partial["recall_at_5"] == 0.75
    repeated = compare([1, 1], [1])
    assert repeated["hits"] == 1 and not repeated["exact"]
    assert compare([2, 1], [1, 2])["exact"]
    summary = summarize([partial, compare([], [1]), compare([], []), compare([1], [])])
    assert summary["recall_at_5"] == 0.375
    assert summary["precision_returned"] == 3 / 5
    assert summary["correct_empty"] == 1 and summary["empty_cases"] == 2
    assert summarize([compare([], [])])["precision_returned"] is None


def test_labels_match_archive():
    queries = {t["id"]: t for t in read_rows("tenders.json")}
    history = {c["id"]: c for c in read_rows("contracts.json")}
    labels = read_rows("expected_results.json")
    assert len(history) == 120 and len(labels) == len(queries) == 30
    assert sum(not row["expected_ids"] for row in labels) == 5
    for label in labels:
        request = queries[label["tender_id"]]
        ids = label["expected_ids"]
        assert len(ids) == len(set(ids)) <= 5
        for cid in ids:
            row = history[cid]
            assert row["region"] == request["region"]
            assert row["publish_date"] and row["publish_date"] < request["publish_date"]
            assert any(p["is_winner"] for p in row["participations"])


def test_saved_report_reproducible():
    path = Path(__file__).resolve().parents[1] / "evaluation" / "results.json"
    assert run() == json.loads(path.read_text(encoding="utf-8"))
