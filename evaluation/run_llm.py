"""Выбор подрядчиков по одной закупке или по набору Q01–Q30."""
import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from app.pipeline import process_tender
from app.services.contract_selector import parse_selection
from app.services.llm_client import MODELS, available_models, read_key
from evaluation.data import archive, as_tender, read_rows
from evaluation.metrics import compare


def demo_q02(alias, context, key, attempts):
    content = """{"status":"matched","contracts":[
        {"id":1,"reason":"В школе выполнялся капитальный ремонт лифтов."},
        {"id":7,"reason":"В больнице ремонтировали лифтовое оборудование."}
    ]}"""
    return parse_selection(content, {c["id"] for c in context["contracts"]})


def run_case(session, row, alias, key):
    started = datetime.now(timezone.utc).isoformat()
    start = perf_counter()
    card = process_tender(session, as_tender(row), alias, key)
    seconds = perf_counter() - start
    model, provider = MODELS[alias]
    return {
        "run_id": uuid4().hex,
        "started_at": started,
        "case_id": row["tender_number"],
        "requested_model": model,
        "requested_provider": provider,
        "seconds": round(seconds, 6),
        "calls": len(card["attempts"]),
        **card,
    }


def score(result, expected):
    # Эталон используется только после завершения пайплайна.
    result["expected_ids"] = expected
    if "selected_ids" not in result:
        result["outcome"] = result["status"]
        return
    comparison = compare(result["selected_ids"], expected)
    if comparison["exact"]:
        result["outcome"] = "success"
    elif set(expected) - set(result["candidate_ids"]):
        result["outcome"] = "retrieval_error"
    elif comparison["missed"]:
        result["outcome"] = "missing_contract"
    else:
        result["outcome"] = "irrelevant_contract"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--models", action="store_true", help="Проверить список моделей курса")
    mode.add_argument("--demo", action="store_true", help="Q02 с готовым ответом без сети")
    mode.add_argument("--case", help="Код одной закупки, например Q02")
    mode.add_argument("--all", action="store_true", help="Все 30 закупок")
    parser.add_argument("--model", choices=[*MODELS, "all"], help="Модель или все три")
    args = parser.parse_args()
    if args.models:
        key = read_key()
        if not key:
            parser.error("Укажите DISPUTA_API_KEY в .env")
        try:
            models = available_models(key)
        except HTTPError as exc:
            parser.error(f"Disputa вернула HTTP {exc.code}")
        except (URLError, OSError, ValueError, KeyError, TypeError):
            parser.error("Не удалось прочитать список моделей Disputa")
        print("\n".join(sorted(models)))
        missing = {model for model, _ in MODELS.values()} - models
        if missing:
            parser.error("В списке отсутствуют " + ", ".join(sorted(missing)))
        return 0
    if args.demo and args.model:
        parser.error("В режиме --demo модель не выбирается")
    if not args.demo and not args.model:
        parser.error("Укажите --model micro, lite, oss или all")

    rows = read_rows("tenders.json")
    if not args.all:
        code = "Q02" if args.demo else args.case
        rows = [row for row in rows if row["tender_number"] == code]
        if not rows:
            parser.error("Неизвестный код закупки. Допустимы Q01–Q30")

    with archive(read_rows("contracts.json")) as session:
        if args.demo:
            card = process_tender(session, as_tender(rows[0]), None, None, selector=demo_q02)
            print(json.dumps({"demo": True, "case_id": "Q02", **card},
                             ensure_ascii=False, indent=2))
            return 0

        key = read_key()
        labels = {row["case_id"]: row["expected_ids"]
                  for row in read_rows("expected_results.json")}
        errors = False
        for row in rows:
            for alias in MODELS if args.model == "all" else [args.model]:
                result = run_case(session, row, alias, key)
                score(result, labels[result["case_id"]])
                print(json.dumps(result, ensure_ascii=False), flush=True)
                if result["status"] == "missing_api_key":
                    print("Укажите DISPUTA_API_KEY в .env или окружении.", file=sys.stderr)
                    return 2
                if "selected_ids" not in result:
                    errors = True
                    if result["attempts"][-1].get("http_status") in (401, 402, 403):
                        print("Проверьте доступ и баланс Disputa.", file=sys.stderr)
                        return 2
        return int(errors)


if __name__ == "__main__":
    sys.exit(main())
