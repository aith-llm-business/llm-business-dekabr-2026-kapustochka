"""Сравнение готовой выдачи с разметкой без участия в поиске."""
from statistics import mean


def compare(actual, expected):
    if len(actual) > 5:
        raise ValueError("Для сравнения нужно не более пяти результатов")
    found, target = set(actual), set(expected)
    hits = len(found & target)
    return {
        "ids": actual,
        "missed": sorted(target - found),
        "extra": sorted(found - target),
        "hits": hits,
        "recall_at_5": hits / len(target) if target else None,
        "exact": found == target and len(actual) == len(found),
    }


def summarize(results):
    recalls = [r["recall_at_5"] for r in results if r["recall_at_5"] is not None]
    empty = [r for r in results if r["recall_at_5"] is None]
    count = sum(len(r["ids"]) for r in results)
    hits = sum(r["hits"] for r in results)
    return {
        "recall_at_5": mean(recalls) if recalls else None,
        "hits": hits,
        "returned": count,
        "precision_returned": hits / count if count else None,
        "correct_empty": sum(not r["ids"] for r in empty),
        "empty_cases": len(empty),
        "exact": sum(r["exact"] for r in results),
        "cases": len(results),
    }
