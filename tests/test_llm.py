"""Интеграция с локальной SQLite и имитацией API на уровне HTTP."""
import io
import json
from urllib.error import HTTPError

import pytest

from app.services import llm_client
from app.services.contract_selector import SelectionError, parse_selection
from evaluation.data import archive, read_rows
from evaluation.run_llm import main, run_case, score


def reply(content):
    result = {
        "id": "test-generation",
        "model": "test-model",
        "provider": "Disputa",
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 12, "cost": 0.0001},
    }
    return io.BytesIO(json.dumps(result).encode())


def answer(ids):
    return json.dumps({
        "status": "matched" if ids else "no_matches",
        "contracts": [{"id": cid, "reason": "Похожие работы"} for cid in ids],
    })


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Запрос к сети в тесте")
    monkeypatch.setattr(llm_client, "urlopen", unexpected)
    monkeypatch.setattr(llm_client, "sleep", lambda _: None)


@pytest.fixture
def session():
    with archive(read_rows("contracts.json")) as db:
        yield db


def test_all_models_and_cases(monkeypatch, capsys):
    requests = []

    def fake_http(request, timeout):
        assert request.full_url == llm_client.ENDPOINT
        assert request.get_header("Authorization") == "Bearer test-key"
        assert timeout == 30
        data = json.loads(request.data)
        context = json.loads(data["messages"][1]["content"])
        assert set(context) == {"tender", "contracts"}
        assert set(context["tender"]) == {"text", "region"}
        assert all(set(item) == {"id", "text"} for item in context["contracts"])
        assert "JSON" in data["messages"][0]["content"]
        assert data["temperature"] == 0 and data["max_tokens"] == 1024
        assert "provider" not in data
        requests.append(data["model"])
        # Заглушка возвращает всех кандидатов. Ответы должны повторить поиск из ЧК2.
        return reply(answer([item["id"] for item in context["contracts"]]))

    monkeypatch.setattr(llm_client, "urlopen", fake_http)
    monkeypatch.setenv("DISPUTA_API_KEY", "test-key")
    monkeypatch.setattr("sys.argv", ["run_llm", "--all", "--model", "all"])
    assert main() == 0
    output = capsys.readouterr().out
    assert "test-key" not in output
    rows = [json.loads(line) for line in output.splitlines()]
    assert len({row["run_id"] for row in rows}) == len(rows) == 90
    assert len(requests) == 75
    assert sum(row["calls"] == 0 for row in rows) == 15
    assert sum(row["outcome"] == "success" for row in rows) == 54
    assert sum(row["outcome"] == "retrieval_error" for row in rows) == 9
    for alias, (model, provider) in llm_client.MODELS.items():
        assert requests.count(model) == 25
        cases = [row for row in rows if row["requested_model"] == model]
        assert len({row["case_id"] for row in cases}) == 30
        card = next(row for row in cases if row["case_id"] == "Q02")
        assert [c["company_id"] for c in card["contractors"]] == [501, 507]


@pytest.mark.parametrize("first,code", [
    ("bad json", "invalid_response"),
    (TimeoutError(), "timeout"),
    (HTTPError("test", 429, "", {}, None), "api_error"),
    (HTTPError("test", 503, "", {}, None), "api_error"),
])
def test_retry_retains_both_attempts(session, monkeypatch, first, code):
    responses = iter([first, answer([1, 7])])

    def fake_http(request, timeout):
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return reply(item)

    monkeypatch.setattr(llm_client, "urlopen", fake_http)
    result = run_case(session, read_rows("tenders.json")[1], "micro", "test")
    score(result, [1, 7])
    assert result["outcome"] == "success"
    assert result["calls"] == 2
    failed, ok = result["attempts"]
    assert failed["status"] == code
    assert ok["usage"]["prompt_tokens"] == 40
    if isinstance(first, str):
        assert failed["usage"]["cost"] == 0.0001
    else:
        assert failed["usage"] is None


@pytest.mark.parametrize("content,error", [
    (answer([1, 1]), "invalid_response"),
    (answer([999]), "unknown_contract"),
    (answer([True]), "invalid_response"),
    ('{"status":"matched","contracts":[]}', "invalid_response"),
    ('{"status":"matched","contracts":[{"id":1,"reason":" "}]}', "missing_reason"),
])
def test_selection_errors(content, error):
    with pytest.raises(SelectionError, match=error):
        parse_selection(content, {1, 7})


def test_valid_but_incomplete_answer_not_retried(session, monkeypatch):
    monkeypatch.setattr(llm_client, "urlopen", lambda *a, **kw: reply(answer([7])))
    result = run_case(session, read_rows("tenders.json")[1], "lite", "test")
    score(result, [1, 7])
    assert result["outcome"] == "missing_contract"
    assert result["calls"] == 1


def test_no_key_and_empty_context(session):
    tender = read_rows("tenders.json")
    assert run_case(session, tender[1], "oss", "")["status"] == "missing_api_key"
    assert run_case(session, tender[23], "oss", "")["status"] == "no_matches"


def test_invalid_response_twice(session, monkeypatch):
    monkeypatch.setattr(llm_client, "urlopen", lambda *a, **kw: reply("bad json"))
    result = run_case(session, read_rows("tenders.json")[1], "micro", "test")
    assert result["status"] == "invalid_response"
    assert result["calls"] == 2
    assert "contractors" not in result


def test_auth_error_not_retried(session, monkeypatch):
    def unauthorized(*args, **kwargs):
        raise HTTPError("test", 401, "secret", {}, None)
    monkeypatch.setattr(llm_client, "urlopen", unauthorized)
    result = run_case(session, read_rows("tenders.json")[1], "micro", "test")
    assert result["status"] == "api_error"
    assert result["calls"] == 1
    assert "secret" not in json.dumps(result)
