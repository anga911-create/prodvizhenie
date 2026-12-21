"""Проверка заявки по вашим запросам из config.json и отсев дублей."""

import hashlib
import re
import sqlite3
import time

from .places import country_of


def _place_ok(place, allowed):
    """Пустой список значит «любое место». Город подходит и по названию, и по своей стране."""
    if not allowed:
        return True
    if place is None:
        return False
    return place in allowed or country_of(place) in allowed


def podhodit(z, zapros):
    """Вернуть причину отказа или None, если заявка подходит под запрос."""
    if z.eto_mashina and not zapros.get("vklyuchat_mashiny", False):
        return "это предложение машины"
    if not _place_ok(z.otkuda, zapros.get("otkuda", [])):
        return "не то откуда"
    if not _place_ok(z.kuda, zapros.get("kuda", [])):
        return "не то куда"
    kuzov = zapros.get("kuzov", [])
    if kuzov and z.kuzov and not set(kuzov) & set(z.kuzov):
        return "не тот кузов"
    if kuzov and not z.kuzov and zapros.get("tolko_s_kuzovom", False):
        return "кузов не указан"
    if z.ves is not None:
        if z.ves < zapros.get("ves_ot", 0) or z.ves > zapros.get("ves_do", 1000):
            return "не тот вес"
    low = z.text.lower()
    slova = [s.lower() for s in zapros.get("slova", [])]
    if slova and not any(s in low for s in slova):
        return "нет нужных слов"
    for s in zapros.get("isklyuchit", []):
        if s.lower() in low:
            return f"есть слово «{s}»"
    if zapros.get("tolko_s_telefonom", False) and not z.telefony:
        return "нет телефона"
    return None


def kakie_zaprosy(z, zaprosy):
    return [q.get("nazvanie", "Запрос") for q in zaprosy if podhodit(z, q) is None]


class Dubli:
    """Помнит уже отправленные заявки несколько дней, чтобы не слать одно и то же из разных чатов."""

    def __init__(self, path, dney=3):
        self.db = sqlite3.connect(path)
        self.db.execute("create table if not exists seen (key text primary key, ts real)")
        self.ttl = dney * 86400

    @staticmethod
    def klyuchi(z):
        norm = re.sub(r"[^0-9a-zа-яё]+", "", z.text.lower())
        keys = [hashlib.sha1(norm.encode()).hexdigest()]
        if z.telefony and z.otkuda and z.kuda:
            keys.append(f"{z.telefony[0]}|{z.otkuda}|{z.kuda}|{z.ves}")
        return keys

    def uzhe_bylo(self, z):
        now = time.time()
        self.db.execute("delete from seen where ts < ?", (now - self.ttl,))
        keys = self.klyuchi(z)
        found = any(self.db.execute("select 1 from seen where key=?", (k,)).fetchone() for k in keys)
        for k in keys:
            self.db.execute("insert or replace into seen values (?, ?)", (k, now))
        self.db.commit()
        return found
