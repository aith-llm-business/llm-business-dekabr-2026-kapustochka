import json

import pytest

from app.services.context_builder import build_context, clean
from evaluation.data import archive, as_tender, read_rows

HISTORY = {c["id"]: c for c in read_rows("contracts.json")}
QUERIES = {q["tender_number"]: q for q in read_rows("tenders.json")}


def search(rows, query="Q01", **changes):
    with archive(rows) as session:
        return build_context(session, as_tender(QUERIES[query] | changes))["contracts"]


def test_empty_history():
    assert search([]) == []


@pytest.mark.parametrize("changes", [
    {"region": None}, {"publish_date": None}, {"title": "Ремонт объекта"},
    {"title": "Капитальный ремонт"}, {"title": "Контакт Иванов Иван Иванович"},
])
def test_incomplete_request(changes):
    assert search([HISTORY[3]], **changes) == []


@pytest.mark.parametrize("changes", [
    {"id": 1001}, {"tender_number": "Q01"}, {"region": None},
    {"region": "Московская область"}, {"publish_date": None},
    {"publish_date": "2026-12-01"}, {"publish_date": "2026-12-02"},
    {"participations": []}, {"participations": [{"company_id": 1, "is_winner": False}]},
])
def test_exclude_ineligible_even_with_exact_title(changes):
    row = HISTORY[3] | {"title": QUERIES["Q01"]["title"]} | changes
    assert search([row]) == []


def test_two_winners_and_missing_dates():
    assert HISTORY[26]["publish_date"] is None
    assert len(HISTORY[29]["participations"]) == 2
    rows = [HISTORY[i] for i in [24, 25, 26, 29]]
    assert [r["id"] for r in search(rows)] == [29]


def test_top_five_stable_on_ties():
    rows = [HISTORY[3]] + [HISTORY[3] | {"id": i, "tender_number": str(i)}
                           for i in range(201, 207)]
    for ordered in [rows, rows[::-1]]:
        assert [r["id"] for r in search(ordered)] == [3, 201, 202, 203, 204]


def test_relevant_row_after_first_200():
    # SQLite читает строки по первичному ключу. Нужной записи даём больший ID.
    rows = [HISTORY[1] | {"id": i, "tender_number": str(i)} for i in range(1, 202)]
    rows.append(HISTORY[3] | {"id": 202})
    assert [r["id"] for r in search(rows)] == [202]


@pytest.mark.parametrize("suffix", [
    "Контакт Иванов Иван Иванович, test@example.org, +7 (000) 000-00-00, ИНН 0000000000, ООО „Пример“",
    "Иванов Иван Иванович", "test@example.org", "+7 (000) 000-00-00",
    "ИНН 0000000000", "ООО «Пример»", "Telegram ID 123456", "@test_user", "https://example.org",
])
def test_clean_contact_suffix(suffix):
    assert clean("Замена окон. " + suffix) == "Замена окон"


def test_subject_in_description_and_no_contacts():
    row = HISTORY[20] | {"description": "Контакт Иванов Иван Иванович, test@example.org, "
                         "+7 (000) 000-00-00, ИНН 0000000000, ООО „Пример“"}
    with archive([row]) as session:
        result = build_context(session, as_tender(QUERIES["Q28"]))
    assert result["tender"]["text"] == "Выполнение работ. Замена пластиковых окон в учебном корпусе"
    assert result["contracts"] == [{"id": 20, "text": row["title"]}]
    assert "example.org" not in json.dumps(result)


def test_different_industry_not_in_archive():
    request = "Ремонт турбин"
    rows = [HISTORY[1] | {"title": "Ремонт турбин электростанции"},
            HISTORY[2] | {"title": "Поставка турбин без ремонта"}]
    assert [r["id"] for r in search(rows, title=request)] == [1]


def test_all_contexts_follow_contract():
    with archive(HISTORY.values()) as session:
        for query in QUERIES.values():
            context = build_context(session, as_tender(query))
            assert set(context) == {"tender", "contracts"}
            assert set(context["tender"]) == {"text", "region"}
            ids = [row["id"] for row in context["contracts"]]
            assert len(ids) == len(set(ids)) <= 5
            for row in context["contracts"]:
                assert set(row) == {"id", "text"} and row["text"]
                source = HISTORY[row["id"]]
                assert source["region"] == query["region"]
                assert source["publish_date"] and source["publish_date"] < query["publish_date"]
                assert any(p["is_winner"] for p in source["participations"])
