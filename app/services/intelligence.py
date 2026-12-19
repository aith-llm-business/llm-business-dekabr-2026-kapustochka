"""Исходный поиск w311-qt/gov-parse, 396a92e. Оставлена только часть для сравнения."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.db.models import Tender

# Минимальное число токенов в заголовке для keyword-матча
_MIN_TOKEN_LEN = 4
# При совпадении по категории считаем «достаточным», если >=2 похожих тендеров
_MIN_CATEGORY_RESULTS = 2


def _title_tokens(title: str) -> set[str]:
    """Возвращает значимые токены заголовка (длина >= _MIN_TOKEN_LEN)."""
    return {t for t in re.split(r"\W+", title.lower()) if len(t) >= _MIN_TOKEN_LEN}


# ---------------------------------------------------------------------------
# find_similar_tenders
# ---------------------------------------------------------------------------

def find_similar_tenders(session: Session, tender: Tender, limit: int = 200) -> list[Tender]:
    """
    Возвращает тендеры, похожие на target (id != tender.id).

    Стратегии (применяются последовательно, результаты объединяются в сет):
    1) Точное совпадение category.
    2) Частичное совпадение category (LIKE '%root%', где root = первый «/»-сегмент).
    3) Keyword-fallback: пересечение значимых токенов заголовка.
    Если суммарно >= _MIN_CATEGORY_RESULTS — возвращаем, иначе продолжаем.
    """
    base_q = session.query(Tender).filter(Tender.id != tender.id)
    found: dict[int, Tender] = {}

    # Шаг 1: точное совпадение категории
    if tender.category:
        for t in base_q.filter(Tender.category == tender.category).limit(limit).all():
            found[t.id] = t
        if len(found) >= _MIN_CATEGORY_RESULTS:
            return list(found.values())[:limit]

        # Шаг 2: расширенное совпадение — корень категории (до первого '/').
        # Ищем тендеры, у которых category содержит наш корень (или наоборот).
        root = tender.category.split("/")[0].strip()
        if root:
            for t in (
                base_q
                .filter(Tender.category.like(f"{root}%"))  # начинается с root
                .limit(limit)
                .all()
            ):
                found[t.id] = t
            if len(found) >= _MIN_CATEGORY_RESULTS:
                return list(found.values())[:limit]

    # Шаг 3: keyword-fallback — загружаем кандидатов и фильтруем в Python
    tokens = _title_tokens(tender.title)
    if tokens:
        for t in base_q.limit(limit * 5).all():
            if t.id not in found and _title_tokens(t.title) & tokens:
                found[t.id] = t

    return list(found.values())[:limit]
