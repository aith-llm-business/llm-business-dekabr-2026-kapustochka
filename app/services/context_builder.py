"""Предварительный отбор контрактов. Без запросов к LLM и изменения рейтинга."""
import re
from dataclasses import dataclass
from heapq import nsmallest

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Tender, TenderParticipation

# Для учебных данных берём только часть текста до контактного блока.
# Это не универсальное обезличивание произвольных документов.
_CONTACT = re.compile(
    r"\b(?:контакт\w*|для связи|ответственн\w*|фио|инн|телефон\w*|тел|почт[аы]|"
    r"e-?mail|telegram|телеграм\w*|тг|ооо|пао|оао|зао|ао|ип|гуп|муп|фгуп|"
    r"заказчик|исполнитель|поставщик|подрядчик|https?|www|t\.me)\b|"
    r"\S*@\S*|(?:\w+\.)+\w{2,}(?:/|\b)|(?:\+?\d[\s().-]*){7,}|[«„\"“]",
    re.I,
)
_NAME = re.compile(r"\b[А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z](?:[а-яёa-z]+|\.)){1,2}")
_REGION = re.compile(r"[А-Яа-яЁё -]+")


def clean(text: str | None) -> str:
    prefix = _CONTACT.split(text or "", 1)[0]
    prefix = _NAME.split(prefix, 1)[0]
    return " ".join(prefix.split()).strip(" .,;:–—-")


def subject(tender: Tender) -> str:
    parts = (clean(tender.title), clean(tender.description))
    return ". ".join(dict.fromkeys(part for part in parts if part))


# Разделяем действие и объект. Одного слова «ремонт» для совпадения мало.
_ACTIONS = {
    "repair": ("ремонт", "восстанов"),
    "install": ("установ", "монтаж", "замен", "устройств", "внедрен"),
    "supply": ("поставк", "закупк", "приобретен"),
    "service": ("обслужив", "сервис", "сопровожд", "поддержк"),
    "design": ("проектирован", "разработк"),
    "inspection": ("освидетельств", "проверк", "обследован", "диагностик"),
    "disposal": ("утилизац", "переработк"),
    "rental": ("аренд", "прокат"),
    "refill": ("заправк", "дозаправк"),
    "clean": ("уборк", "очистк", "чистк"),
    "transport": ("вывоз", "транспортиров", "перевозк", "доставк"),
}
_GENERIC = (
    "капитальн", "текущ", "техническ", "оказани", "выполнен", "проведен",
    "работ", "услуг", "объект", "оборудован", "учрежден", "организаци",
    "нужд", "здани", "территори", "административн", "комплексн", "муниципальн",
    "систем", "сооружен", "покрыти", "строени", "специальн",
)
_SKIP = {"для", "при", "без", "под", "над", "или", "его", "путем", "включая"}
_WORD = re.compile(r"[а-яёa-z]+", re.I)


@dataclass
class Terms:
    actions: set[str]
    objects: set[str]
    abbreviations: set[str]
    initials: set[str]
    qualifier: str | None


def terms(text: str) -> Terms:
    words = _WORD.findall(text)
    actions, objects, abbreviations = set(), set(), set()
    for index, word in enumerate(words):
        # Если предмет уже назван, место работ не должно само давать совпадение.
        if actions and (objects or abbreviations) and word.lower() in {"в", "на", "для"}:
            break
        if index and words[index - 1].lower() == "без":
            continue
        token = word.lower().replace("ё", "е")
        if len(token) < 3 or token in _SKIP:
            continue
        action = next((name for name, roots in _ACTIONS.items() if token.startswith(roots)), None)
        if action:
            actions.add(action)
        elif word.isupper() and len(word) <= 5:
            abbreviations.add(token)
        elif not token.startswith(_GENERIC):
            # Общий префикс объединяет формы «лифт», «лифтов», «лифтового».
            objects.add(token[:4])

    # Сопоставляем сокращение с первыми буквами подряд идущих слов.
    letters = "".join(w[0].lower() for w in words)
    initials = {letters[i:i+n] for n in (3, 4, 5) for i in range(len(letters)-n+1)}
    qualifier = re.search(r"\bкласс[а-я]*\s+([а-яa-z]|\d+)\b", text.lower())
    return Terms(actions, objects, abbreviations, initials, qualifier[1] if qualifier else None)


def similarity(query: Terms, candidate: Terms) -> float:
    if query.qualifier and query.qualifier != candidate.qualifier:
        return 0
    if query.actions and query.actions.isdisjoint(candidate.actions):
        return 0
    if not query.actions and "supply" in candidate.actions:
        return 0
    common = query.objects & candidate.objects
    short = (
        query.abbreviations & (candidate.abbreviations | candidate.initials)
        | candidate.abbreviations & query.initials
    )
    # Коэффициент Дайса для слов объекта. Расшифровка тоже даёт совпадение.
    overlap = 2 * len(common) / max(1, len(query.objects) + len(candidate.objects))
    return 1.0 if short else overlap


def build_context(session: Session, tender: Tender) -> dict:
    text = subject(tender)
    region = (tender.region or "").strip()
    if not _REGION.fullmatch(region) or _CONTACT.search(region) or (
        _NAME.search(region) and not region.startswith("Республика ")
    ):
        region = ""
    result = {"tender": {"text": text, "region": region}, "contracts": []}
    query = terms(text)
    if not region or not tender.publish_date or not (query.objects or query.abbreviations):
        return result

    # EXISTS оставляет одну строку даже при нескольких победителях.
    statement = select(Tender).where(
        Tender.id != tender.id,
        Tender.tender_number != tender.tender_number,
        Tender.region == region,
        Tender.publish_date < tender.publish_date,
        Tender.participations.any(TenderParticipation.is_winner.is_(True)),
    ).execution_options(yield_per=200)

    def ranked():
        for row in session.scalars(statement):
            description = subject(row)
            score = similarity(query, terms(description))
            if score > 0:
                yield -score, row.id, description

    result["contracts"] = [
        {"id": cid, "text": description}
        for _, cid, description in nsmallest(5, ranked())
    ]
    return result
