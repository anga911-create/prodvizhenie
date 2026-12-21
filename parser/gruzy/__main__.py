"""Парсер грузов из Telegram-чатов.

Команды (запускать из папки parser):
  python -m gruzy proverka "текст заявки"   разобрать текст и показать, под какие запросы подходит
  python -m gruzy vstupit                   вступить в чаты из config.json (с паузами)
  python -m gruzy istoriya 200              прогнать последние 200 сообщений каждого чата, ничего не отправляя
  python -m gruzy zapusk                    слушать чаты, присылать грузы в бот и отвечать на сообщения боту
"""

import asyncio
import csv
import json
import os
import random
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from .baza import Baza
from .bot import kartochka, knopki, komu_otpravit, nazhata_knopka, opisanie, otvet
from .filtry import kakie_zaprosy, podhodit
from .parse import razobrat

HERE = Path(__file__).resolve().parent.parent  # папка parser
CONFIG = HERE / "config.json"
ENV = HERE / ".env"


def load_env():
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def load_config():
    path = CONFIG if CONFIG.exists() else HERE / "config.example.json"
    return json.loads(path.read_text(encoding="utf-8"))


def razreshennye():
    return [c.strip() for c in os.environ.get("BOT_CHAT_IDS", "").split(",") if c.strip()]


# ---------- бот ----------

def bot_call(method, http_timeout=20, **params):
    token = os.environ["BOT_TOKEN"]
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}", data, timeout=http_timeout) as r:
        return json.loads(r.read())


def otpravit(chat_id, text, markup=None):
    params = dict(chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview="true")
    if markup:
        params["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    try:
        bot_call("sendMessage", **params)
    except Exception as ex:  # не роняем парсер из-за одной ошибки отправки
        print("Не удалось отправить в бот:", ex, file=sys.stderr)


def zapisat_csv(z, zaprosy, chat_title, link):
    path = HERE / "gruzy.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if new:
            w.writerow(["Время", "Груз/машина", "Откуда", "Куда", "Кузов", "Тонн", "м³", "Цена", "Телефон",
                        "Запросы", "Чат", "Ссылка", "Текст"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), "машина" if z.eto_mashina else "груз",
                    z.otkuda, z.kuda, ", ".join(z.kuzov), z.ves, z.obem, z.cena, ", ".join(z.telefony),
                    ", ".join(zaprosy), chat_title, link, z.text.replace("\n", " ")])


async def slushat_bota(baza):
    """Отвечать на сообщения боту. Отвечаем только чатам из BOT_CHAT_IDS."""
    loop = asyncio.get_running_loop()
    offset = 0
    while True:
        try:
            res = await loop.run_in_executor(
                None, lambda: bot_call("getUpdates", http_timeout=40, offset=offset, timeout=30))
        except Exception as ex:
            print("Бот: нет связи:", ex, file=sys.stderr)
            await asyncio.sleep(5)
            continue
        for chat_id, zapros in baza.istekshie():
            otpravit(chat_id, f"Слежение закончилось (прошло 7 дней): {opisanie(zapros)}.\n"
                              f"Если ещё нужно, напишите снова: <code>следить …</code>")
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            cq = u.get("callback_query")
            if cq:
                chat_id = str(cq.get("message", {}).get("chat", {}).get("id", ""))
                txt = nazhata_knopka(baza, chat_id, cq.get("data", "")) if chat_id in razreshennye() else ""
                try:
                    bot_call("answerCallbackQuery", callback_query_id=cq["id"], text=txt)
                except Exception:
                    pass
                if txt:
                    otpravit(chat_id, txt)
                continue
            m = u.get("message") or {}
            chat_id = str(m.get("chat", {}).get("id", ""))
            text = m.get("text", "")
            if not chat_id or not text:
                continue
            if chat_id not in razreshennye():
                otpravit(chat_id, f"Этот бот закрытый. Ваш chat_id: <code>{chat_id}</code>\n"
                                  f"Чтобы получить доступ, добавьте его в BOT_CHAT_IDS в файле .env "
                                  f"и перезапустите парсер.")
                print(f"Бот: сообщение от неизвестного chat_id {chat_id}")
                continue
            for part in otvet(baza, chat_id, text):
                await loop.run_in_executor(None, otpravit, chat_id, part)


# ---------- telegram ----------

def ssylka(chat, msg_id):
    username = getattr(chat, "username", None)
    if username:
        return f"https://t.me/{username}/{msg_id}"
    return f"https://t.me/c/{chat.id}/{msg_id}"


def client():
    from telethon import TelegramClient
    return TelegramClient(str(HERE / "gruzy"), int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])


async def spisok_chatov(tg, cfg):
    """Чаты из config.json, а если список пуст — все группы и каналы, где состоит аккаунт."""
    if cfg.get("chaty"):
        out = []
        for c in cfg["chaty"]:
            try:
                out.append(await tg.get_entity(c))
            except Exception as ex:
                print(f"Не нашёл чат {c}: {ex}")
        return out
    return [d.entity async for d in tg.iter_dialogs() if d.is_group or d.is_channel]


