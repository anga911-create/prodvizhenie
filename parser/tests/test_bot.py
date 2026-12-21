import time

from gruzy import baza as baza_mod
from gruzy.baza import Baza
from gruzy.bot import knopki, komu_otpravit, nazhata_knopka, otvet, zapros_iz_teksta
from gruzy.parse import razobrat

ME = "111"


def napolnit():
    b = Baza(":memory:")
    for t in ["Алматы - Москва тент 20т +77011234567",
              "Алматы - Москва реф 15т +77019998877",
              "Шымкент - Новосибирск тент 22т",
              "Москва - Ташкент тент 20т",
              "Свободная машина тент 20т в Алматы, ищу груз на Москву +77015554433"]:
        b.dobavit(razobrat(t), "Чат", "https://t.me/x/1")
    return b


def test_query_parse():
    assert zapros_iz_teksta("Алматы Москва тент 20т") == {
        "tip": "gruz", "otkuda": ["Алматы"], "kuda": ["Москва"], "kuzov": ["тент"], "ves_do": 20}
    assert zapros_iz_teksta("машина Алматы Москва")["tip"] == "mashina"
    assert zapros_iz_teksta("привет") is None


def test_search_cargo():
    b = napolnit()
    out = otvet(b, ME, "Алматы Москва")
    assert out[0].startswith("Нашёл 2")
    out = otvet(b, ME, "Алматы Москва тент")
    assert out[0].startswith("Нашёл 1")
    out = otvet(b, ME, "Казахстан Россия")
    assert out[0].startswith("Нашёл 3")


def test_search_truck():
    b = napolnit()
    out = otvet(b, ME, "машина Алматы Москва")
    assert out[0].startswith("Нашёл 1") and "Машина" in out[1]


def test_nothing_found_suggests_follow():
    b = napolnit()
    out = otvet(b, ME, "Бишкек Минск")
    assert "не нашлось" in out[0] and "следить Бишкек Минск" in out[0]


def test_follow_button_and_stop():
    b = napolnit()
    otvet(b, ME, "следить Алматы Москва тент")
    otvet(b, "222", "следить Казахстан Россия")
    z = razobrat("Алматы - Москва тент 18т новый груз")
    komu = komu_otpravit(b, z, {"zaprosy": []}, [])
    assert set(komu) == {ME, "222"}
    names, ids = komu[ME]
    kb = knopki(b, ME, ids)
    data = kb["inline_keyboard"][0][0]["callback_data"]
    assert "Хватит" in kb["inline_keyboard"][0][0]["text"]
    assert nazhata_knopka(b, "222", data) == "Это слежение уже выключено"  # чужое не выключить
    assert nazhata_knopka(b, ME, data).startswith("Больше не слежу")
    assert set(komu_otpravit(b, z, {"zaprosy": []}, [])) == {"222"}


def test_stop_commands():
    b = napolnit()
    otvet(b, ME, "следить Алматы Москва")
    otvet(b, ME, "следить машина Ташкент Алматы")
    assert "2. машины Ташкент → Алматы" in otvet(b, ME, "мои")[0]
    assert otvet(b, ME, "стоп 1") == ["Убрал: 1."]
    assert otvet(b, ME, "стоп все") == ["Убрал: 1."]
    assert "Слежений нет" in otvet(b, ME, "мои")[0]


def test_follow_expires(monkeypatch):
    b = napolnit()
    otvet(b, ME, "следить Алматы Москва")
    assert b.istekshie() == []
    real = time.time
    monkeypatch.setattr(baza_mod.time, "time", lambda: real() + (baza_mod.SLEDIT_DNEY + 1) * 86400)
    assert len(b.istekshie()) == 1
    assert b.podpiski(ME) == []
