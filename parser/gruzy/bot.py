"""Бот: карточки грузов и ответы на сообщения («Алматы Москва тент», «машина …», «следить …»)."""

import html
import re
from datetime import datetime

from .baza import SLEDIT_DNEY
from .filtry import podhodit
from .parse import razobrat

POKAZAT = 10     # сколько карточек показывать на поиск
ZA_DNEY = 3      # за сколько дней искать

POMOSHCH = """Напишите маршрут, и я покажу свежие заявки из чатов за 3 дня.

<b>Груз:</b> <code>Алматы Москва</code>
Можно добавить кузов и тоннаж машины: <code>Алматы Москва тент 20т</code>
Можно страну: <code>Казахстан Россия реф</code>
Только откуда: <code>Шымкент</code>, только куда: <code>в Ташкент</code>

<b>Свободные машины:</b> <code>машина Алматы Москва</code>

<b>Следить за маршрутом</b> (новые пришлю сразу): <code>следить Алматы Москва тент</code>
<code>следить машина Ташкент Алматы</code>

<b>Остановить:</b> кнопка «🛑 Хватит» под присланной карточкой, или
<code>мои</code> — список слежений, <code>стоп 2</code> — убрать второе, <code>стоп все</code> — убрать все.
Слежение само выключается через 7 дней."""

MASHINA = re.compile(r"^\s*(машин\w*|водител\w*|транспорт\w*|авто|фур\w*\s+свобод\w*)\s*", re.I)
SLEDIT = re.compile(r"^\s*(следить|следи|слежу|подписаться|подписка)\s*", re.I)
STOP = re.compile(r"^\s*/?(стоп|stop|отписаться)\s*(\d+|все|всё)?\s*$", re.I)
MOI = re.compile(r"^\s*/?(мои|список|слежу|подписки)\s*$", re.I)


def kartochka(z, chat_title="", link="", zaprosy=None, ts=None, polnyi_tekst=True):
    e = html.escape
    route = f"{z.otkuda or '?'} → {z.kuda or '?'}"
    head = "🚚 Машина" if z.eto_mashina else "🚛"
    lines = [f"{head} <b>{e(route)}</b>"]
    info = []
    if z.kuzov:
        info.append(", ".join(z.kuzov))
    if z.ves:
        info.append(f"{z.ves:g} т")
    if z.obem:
        info.append(f"{z.obem:g} м³")
    if z.cena:
        info.append(z.cena)
    if info:
        lines.append(e(" · ".join(info)))
    if z.telefony:
        lines.append("📞 " + ", ".join(z.telefony))
    if zaprosy:
        lines.append(f"🔎 {e(', '.join(zaprosy))}")
    src = e(chat_title or "чат")
    when = f" · {datetime.fromtimestamp(ts).strftime('%d.%m %H:%M')}" if ts else ""
    lines.append((f'💬 <a href="{e(link)}">{src}</a>' if link else f"💬 {src}") + when)
    limit = 700 if polnyi_tekst else 250
    text = z.text if len(z.text) <= limit else z.text[:limit] + "…"
    lines.append("")
    lines.append(f"<blockquote>{e(text)}</blockquote>")
    return "\n".join(lines)


def zapros_iz_teksta(tekst):
    """«машина Алматы Москва тент 20т» -> запрос в формате config.json. None, если маршрут не понят."""
    tip = "gruz"
    m = MASHINA.match(tekst)
    if m:
        tip = "mashina"
        tekst = tekst[m.end():]
    z = razobrat(tekst)
    if not z.otkuda and not z.kuda:
        return None
    zapros = {"tip": tip, "otkuda": [z.otkuda] if z.otkuda else [], "kuda": [z.kuda] if z.kuda else [],
              "kuzov": z.kuzov}
    if z.ves and tip == "gruz":
        zapros["ves_do"] = z.ves  # «20т» — грузоподъёмность машины, грузы до 20 т
    return zapros


def opisanie(zapros):
    kto = "машины" if zapros.get("tip") == "mashina" else "грузы"
    route = f"{(zapros['otkuda'] or ['откуда угодно'])[0]} → {(zapros['kuda'] or ['куда угодно'])[0]}"
    extra = []
    if zapros.get("kuzov"):
        extra.append(", ".join(zapros["kuzov"]))
    if zapros.get("ves_do"):
        extra.append(f"до {zapros['ves_do']:g} т")
    return f"{kto} {route}" + (f" ({', '.join(extra)})" if extra else "")