def sohranit(baza, text, chat, msg_id, ts=None):
    """Разобрать и сохранить. Вернуть (заявка, название чата, ссылка) или None, если это не заявка или дубль."""
    z = razobrat(text)
    if not z.otkuda and not z.kuda:
        return None
    title = getattr(chat, "title", "")
    link = ssylka(chat, msg_id)
    if not baza.dobavit(z, title, link, ts=ts):
        return None
    return z, title, link


async def cmd_zapusk(cfg):
    from telethon import events
    if not razreshennye():
        print("В .env не указан BOT_CHAT_IDS. Напишите боту /start: он ответит вашим chat_id.")
    baza = Baza(str(HERE / "baza.sqlite"))
    async with client() as tg:
        chats = await spisok_chatov(tg, cfg)
        n = cfg.get("istoriya_pri_zapuske", 200)
        print(f"Читаю последние {n} сообщений из {len(chats)} чатов, чтобы поиск в боте сразу работал…")
        for chat in chats:
            try:
                async for msg in tg.iter_messages(chat, limit=n):
                    if msg.raw_text:
                        sohranit(baza, msg.raw_text, chat, msg.id, ts=msg.date.timestamp())
            except Exception as ex:
                print(f"Не прочитал {getattr(chat, 'title', chat)}: {ex}")

        @tg.on(events.NewMessage(chats=chats))
        async def handler(event):
            if not event.raw_text:
                return
            chat = await event.get_chat()
            res = sohranit(baza, event.raw_text, chat, event.id)
            if not res:
                return
            z, title, link = res
            komu = komu_otpravit(baza, z, cfg, razreshennye())
            vse = sorted({n for names in komu.values() for n in names})
            if vse:
                zapisat_csv(z, vse, title, link)
                print(datetime.now().strftime("%H:%M"), z.otkuda, "→", z.kuda, "|", title)
            loop = asyncio.get_running_loop()
            for chat_id, (names, ids) in komu.items():
                await loop.run_in_executor(None, otpravit, chat_id, kartochka(z, title, link, names),
                                           knopki(baza, chat_id, ids))

        print(f"Слушаю {len(chats)} чатов и сообщения боту. Остановить: Ctrl+C")
        await asyncio.gather(tg.run_until_disconnected(), slushat_bota(baza))


async def cmd_istoriya(cfg, n):
    baza = Baza(":memory:")
    total = found = 0
    async with client() as tg:
        for chat in await spisok_chatov(tg, cfg):
            async for msg in tg.iter_messages(chat, limit=n):
                if not msg.raw_text:
                    continue
                total += 1
                res = sohranit(baza, msg.raw_text, chat, msg.id)
                if not res:
                    continue
                z, title, link = res
                names = kakie_zaprosy(z, cfg["zaprosy"])
                if names:
                    found += 1
                    print(f"[{title}] {z.otkuda} → {z.kuda} | {', '.join(z.kuzov)} | {z.ves} т | "
                          f"{', '.join(z.telefony)} | {', '.join(names)}\n   {link}")
    print(f"\nПросмотрено {total} сообщений, подошло под запросы из config.json: {found}.")


async def cmd_vstupit(cfg):
    from telethon.tl.functions.channels import JoinChannelRequest
    from telethon.tl.functions.messages import ImportChatInviteRequest
    async with client() as tg:
        for c in cfg.get("chaty", []):
            try:
                if "/+" in c or "joinchat/" in c:
                    await tg(ImportChatInviteRequest(c.rsplit("/", 1)[-1].lstrip("+")))
                else:
                    await tg(JoinChannelRequest(c))
                print("Вступил:", c)
            except Exception as ex:
                print(f"Не получилось {c}: {ex}")
            await asyncio.sleep(random.randint(40, 90))  # чтобы Telegram не счёл это спамом


def cmd_proverka(cfg, text):
    z = razobrat(text)
    print(f"Откуда: {z.otkuda}\nКуда: {z.kuda}\nВсе места: {z.mesta}\nКузов: {z.kuzov}\n"
          f"Вес: {z.ves}\nОбъём: {z.obem}\nЦена: {z.cena}\nТелефоны: {z.telefony}\n"
          f"Предложение машины: {z.eto_mashina}\n")
    for q in cfg["zaprosy"]:
        why = podhodit(z, q)
        print(f"  {q.get('nazvanie')}: {'ПОДХОДИТ' if why is None else 'нет, ' + why}")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # чтобы русский текст не ломался в консоли Windows
    load_env()
    cfg = load_config()
    args = sys.argv[1:]
    cmd = args[0] if args else ""
    if cmd == "proverka":
        cmd_proverka(cfg, " ".join(args[1:]) or sys.stdin.read())
    elif cmd == "vstupit":
        asyncio.run(cmd_vstupit(cfg))
    elif cmd == "istoriya":
        asyncio.run(cmd_istoriya(cfg, int(args[1]) if len(args) > 1 else 200))
    elif cmd == "zapusk":
        asyncio.run(cmd_zapusk(cfg))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
