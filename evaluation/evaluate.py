"""Запуск сравнения и просмотр одного контекста без эталонов."""
import argparse
import json
from pathlib import Path

from app.services.context_builder import build_context
from app.services.intelligence import find_similar_tenders
from evaluation.data import archive, as_tender, read_rows
from evaluation.metrics import compare, summarize


def run():
    history = sorted(read_rows("contracts.json"), key=lambda r: r["id"])
    requests = read_rows("tenders.json")
    predictions = {}
    with archive(history) as session:
        for row in requests:
            tender = as_tender(row)
            before = find_similar_tenders(session, tender)[:5]
            after = build_context(session, tender)["contracts"]
            predictions[tender.id] = {
                "baseline": [c.id for c in before],
                "context": [c["id"] for c in after],
            }

    # Поиск уже завершён. Разметка нужна только для подсчёта метрик.
    labels = read_rows("expected_results.json")
    ids = {row["id"]: row["tender_number"] for row in requests}
    if (len(ids) != len(requests) or len(labels) != len(ids)
            or {r["tender_id"]: r["case_id"] for r in labels} != ids):
        raise ValueError("Разметка и список закупок не совпадают")

    cases = []
    for label in labels:
        target = label["expected_ids"]
        case = {"case_id": label["case_id"], "expected_ids": target}
        for name, actual in predictions[label["tender_id"]].items():
            case[name] = compare(actual, target)
        cases.append(case)
    summary = {k: summarize([c[k] for c in cases]) for k in ("baseline", "context")}
    return {"summary": summary, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--case", help="Показать контекст одной закупки, например Q02")
    mode.add_argument("--save", action="store_true", help="Обновить evaluation/results.json")
    args = parser.parse_args()
    if args.case:
        request = next((q for q in read_rows("tenders.json")
                        if q["tender_number"] == args.case), None)
        if request is None:
            parser.error("Нет такой закупки в tenders.json")
        with archive(read_rows("contracts.json")) as session:
            result = build_context(session, as_tender(request))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    report = run()
    if args.save:
        Path(__file__).with_name("results.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
