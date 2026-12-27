"""Экспорт измерений из runs.jsonl без обращения к API."""
import csv
import json
from pathlib import Path
from statistics import quantiles
from decimal import Decimal


def save(name, rows):
    with open(name, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    runs, calls, summary = [], [], []
    for line in Path("runs.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line, parse_float=Decimal)
        base = {key: row[key] for key in ("run_id", "case_id", "requested_model")}
        run = {**base, **{key: row[key] for key in (
            "started_at", "outcome", "status", "seconds", "calls", "candidate_ids", "expected_ids"
        )}, "selected_ids": row.get("selected_ids")}
        items = []
        for attempt in row["attempts"]:
            usage = attempt.get("usage") or {}
            details = usage.get("prompt_tokens_details") or {}
            item = {**base, **{k: attempt.get(k) for k in (
                "attempt", "provider", "model", "seconds", "status", "http_status", "id"
            )}, "input": usage.get("prompt_tokens"), "output": usage.get("completion_tokens"),
                "cached": details.get("cached_tokens"), "cost_usd": usage.get("cost")}
            items.append(item)
            calls.append(item)
        for key in ("input", "output", "cached", "cost_usd"):
            values = [item[key] for item in items]
            run[key] = sum(values) if None not in values else None
        run["total"] = None if None in (run["input"], run["output"]) else run["input"] + run["output"]
        run["known_cost_usd"] = sum(i["cost_usd"] for i in items if i["cost_usd"] is not None)
        runs.append(run)
    for model in sorted({r["requested_model"] for r in runs}):
        group = [r for r in runs if r["requested_model"] == model]
        solved = sum(r["outcome"] == "success" for r in group)
        known = sum(r["known_cost_usd"] for r in group)
        print(model, len(group), solved, known, sum(r["cost_usd"] is None for r in group))
        for key in ("seconds", "input", "output", "total"):
            values = [r[key] for r in group if r[key] is not None]
            q = quantiles(values, n=100, method="inclusive") if len(values)>1 else values*99
            summary.append({"model": model, "metric": key, "n": len(values),
                            "missing": len(group)-len(values),
                            **{f"p{i}": q[i-1] if q else None for i in (50,90,95)}})
    save("runs.csv", runs)
    save("calls.csv", calls)
    save("quantiles.csv", summary)


if __name__ == "__main__":
    main()
