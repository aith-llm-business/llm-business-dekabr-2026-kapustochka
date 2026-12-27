"""Disputa Chat Completions. Одна отправка соответствует одной попытке."""
import json
import os
from http.client import HTTPException
from pathlib import Path
from time import perf_counter, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.services.contract_selector import PROMPT, SelectionError, parse_selection

ENDPOINT = "https://disputa.ru/api/llm/v1/chat/completions"
MODELS = {
    "micro": ("amazon/nova-micro-v1", "disputa"),
    "lite": ("amazon/nova-lite-v1", "disputa"),
    "oss": ("openai/gpt-oss-20b", "disputa"),
}


def read_key():
    key = os.getenv("DISPUTA_API_KEY", "").strip()
    path = Path(__file__).resolve().parents[2] / ".env"
    if not key and path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "DISPUTA_API_KEY":
                key = value.strip().strip("'\"")
                break
    return key


def request_body(alias, context):
    model, _ = MODELS[alias]
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
        "temperature": 0,
        "max_tokens": 1024,
        "stream": False,
    }
    return body


def available_models(key):
    request = Request("https://disputa.ru/api/llm/v1/models",
                      headers={"Authorization": f"Bearer {key}"})
    with urlopen(request, timeout=30) as response:
        return {entry["id"] for entry in json.load(response)["data"]}


def post(body, key):
    request = Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def select_contracts(alias, context, key, attempts):
    allowed = {item["id"] for item in context["contracts"]}
    if not allowed:
        return []
    if not key:
        raise SelectionError("missing_api_key")

    body = request_body(alias, context)
    for number in (1, 2):
        attempt = {"attempt": number, "usage": None}
        attempts.append(attempt)
        start = perf_counter()
        try:
            response = post(body, key)
            if not isinstance(response, dict):
                raise SelectionError("invalid_response")
            for field in ("id", "model", "provider", "usage"):
                attempt[field] = response.get(field)
            if response.get("error"):
                attempt["http_status"] = response["error"].get("code")
                raise SelectionError("api_error")
            choice = response["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise SelectionError("invalid_response")
            selected = parse_selection(choice["message"]["content"], allowed)
            attempt["status"] = "ok"
            return selected
        except HTTPError as exc:
            attempt["http_status"] = exc.code
            attempt["status"] = "api_error"
            exc.close()
        except (URLError, OSError, HTTPException) as exc:
            cause = getattr(exc, "reason", exc)
            attempt["status"] = "timeout" if isinstance(cause, TimeoutError) else "api_error"
        except SelectionError as exc:
            attempt["status"] = str(exc)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            attempt["status"] = "invalid_response"
        finally:
            attempt["seconds"] = round(perf_counter() - start, 6)

        code = attempt.get("http_status")
        permanent = isinstance(code, int) and 400 <= code < 500 and code != 429
        if permanent or attempt["status"] == "unknown_contract" or number == 2:
            raise SelectionError(attempt["status"])
        sleep(60 if code == 429 else 1)
