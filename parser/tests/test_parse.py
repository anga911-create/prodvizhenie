from gruzy.baza import Baza
from gruzy.filtry import kakie_zaprosy, podhodit
from gruzy.parse import razobrat

KZ_RU = {"nazvanie": "КЗ-РФ", "otkuda": ["Казахстан"], "kuda": ["Россия"], "kuzov": ["тент"],
         "ves_ot": 10, "ves_do": 22}


def test_route_dash():
    z = razobrat("Алматы - Москва\nТент 20т 82м3\nСтавка 1 200 000 тг\n+7 701 123 45 67")
    assert (z.otkuda, z.kuda) == ("Алматы", "Москва")
    assert z.kuzov == ["тент"]
    assert z.ves == 20 and z.obem == 82
    assert z.cena == "1 200 000 тг"
    assert z.telefony == ["+77011234567"]
    assert podhodit(z, KZ_RU) is None


def test_labels_and_cases():
    z = razobrat("Погрузка: г. Екатеринбург\nВыгрузка: Астана\nреф 15 тонн, 8 (912) 345-67-89")
    assert (z.otkuda, z.kuda) == ("Екатеринбург", "Астана")
    assert z.kuzov == ["реф"] and z.ves == 15
    assert z.telefony == ["+79123456789"]


def test_from_to_words():
    z = razobrat("Нужна фура из Шымкента в Новосибирск, 22 т, груз сахар")
    assert (z.otkuda, z.kuda) == ("Шымкент", "Новосибирск")
    assert "тент" in z.kuzov


def test_flags_and_latin():
    z = razobrat("🇺🇿 Toshkent ➡️ 🇰🇿 Almaty\nfura 20 tonna\n+998 90 123 45 67")
    assert (z.otkuda, z.kuda) == ("Ташкент", "Алматы")
    assert z.kuzov == ["тент"] and z.ves == 20
    assert z.telefony == ["+998901234567"]


def test_samarkand_not_samara():
    z = razobrat("Самарканд - Москва тент")
    assert z.otkuda == "Самарканд"


def test_city_with_country_not_route():
    z = razobrat("Алматы, Казахстан - Омск, Россия. Борт 10т")
    assert (z.otkuda, z.kuda) == ("Алматы", "Омск")


def test_truck_offer_skipped():
    z = razobrat("Свободная машина тент 20т в Алматы, ищу груз на Москву")
    assert z.eto_mashina
    assert podhodit(z, KZ_RU) == "это предложение машины"


def test_weight_filter():
    z = razobrat("Караганда - Челябинск тент 5т")
    assert podhodit(z, KZ_RU) == "не тот вес"


def test_wrong_direction():
    z = razobrat("Москва - Алматы тент 20т")
    assert podhodit(z, KZ_RU) == "не то откуда"


def test_no_false_city_in_words():
    z = razobrat("Грузим сегодня, оплата на карту, тверже не бывает, пермский период")
    assert z.mesta == []


def test_dubli():
    d = Baza(":memory:")
    z1 = razobrat("Алматы - Москва тент 20т +77011234567")
    z2 = razobrat("АЛМАТЫ — МОСКВА, тент 20т. +7 701 123-45-67")
    assert d.dobavit(z1)
    assert not d.dobavit(z2)
    assert len(d.svezhie()) == 1
    assert kakie_zaprosy(z1, [KZ_RU]) == ["КЗ-РФ"]


def test_truck_route_by_order():
    z = razobrat("Свободная машина тент 20т в Алматы, ищу груз на Москву")
    assert (z.otkuda, z.kuda) == ("Алматы", "Москва")


def test_only_destination():
    z = razobrat("в Москву")
    assert (z.otkuda, z.kuda) == (None, "Москва")
