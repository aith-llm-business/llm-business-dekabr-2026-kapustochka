"""Загрузка примеров в одноразовую SQLite. Эталоны здесь не нужны."""
import json
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import Company, Tender, TenderParticipation
from app.services.categorize import classify

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "checkpoint_2"


def read_rows(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def as_tender(row):
    fields = {k: v for k, v in row.items() if k != "participations"}
    if fields.get("publish_date"):
        fields["publish_date"] = datetime.fromisoformat(fields["publish_date"])
    fields["category"] = classify(row["title"], row.get("description"))
    return Tender(**fields)


@contextmanager
def archive(rows):
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            companies = {}
            for row in rows:
                tender = as_tender(row)
                for entry in row["participations"]:
                    cid = entry["company_id"]
                    if cid not in companies:
                        companies[cid] = Company(id=cid, name=f"Company {cid}")
                    tender.participations.append(TenderParticipation(
                        company=companies[cid], is_winner=entry["is_winner"]
                    ))
                session.add(tender)
            session.flush()
            yield session
    finally:
        engine.dispose()
