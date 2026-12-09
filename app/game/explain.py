"""Plain-words explanation of one evening's auto-order, for the "Why" panel.

The rule itself is "closing stock < reorder point -> order order_qty units". The breakdown shows
what the reorder point stands for: forecast + safety stock - stock = units still needed for
tomorrow. The order is the rule's fixed quantity, so it usually covers several days.
"""

from math import ceil


def _num(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",").replace("-", "−")


def order_breakdown(
    product: str,
    *,
    forecast: float,
    safety_stock: float,
    leftover: int,
    reorder_point: int,
    order_qty: int,
    ordered: int,
    rule_enabled: bool = True,
) -> str:
    """E.g. "Вода: прогноз 10,2 + запас 2 − остаток 3 = нужно 9,2; остаток 3 < порога 13 →
    заказано 30 шт. по правилу (с остатком хватит на ≈3 дн.)"."""
    if not rule_enabled:
        return f"{product}: автозаказ выключен, заказывает игрок"
    need = forecast + safety_stock - leftover
    sum_ = f"прогноз {_num(forecast)} + запас {_num(safety_stock)} − остаток {leftover}"
    sum_ += f" = нужно {_num(need)}" if need > 0 else f" = {_num(need)}, запаса хватает"
    if leftover >= reorder_point:
        return f"{product}: {sum_}; остаток {leftover} ≥ порога {reorder_point} → не заказывали"
    trigger = f"остаток {leftover} < порога {reorder_point}"
    if ordered <= 0:
        return f"{product}: {sum_}; {trigger} → заказ пропущен: в кассе не хватило денег"
    days = ceil((leftover + ordered) / forecast) if forecast > 0 else 0
    lasts = f" (с остатком хватит на ≈{days} дн.)" if days else ""
    if ordered < order_qty:
        return f"{product}: {sum_}; {trigger} → заказано {ordered} из {order_qty} шт.: на большее не хватило денег{lasts}"
    return f"{product}: {sum_}; {trigger} → заказано {ordered} шт. по правилу{lasts}"
