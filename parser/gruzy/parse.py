"""Разбор текста заявки из чата: маршрут, кузов, тоннаж, объём, цена, телефон."""

import re
from dataclasses import dataclass, field

from .places import CITIES, COUNTRIES

LETTER = "a-zа-яёәғқңөұүһі'ʻ"


def _stem_regex(stem):
    whole = stem.endswith("!")
    stem = stem.rstrip("!")
    body = re.escape(stem)
    if not stem[0].isalpha():  # флаг-эмодзи
        return body
    left = rf"(?<![{LETTER}])"
    right = rf"(?![{LETTER}])" if whole else ""
    return left + body + right


def _build_index():
    items = []  # (regex, name, is_city)
    for city, (_, stems) in CITIES.items():
        for s in stems:
            items.append((re.compile(_stem_regex(s)), city, True))
    for country, stems in COUNTRIES.items():
        for s in stems:
            items.append((re.compile(_stem_regex(s)), country, False))
    return items


_INDEX = _build_index()

# Метки «откуда» и «куда» в тексте заявки.
FROM_LABEL = re.compile(
    rf"(?<![{LETTER}])(?:погруз\w*|загруз\w*|откуда|из|отправ\w*|yuklash\w*)(?![{LETTER}])", re.I)
TO_LABEL = re.compile(
    rf"(?<![{LETTER}])(?:выгруз\w*|разгруз\w*|куда|доставк\w*|в|во|до|на|tushirish\w*)(?![{LETTER}])", re.I)

BODY_TYPES = {
    "тент": [r"тент", r"шторн", r"tent", r"fura", r"фура"],
    "реф": [r"реф", r"рефрижератор", r"ref\b", r"холодильн", r"изотерм"],
    "борт": [r"борт", r"bort"],
    "трал": [r"трал", r"низкорам"],
    "площадка": [r"площадк", r"платформ"],
    "контейнер": [r"контейнер", r"конт\b", r"container"],
    "цистерна": [r"цистерн", r"бензовоз", r"наливн"],
    "самосвал": [r"самосвал"],
    "зерновоз": [r"зерновоз"],
    "автовоз": [r"автовоз"],
    "манипулятор": [r"манипулятор"],
}
_BODY = [(name, re.compile(rf"(?<![{LETTER}])(?:{'|'.join(p)})", re.I)) for name, p in BODY_TYPES.items()]

WEIGHT = re.compile(
    rf"(\d{{1,3}}(?:[.,]\d{{1,2}})?)\s*(?:-|до)?\s*(?:т|тн|тонн\w*|tn|ton\w*|tonna)(?![{LETTER}])", re.I)
VOLUME = re.compile(rf"(\d{{1,3}}(?:[.,]\d)?)\s*(?:м3|м³|куб\w*|m3|kub)(?![{LETTER}\d])", re.I)
PRICE = re.compile(
    r"(\d{1,3}(?:[ \u00a0.]\d{3})+|\d{3,9})\s*(₽|руб\w*|р\.|тг|тенге|₸|\$|usd|долл\w*|сум|сом|so'm|som)", re.I)
PHONE = re.compile(r"(?<!\d)(\+?\d[\d\s\-()]{8,18}\d)(?!\d)")
TRUCK_OFFER = re.compile(
    r"(свободн\w* (?:машин|авто|фур|тент|реф)|ищ(?:у|ем) груз|нужен груз|есть машин|машина свободна"
    r"|yuk kerak|бош машина|возьму груз|возьмем груз)", re.I)

PHONE_PREFIXES = ("7", "998", "996", "992", "375", "993", "994", "374", "995", "86", "90")


@dataclass
class Zayavka:
    text: str
    otkuda: str | None = None          # город или страна
    kuda: str | None = None
    mesta: list = field(default_factory=list)  # все найденные места по порядку
    kuzov: list = field(default_factory=list)
    ves: float | None = None           # тонн
    obem: float | None = None          # м³
    cena: str | None = None
    telefony: list = field(default_factory=list)
    eto_mashina: bool = False          # предложение машины, а не груза


