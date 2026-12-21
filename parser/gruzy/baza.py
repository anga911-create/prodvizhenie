"""Хранилище: все разобранные заявки и машины за последние дни, подписки из бота, отсев дублей."""

import hashlib
import json
import re
import sqlite3
import time

from .parse import Zayavka

HRANIT_DNEY = 7
SLEDIT_DNEY = 7  # слежение само выключается через неделю, чтобы бот не слал без конца


def klyuchi(z):
    """Ключи для отсева дублей: тот же текст или тот же телефон с тем же маршрутом и весом."""
    norm = re.sub(r"[^0-9a-zа-яё]+", "", z.text.lower())
    keys = [hashlib.sha1(norm.encode()).hexdigest()]
    if z.telefony and z.otkuda and z.kuda:
        keys.append(f"{z.telefony[0]}|{z.otkuda}|{z.kuda}|{z.ves}")
    return keys


class Baza:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            create table if not exists seen (key text primary key, ts real);
            create table if not exists lenta (
                id integer primary key, ts real, mashina int, otkuda text, kuda text,
                data text, chat text, link text);
            create index if not exists lenta_ts on lenta(ts);
            create table if not exists podpiski (
                id integer primary key, chat_id text, tekst text, zapros text, ts real);
        """)

    def _chistka(self, now):
        old = now - HRANIT_DNEY * 86400
        self.db.execute("delete from seen where ts < ?", (old,))
        self.db.execute("delete from lenta where ts < ?", (old,))

    def dobavit(self, z, chat_title="", link="", ts=None):
        """Сохранить заявку. Вернуть False, если такая уже была (дубль)."""
        now = ts or time.time()
        self._chistka(time.time())
        keys = klyuchi(z)
        if any(self.db.execute("select 1 from seen where key=?", (k,)).fetchone() for k in keys):
            for k in keys:
                self.db.execute("insert or replace into seen values (?, ?)", (k, now))
            self.db.commit()
            return False
        for k in keys:
            self.db.execute("insert or replace into seen values (?, ?)", (k, now))
        data = {k: getattr(z, k) for k in ("text", "otkuda", "kuda", "mesta", "kuzov", "ves", "obem",
                                           "cena", "telefony", "eto_mashina")}
        self.db.execute("insert into lenta (ts, mashina, otkuda, kuda, data, chat, link) values (?,?,?,?,?,?,?)",
                        (now, int(z.eto_mashina), z.otkuda, z.kuda, json.dumps(data, ensure_ascii=False),
                         chat_title, link))
        self.db.commit()
        return True

    def svezhie(self, dney=3):
        """Заявки за последние дни, новые сначала: [(ts, Zayavka, chat, link)]."""
        since = time.time() - dney * 86400
        rows = self.db.execute("select ts, data, chat, link from lenta where ts >= ? order by ts desc", (since,))
        return [(ts, Zayavka(**json.loads(d)), chat, link) for ts, d, chat, link in rows]

    # ---- подписки ----

    def podpisat(self, chat_id, tekst, zapros):
        cur = self.db.execute("insert into podpiski (chat_id, tekst, zapros, ts) values (?,?,?,?)",
                              (str(chat_id), tekst, json.dumps(zapros, ensure_ascii=False), time.time()))
        self.db.commit()
        return cur.lastrowid

    def otpisat_po_id(self, chat_id, podpiska_id):
        """Кнопка «Хватит» под карточкой. Вернуть запрос удалённого слежения или None."""
        row = self.db.execute("select zapros from podpiski where id=? and chat_id=?",
                              (podpiska_id, str(chat_id))).fetchone()
        if not row:
            return None
        self.db.execute("delete from podpiski where id=?", (podpiska_id,))
        self.db.commit()
        return json.loads(row[0])

    def istekshie(self):
        """Удалить слежения старше SLEDIT_DNEY и вернуть их [(chat_id, запрос)], чтобы предупредить."""
        old = time.time() - SLEDIT_DNEY * 86400
        rows = self.db.execute("select id, chat_id, zapros from podpiski where ts < ?", (old,)).fetchall()
        for i, _, _ in rows:
            self.db.execute("delete from podpiski where id=?", (i,))
        self.db.commit()
        return [(c, json.loads(q)) for _, c, q in rows]

    def podpiski(self, chat_id=None):
        if chat_id is None:
            rows = self.db.execute("select id, chat_id, tekst, zapros from podpiski order by id")
        else:
            rows = self.db.execute("select id, chat_id, tekst, zapros from podpiski where chat_id=? order by id",
                                   (str(chat_id),))
        return [(i, c, t, json.loads(q)) for i, c, t, q in rows]

    def otpisat(self, chat_id, nomer=None):
        """nomer — порядковый номер из списка (с 1). None — удалить все. Вернуть число удалённых."""
        mine = self.podpiski(chat_id)
        if nomer is None:
            ids = [p[0] for p in mine]
        elif 1 <= nomer <= len(mine):
            ids = [mine[nomer - 1][0]]
        else:
            ids = []
        for i in ids:
            self.db.execute("delete from podpiski where id=?", (i,))
        self.db.commit()
        return len(ids)
