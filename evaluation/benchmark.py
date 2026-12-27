"""По одному последовательному потоку на модель, до трёх запросов одновременно."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path

from evaluation.run_llm import MODELS, archive, read_rows, read_key, run_case, score


def main():
    key = read_key()
    if not key:
        raise SystemExit("Нужен DISPUTA_API_KEY")
    rows = read_rows("tenders.json")
    labels = {r["case_id"]: r["expected_ids"] for r in read_rows("expected_results.json")}
    lock = Lock()
    with Path("runs.jsonl").open("x", encoding="utf-8") as log:
        def worker(alias):
            with archive(read_rows("contracts.json")) as db:
                for row in rows:
                    result = run_case(db, row, alias, key)
                    score(result, labels[result["case_id"]])
                    with lock:
                        print(json.dumps(result, ensure_ascii=False), file=log, flush=True)
                    if any(a.get("http_status") in (401, 402, 403) for a in result["attempts"]):
                        raise RuntimeError("Проверьте доступ и лимит")
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(worker, MODELS))


if __name__ == "__main__":
    main()
