"""Парсер грузов из Telegram-чатов.

Команды (запускать из папки parser):
  python -m gruzy proverka "текст заявки"   разобрать текст и показать, под какие запросы подходит
  python -m gruzy chat_id                   узнать chat_id для бота (сначала напишите боту /start)
  python -m gruzy vstupit                   вступить в чаты из config.json (с паузами)
  python -m gruzy istoriya 200              прогнать последние 200 сообщений каждого чата, ничего не отправляя
  python -m gruzy zapusk                    слушать чаты и присылать подходящие грузы в бот
"""

import asyncio
import csv
import html
import json
import os
import random
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from .filtry import Dubli, kakie_zaprosy, podhodit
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


# ---------- бот ----------

def bot_call(method, **params):
    token = os.environ["BOT_TOKEN"]
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}", data, timeout=20) as r:
        return json.loads(r.read())


def kartochka(z, zaprosy, chat_title, link):
    e = html.escape
    route = f"{z.otkuda or '?'} → {z.kuda or '?'}"
    lines = [f"🚛 <b>{e(route)}</b>"]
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
    lines.append(f"🔎 {e(', '.join(zaprosy))}")
    src = e(chat_title or "чат")
    lines.append(f'💬 <a href="{e(link)}">{src}</a>' if link else f"💬 {src}")
    text = z.text if len(z.text) <= 700 else z.text[:700] + "…"
    lines.append("")
    lines.append(f"<blockquote>{e(text)}</blockquote>")
    return "\n".join(lines)


def otpravit(text):
    for chat_id in os.environ.get("BOT_CHAT_IDS", "").split(","):
        if chat_id.strip():
            try:
                bot_call("sendMessage", chat_id=chat_id.strip(), text=text, parse_mode="HTML",
                         disable_web_page_preview="true")
            except Exception as ex:  # не роняем парсер из-за одной ошибки отправки
                print("Не удалось отправить в бот:", ex, file=sys.stderr)


def zapisat_csv(z, zaprosy, chat_title, link):
    path = HERE / "gruzy.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if new:
            w.writerow(["Время", "Откуда", "Куда", "Кузов", "Тонн", "м³", "Цена", "Телефон",
                        "Запросы", "Чат", "Ссылка", "Текст"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), z.otkuda, z.kuda, ", ".join(z.kuzov),
                    z.ves, z.obem, z.cena, ", ".join(z.telefony), ", ".join(zaprosy), chat_title, link,
                    z.text.replace("\n", " ")])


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


def obrabotat(text, chat, msg_id, cfg, dubli, send=True):
    z = razobrat(text)
    names = kakie_zaprosy(z, cfg["zaprosy"])
    if not names or dubli.uzhe_bylo(z):
        return None
    title = getattr(chat, "title", "")
    link = ssylka(chat, msg_id)
    if send:
        otpravit(kartochka(z, names, title, link))
        zapisat_csv(z, names, title, link)
    return z, names, title, link


async def cmd_zapusk(cfg):
    from telethon import events
    dubli = Dubli(str(HERE / "dubli.sqlite"))
    async with client() as tg:
        chats = await spisok_chatov(tg, cfg)
        print(f"Слушаю {len(chats)} чатов. Остановить: Ctrl+C")

        @tg.on(events.NewMessage(chats=chats))
        async def handler(event):
            if not event.raw_text:
                return
            chat = await event.get_chat()
            res = obrabotat(event.raw_text, chat, event.id, cfg, dubli)
            if res:
                print(datetime.now().strftime("%H:%M"), res[0].otkuda, "→", res[0].kuda, "|", res[2])

        await tg.run_until_disconnected()


async def cmd_istoriya(cfg, n):
    dubli = Dubli(":memory:")
    total = found = 0
    async with client() as tg:
        for chat in await spisok_chatov(tg, cfg):
            async for msg in tg.iter_messages(chat, limit=n):
                if not msg.raw_text:
                    continue
                total += 1
                res = obrabotat(msg.raw_text, chat, msg.id, cfg, dubli, send=False)
                if res:
                    found += 1
                    z, names, title, link = res
                    print(f"[{title}] {z.otkuda} → {z.kuda} | {', '.join(z.kuzov)} | {z.ves} т | "
                          f"{', '.join(z.telefony)} | {', '.join(names)}\n   {link}")
    print(f"\nПросмотрено {total} сообщений, подошло {found}.")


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


def cmd_chat_id():
    for u in bot_call("getUpdates").get("result", []):
        m = u.get("message") or u.get("channel_post") or {}
        ch = m.get("chat", {})
        if ch:
            print(ch.get("id"), ch.get("title") or ch.get("first_name") or "", ch.get("username") or "")


def main():
    load_env()
    cfg = load_config()
    args = sys.argv[1:]
    cmd = args[0] if args else ""
    if cmd == "proverka":
        cmd_proverka(cfg, " ".join(args[1:]) or sys.stdin.read())
    elif cmd == "chat_id":
        cmd_chat_id()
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
