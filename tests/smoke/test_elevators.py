from app.services.context_builder import build_context
from evaluation.data import archive, as_tender, read_rows


def test_context_for_elevator_repair():
    tender = as_tender(next(t for t in read_rows("tenders.json") if t["tender_number"] == "Q02"))
    with archive(read_rows("contracts.json")) as session:
        assert build_context(session, tender) == {
            "tender": {"text": "Ремонт лифтов в многоквартирных домах", "region": "Москва"},
            "contracts": [
                {"id": 1, "text": "Капитальный ремонт лифтов в школе"},
                {"id": 7, "text": "Ремонт лифтового оборудования больницы"},
            ],
        }
