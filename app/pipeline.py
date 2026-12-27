"""Карточка закупки. Назначаем исполнителей по победам из SQLite."""
from sqlalchemy import select

from app.db.models import TenderParticipation
from app.services.context_builder import build_context
from app.services.contract_selector import SelectionError
from app.services.llm_client import select_contracts


def contractors(session, selected):
    if not selected:
        return []
    ids = {item["id"] for item in selected}
    wins = select(TenderParticipation.tender_id, TenderParticipation.company_id).where(
        TenderParticipation.tender_id.in_(ids),
        TenderParticipation.is_winner.is_(True),
    ).order_by(TenderParticipation.company_id)
    winners = {cid: [] for cid in ids}
    for contract_id, company_id in session.execute(wins):
        winners[contract_id].append(company_id)

    by_company = {}
    for item in selected:
        if not winners[item["id"]]:
            raise SelectionError("missing_winner")
        for company_id in winners[item["id"]]:
            by_company.setdefault(company_id, []).append(item)
    return [{"company_id": cid, "contracts": items} for cid, items in by_company.items()]


def process_tender(session, tender, alias, key, *, selector=select_contracts):
    context = build_context(session, tender)
    result = {
        "tender": context["tender"],
        "candidate_ids": [item["id"] for item in context["contracts"]],
        "attempts": [],
    }
    try:
        selected = selector(alias, context, key, result["attempts"])
        result["contractors"] = contractors(session, selected)
        result["selected_ids"] = [item["id"] for item in selected]
        result["status"] = "matched" if selected else "no_matches"
    except SelectionError as exc:
        result["status"] = str(exc)
    return result