def _find_places(text):
    low = text.lower()
    hits = []
    for rx, name, is_city in _INDEX:
        for m in rx.finditer(low):
            hits.append((m.start(), m.end(), name, is_city))
    # длинное совпадение важнее короткого внутри него («самарканд» против «самар»)
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    result, last_end = [], -1
    for h in hits:
        if h[0] >= last_end:
            result.append(h)
            last_end = h[1]
    return result


def _label_before(text, pos, rx):
    """Есть ли метка прямо перед местом (на той же строке, в пределах 25 знаков)."""
    start = max(0, pos - 25)
    chunk = text[start:pos]
    chunk = chunk.split("\n")[-1]
    m = None
    for m in rx.finditer(chunk):
        pass
    return m is not None and chunk[m.end():].strip(" :.-–—>→➡️⬇️🔽📍🏁🚩()") == ""


def _merge_country_city(places):
    """«🇺🇿 Ташкент» или «Алматы, Казахстан»: страну рядом с её городом убираем, оставляем город."""
    out = []
    for p in places:
        if out and _same_area(out[-1][2], p[2]):
            if p[3] and not out[-1][3]:
                out[-1] = p
            continue
        out.append(p)
    return out


def _route(text, places, metki=True):
    """Откуда и куда. Сначала по меткам, иначе первое место и следующее за ним другое."""
    places = _merge_country_city(places)
    otkuda = kuda = None
    for start, _, name, _ in places if metki else []:
        if otkuda is None and _label_before(text, start, FROM_LABEL):
            otkuda = name
        elif kuda is None and _label_before(text, start, TO_LABEL) and name != otkuda:
            kuda = name
    names = [p[2] for p in places]
    if otkuda is None:
        otkuda = next((n for n in names if n != kuda), None)
        if kuda is not None and otkuda is not None and names.index(otkuda) > names.index(kuda):
            otkuda = None  # «в Москву из …» без явного «откуда» не угадываем
    if kuda is None:
        for n in names:
            if n != otkuda and not _same_area(n, otkuda):
                kuda = n
                break
    return otkuda, kuda


def _same_area(a, b):
    """Город и его же страна рядом («Алматы, Казахстан») не считаем маршрутом."""
    if a in COUNTRIES and b in CITIES:
        return CITIES[b][0] == a
    if b in COUNTRIES and a in CITIES:
        return CITIES[a][0] == b
    return False


def _num(s):
    return float(s.replace(",", "."))


def _phones(text):
    out = []
    for m in PHONE.finditer(text):
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == 11 and digits.startswith("8"):
            digits = "7" + digits[1:]
        if 11 <= len(digits) <= 13 and digits.startswith(PHONE_PREFIXES):
            p = "+" + digits
            if p not in out:
                out.append(p)
    return out


def razobrat(text):
    """Разобрать одно сообщение из чата."""
    text = text or ""
    places = _find_places(text)
    z = Zayavka(text=text)
    z.mesta = [p[2] for p in places]
    z.eto_mashina = bool(TRUCK_OFFER.search(text))
    # у машин «в Алматы» значит «стоит в Алматы», поэтому метки не смотрим, только порядок
    z.otkuda, z.kuda = _route(text, places, metki=not z.eto_mashina)
    z.kuzov = [name for name, rx in _BODY if rx.search(text)]
    w = [_num(m.group(1)) for m in WEIGHT.finditer(text)]
    w = [x for x in w if 0 < x <= 120]
    z.ves = max(w) if w else None
    v = [_num(m.group(1)) for m in VOLUME.finditer(text)]
    z.obem = max(v) if v else None
    m = PRICE.search(text)
    if m:
        z.cena = f"{m.group(1).strip()} {m.group(2)}"
    z.telefony = _phones(text)
    return z
