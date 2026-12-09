"""The store day and the player's money actions, as pure functions.

Each function takes an in-memory `OutletState`, changes it and returns drafts of journal
operations with "before -> after" values. The service layer builds the state from the DB
and saves the drafts. No I/O here; randomness comes only from the `rng` argument.

Money rules:
- delivery: stock up, cash down; a manual order the cash can't cover is rejected;
- automatic order: cut to what the cash can pay for, skipped at 0, and the feed says so;
- sale: stock down, cash up; nobody can buy what isn't on the shelf;
- rent and salary are paid every day, even into negative cash (the feed warns).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from random import Random

from app.game.catalog import PRODUCTS_BY_ID
from app.game.demand import expected_demand, sample_demand
from app.game.domain import EventKind, OperationType, Source


class GameError(ValueError):
    """An action the rules forbid. The message is shown to the player as is."""


def fmt_rub(kopecks: int) -> str:
    whole, kop = divmod(abs(kopecks), 100)
    sign = "−" if kopecks < 0 else ""
    return f"{sign}{whole:,}".replace(",", " ") + (f",{kop:02d}" if kop else "") + " ₽"


@dataclass
class Shelf:
    product_id: str
    stock: int
    price: int  # shelf price, kopecks


@dataclass
class Rule:
    """Player's automation rule: when stock < reorder_point, order order_qty."""

    enabled: bool
    reorder_point: int
    order_qty: int


@dataclass
class OutletState:
    outlet_id: int
    name: str
    cash: int
    rent_per_day: int
    salary_per_day: int
    demand_factor: float
    shelves: dict[str, Shelf]
    rules: dict[str, Rule] = field(default_factory=dict)


@dataclass(frozen=True)
class LineDraft:
    product_id: str
    quantity: int  # signed stock change
    unit_price: int
    stock_before: int
    stock_after: int

    @property
    def amount(self) -> int:
        """Signed cash effect of the line: selling (-qty) brings money in."""
        return -self.quantity * self.unit_price