def otvet(baza, chat_id, tekst):
    """Ответ бота на сообщение: список текстов для отправки."""
    tekst = (tekst or "").strip()
    if not tekst or tekst.lower() in ("/start", "/help", "помощь", "start", "help", "?"):
        return [POMOSHCH]

    if MOI.match(tekst):
        mine = baza.podpiski(chat_id)
        if not mine:
            return ["Слежений нет. Пример: <code>следить Алматы Москва тент</code>"]
        lines = ["Слежу за:"] + [f"{n}. {html.escape(opisanie(p[3]))}" for n, p in enumerate(mine, 1)]
        lines.append("\nУбрать: <code>стоп 1</code> или <code>стоп все</code>")
        return ["\n".join(lines)]

    m = STOP.match(tekst)
    if m:
        arg = m.group(2)
        nomer = None if (arg is None or not arg.isdigit()) else int(arg)
        if arg is None:
            return ["Какое убрать? Напишите <code>мои</code>, а потом <code>стоп 1</code> или <code>стоп все</code>"]
        n = baza.otpisat(chat_id, nomer)
        return [f"Убрал: {n}." if n else "Такого номера нет, посмотрите <code>мои</code>."]

    m = SLEDIT.match(tekst)
    sledit = bool(m)
    if m:
        tekst = tekst[m.end():]

    zapros = zapros_iz_teksta(tekst)
    if zapros is None:
        return ["Не понял маршрут. Напишите города или страны, например <code>Алматы Москва</code>.\n"
                "Все примеры: /help"]

    if sledit:
        baza.podpisat(chat_id, tekst, zapros)
        return [f"Слежу: {html.escape(opisanie(zapros))}. Новые пришлю сразу, как появятся.\n"
                f"Остановить: кнопка «🛑 Хватит» под карточкой или <code>стоп все</code>. "
                f"Само выключится через {SLEDIT_DNEY} дней."]

    found = [(ts, z, chat, link) for ts, z, chat, link in baza.svezhie(ZA_DNEY) if podhodit(z, zapros) is None]
    if not found:
        return [f"За {ZA_DNEY} дня {html.escape(opisanie(zapros))} не нашлось.\n"
                f"Чтобы прислал, как появятся: <code>следить {html.escape(tekst.strip())}</code>"]
    head = f"Нашёл {len(found)}: {html.escape(opisanie(zapros))}"
    if len(found) > POKAZAT:
        head += f". Показываю {POKAZAT} самых свежих"
    out = [head]
    for ts, z, chat, link in found[:POKAZAT]:
        out.append(kartochka(z, chat, link, ts=ts, polnyi_tekst=False))
    return out


def komu_otpravit(baza, z, cfg, obshchie_chaty):
    """Новая заявка: кому её прислать. {chat_id: ([названия запросов], [id слежений для кнопок «Хватит»])}."""
    komu = {}
    if cfg.get("zaprosy_vklyucheny", True):
        for q in cfg.get("zaprosy", []):
            if podhodit(z, q) is None:
                for c in obshchie_chaty:
                    komu.setdefault(str(c), ([], []))[0].append(q.get("nazvanie", "Запрос"))
    for pid, chat_id, _, zapros in baza.podpiski():
        if podhodit(z, zapros) is None:
            names, ids = komu.setdefault(str(chat_id), ([], []))
            names.append("следить " + opisanie(zapros))
            ids.append(pid)
    return komu


def knopki(baza, chat_id, ids):
    """Кнопки «🛑 Хватит» под карточкой — по одной на каждое слежение, из-за которого она пришла."""
    if not ids:
        return None
    mine = {p[0]: p[3] for p in baza.podpiski(chat_id)}
    rows = []
    for pid in ids:
        if pid in mine:
            z = mine[pid]
            route = f"{(z['otkuda'] or ['*'])[0]} → {(z['kuda'] or ['*'])[0]}"
            rows.append([{"text": f"🛑 Хватит: {route}", "callback_data": f"stop:{pid}"}])
    return {"inline_keyboard": rows} if rows else None


def nazhata_knopka(baza, chat_id, data):
    """Ответ на нажатие кнопки. Вернуть короткий текст для всплывашки."""
    if not data.startswith("stop:"):
        return ""
    zapros = baza.otpisat_po_id(chat_id, int(data[5:]))
    if zapros is None:
        return "Это слежение уже выключено"
    return f"Больше не слежу: {opisanie(zapros)}"

