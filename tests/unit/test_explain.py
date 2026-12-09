from app.game.explain import order_breakdown

BASE = dict(forecast=10.2, safety_stock=2.0, reorder_point=13, order_qty=30)


def test_order_fired_shows_need_and_the_rules_quantity():
    line = order_breakdown("Вода", leftover=3, ordered=30, **BASE)
    assert line == (
        "Вода: прогноз 10,2 + запас 2 − остаток 3 = нужно 9,2; остаток 3 < порога 13 → "
        "заказано 30 шт. по правилу (с остатком хватит на ≈4 дн.)"  # (3 + 30) / 10.2 = 3.2 -> 4
    )


def test_enough_stock_means_no_order():
    line = order_breakdown("Вода", leftover=18, ordered=0, **BASE)
    assert line == "Вода: прогноз 10,2 + запас 2 − остаток 18 = −5,8, запаса хватает; остаток 18 ≥ порога 13 → не заказывали"


def test_order_cut_by_cash():
    line = order_breakdown("Вода", leftover=3, ordered=12, **BASE)
    assert "заказано 12 из 30 шт.: на большее не хватило денег" in line


def test_order_skipped_without_cash():
    line = order_breakdown("Вода", leftover=3, ordered=0, **BASE)
    assert line.endswith("остаток 3 < порога 13 → заказ пропущен: в кассе не хватило денег")


def test_rule_off():
    assert order_breakdown("Вода", leftover=0, ordered=0, rule_enabled=False, **BASE) == "Вода: автозаказ выключен, заказывает игрок"