@dataclass(frozen=True)
class OpDraft:
    outlet_id: int
    type: OperationType
    source: Source
    amount: int  # signed cash change
    cash_before: int
    cash_after: int
    lines: tuple[LineDraft, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class EventDraft:
    outlet_id: int | None
    kind: EventKind
    message: str


@dataclass(frozen=True)
class ProductDay:
    """What happened to one product today: the raw data adaptation learns from."""

    product_id: str
    demand: int  # units customers wanted
    sold: int
    lost: int  # wanted but the shelf was empty (stock-out)
    leftover: int  # on the shelf at closing, before the evening auto-order


@dataclass
class DayResult:
    ops: list[OpDraft] = field(default_factory=list)
    events: list[EventDraft] = field(default_factory=list)
    products: list[ProductDay] = field(default_factory=list)
    customers: int = 0

    def total(self, *types: OperationType) -> int:
        return sum(op.amount for op in self.ops if op.type in types)


def post(
    state: OutletState,
    op_type: OperationType,
    source: Source,
    amount: int,
    note: str,
    stock_changes: Sequence[tuple[str, int, int]] = (),
) -> OpDraft:
    """Apply a cash change and stock changes (product_id, qty, unit_price) to the state."""
    lines = []
    for product_id, qty, unit_price in stock_changes:
        shelf = state.shelves[product_id]
        before = shelf.stock
        shelf.stock += qty
        lines.append(LineDraft(product_id, qty, unit_price, before, shelf.stock))
    cash_before = state.cash
    state.cash += amount
    return OpDraft(state.outlet_id, op_type, source, amount, cash_before, state.cash, tuple(lines), note)


def _shelf(state: OutletState, product_id: str) -> Shelf:
    try:
        return state.shelves[product_id]
    except KeyError:
        raise GameError("Этот товар ещё не продаётся в этой точке") from None


def buy(state: OutletState, product_id: str, qty: int, source: Source = Source.MANUAL, note: str = "") -> OpDraft:
    """Supplier delivery paid from the outlet cash. Rejected if the cash can't cover it."""
    _shelf(state, product_id)
    if qty <= 0:
        raise GameError("Количество должно быть больше нуля")
    product = PRODUCTS_BY_ID[product_id]
    cost = qty * product.unit_cost
    if cost > state.cash:
        raise GameError(
            f"Не хватает денег: {qty} шт. «{product.name}» стоят {fmt_rub(cost)}, "
            f"в кассе {fmt_rub(state.cash)}. Можно купить максимум {max(0, state.cash) // product.unit_cost} шт."
        )
    return post(state, OperationType.DELIVERY, source, -cost, note, [(product_id, qty, product.unit_cost)])


def auto_order(state: OutletState, product_id: str) -> tuple[OpDraft | None, EventDraft | None]:
    """Run the player's rule for one product. Cuts the order to what the cash can pay for."""
    rule = state.rules.get(product_id)
    shelf = state.shelves[product_id]
    if rule is None or not rule.enabled or shelf.stock >= rule.reorder_point:
        return None, None

    product = PRODUCTS_BY_ID[product_id]
    affordable = max(0, state.cash) // product.unit_cost
    qty = min(rule.order_qty, affordable)
    trigger = f"остаток {shelf.stock} < {rule.reorder_point}"
    if qty <= 0:
        return None, EventDraft(
            state.outlet_id,
            EventKind.WARNING,
            f"Автозаказ «{product.name}» пропущен: {trigger}, но в кассе {fmt_rub(state.cash)} "
            f"не хватает даже на 1 шт. ({fmt_rub(product.unit_cost)}).",
        )

    cut = f" (урезан с {rule.order_qty}: хватило денег только на {qty})" if qty < rule.order_qty else ""
    stock_before = shelf.stock
    op = buy(state, product_id, qty, Source.AUTO, note=f"Автозаказ: {trigger}{cut}")
    kind = EventKind.WARNING if cut else EventKind.AUTOMATION
    return op, EventDraft(
        state.outlet_id,
        kind,
        f"Автозаказ сработал: {product.emoji} {product.name} {trigger} → заказано {qty} шт.{cut}, "
        f"склад {stock_before} → {shelf.stock}, касса {fmt_rub(op.amount)}.",
    )


def set_price(state: OutletState, product_id: str, price: int) -> None:
    """Shelf price change. Not a journal operation: no cash or stock moves."""
    if price <= 0:
        raise GameError("Цена должна быть больше нуля")
    _shelf(state, product_id).price = price


def withdraw(state: OutletState, amount: int) -> OpDraft:
    """Owner takes money out. Leaves the store cash; it is NOT an expense."""
    if amount <= 0:
        raise GameError("Сумма вывода должна быть больше нуля")
    if amount > state.cash:
        raise GameError(f"Нельзя вывести {fmt_rub(amount)}: в кассе только {fmt_rub(max(0, state.cash))}")
    return post(state, OperationType.WITHDRAWAL, Source.MANUAL, -amount, "Вывод денег владельцу")


def simulate_day(state: OutletState, day_number: int, rng: Random) -> DayResult:
    """One day of one outlet: sales -> rent and salary -> evening auto-orders."""
    result = DayResult()

    # 1. Customers. One customer wants one unit; a customer who finds the shelf empty leaves.
    sold_lines = []
    for product_id, shelf in state.shelves.items():
        product = PRODUCTS_BY_ID[product_id]
        expected = expected_demand(product.base_demand, product.base_price, shelf.price, state.demand_factor, day_number)
        demand = sample_demand(expected, rng)
        sold = min(demand, shelf.stock)
        result.products.append(ProductDay(product_id, demand, sold, demand - sold, shelf.stock - sold))
        result.customers += demand
        if sold:
            sold_lines.append((product_id, -sold, shelf.price))

    if sold_lines:
        revenue = sum(qty * -price for _, qty, price in sold_lines)
        lost = sum(p.lost for p in result.products)
        note = f"Смена: {result.customers} покупателей" + (f", {lost} ушли без товара" if lost else "")
        result.ops.append(post(state, OperationType.SALE, Source.SYSTEM, revenue, note, sold_lines))

    for p in result.products:
        if p.lost:
            product = PRODUCTS_BY_ID[p.product_id]
            result.events.append(
                EventDraft(
                    state.outlet_id,
                    EventKind.STOCK_OUT,
                    f"{product.emoji} {product.name} закончился: {p.lost} из {p.demand} покупателей ушли без покупки.",
                )
            )

    # 2. Running costs.
    result.ops.append(post(state, OperationType.RENT, Source.SYSTEM, -state.rent_per_day, "Аренда за день"))
    if state.salary_per_day:
        result.ops.append(post(state, OperationType.SALARY, Source.SYSTEM, -state.salary_per_day, "Зарплата продавца"))
    if state.cash < 0:
        result.events.append(
            EventDraft(state.outlet_id, EventKind.WARNING, f"{state.name}: касса в минусе ({fmt_rub(state.cash)}).")
        )

    # 3. Evening: automation rules order stock for tomorrow (delivered overnight).
    for product_id in state.shelves:
        op, event = auto_order(state, product_id)
        if op:
            result.ops.append(op)
        if event:
            result.events.append(event)

    return result
