"""Read-only queries for the screens: KPIs, searchable tables, reconciliation."""

from dataclasses import dataclass, field
from math import ceil

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.game import accuracy, adaptation
from app.game.catalog import PRODUCTS, PRODUCTS_BY_ID, Product
from app.game.domain import OperationType, Source
from app.models import AdaptationLog, AdaptationParams, Game, Operation, OperationLine, Outlet, StockItem

# Types that count as running expenses in the period result.
# Deliveries are shown separately as purchases; withdrawals are NOT expenses.
EXPENSE_TYPES = (OperationType.RENT, OperationType.SALARY, OperationType.UPGRADE)


@dataclass
class Kpis:
    store_cash: int
    owner_withdrawn: int
    revenue: int
    purchases: int
    expenses: int
    result: int  # revenue - purchases - expenses
    stock_units: int


def kpis(session: Session, game: Game) -> Kpis:
    sums = dict(
        session.execute(
            select(Operation.type, func.sum(Operation.amount))
            .where(Operation.game_id == game.id)
            .group_by(Operation.type)
        ).all()
    )
    revenue = sums.get(OperationType.SALE, 0)
    purchases = -sums.get(OperationType.DELIVERY, 0)
    expenses = -sum(sums.get(t, 0) for t in EXPENSE_TYPES)
    stock_units = sum(item.quantity for outlet in game.outlets for item in outlet.stock_items)
    return Kpis(
        store_cash=sum(o.cash for o in game.outlets),
        owner_withdrawn=game.owner_withdrawn,
        revenue=revenue,
        purchases=purchases,
        expenses=expenses,
        result=revenue - purchases - expenses,
        stock_units=stock_units,
    )


@dataclass
class Page[T]:
    items: list[T]
    total: int
    page: int
    per_page: int

    @property
    def pages(self) -> int:
        return max(1, ceil(self.total / self.per_page))


def matching_product_ids(q: str) -> list[str]:
    # Product names are Cyrillic; SQLite's LIKE is case-insensitive only for ASCII,
    # so we match names in Python against the (small) catalog.
    q = q.strip().lower()
    return [p.id for p in PRODUCTS if q in p.name.lower() or q in p.id]


def list_operations(
    session: Session,
    game_id: int,
    *,
    q: str = "",
    op_type: OperationType | None = None,
    outlet_id: int | None = None,
    page: int = 1,
    per_page: int = 25,
) -> Page[Operation]:
    stmt = select(Operation).where(Operation.game_id == game_id)
    if op_type is not None:
        stmt = stmt.where(Operation.type == op_type)
    if outlet_id is not None:
        stmt = stmt.where(Operation.outlet_id == outlet_id)
    if q.strip():
        conditions = [Operation.note.ilike(f"%{q.strip()}%")]
        if ids := matching_product_ids(q):
            conditions.append(Operation.lines.any(OperationLine.product_id.in_(ids)))
        stmt = stmt.where(or_(*conditions))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = min(max(1, page), max(1, ceil(total / per_page)))
    items = session.scalars(
        stmt.options(selectinload(Operation.lines), selectinload(Operation.outlet))
        .order_by(Operation.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()
    return Page(list(items), total, page, per_page)


@dataclass
class StockRow:
    outlet: Outlet
    product: Product
    item: StockItem
    params: AdaptationParams | None


def list_stock(game: Game, *, q: str = "", outlet_id: int | None = None) -> list[StockRow]:
    ids = set(matching_product_ids(q)) if q.strip() else None
    rows = []
    for outlet in game.outlets:
        if outlet_id is not None and outlet.id != outlet_id:
            continue
        params = {p.product_id: p for p in outlet.params}
        for item in outlet.stock_items:
            if ids is not None and item.product_id not in ids:
                continue
            rows.append(StockRow(outlet, PRODUCTS_BY_ID[item.product_id], item, params.get(item.product_id)))
    return rows


@dataclass
class StockCheck:
    product: Product
    stock: int
    journal: int

    @property
    def ok(self) -> bool:
        return self.stock == self.journal


@dataclass
class OutletCheck:
    outlet: Outlet
    cash: int
    journal_cash: int
    stock: list[StockCheck] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.cash == self.journal_cash and all(s.ok for s in self.stock)


def reconcile(session: Session, game: Game) -> list[OutletCheck]:
    """Compare current cash/stock with what the operations journal adds up to."""
    checks = []
    for outlet in game.outlets:
        journal_cash = session.scalar(
            select(func.coalesce(func.sum(Operation.amount), 0)).where(Operation.outlet_id == outlet.id)
        )
        journal_stock = dict(
            session.execute(
                select(OperationLine.product_id, func.sum(OperationLine.quantity))
                .join(Operation)
                .where(Operation.outlet_id == outlet.id)
                .group_by(OperationLine.product_id)
            ).all()
        )
        check = OutletCheck(outlet, outlet.cash, journal_cash)
        for item in outlet.stock_items:
            check.stock.append(
                StockCheck(PRODUCTS_BY_ID[item.product_id], item.quantity, journal_stock.get(item.product_id, 0))
            )
        checks.append(check)
    return checks


def sim_frames(session: Session, game: Game, first_day: int, last_day: int) -> list[dict]:
    """KPI after each simulated day, so the screen can replay a fast-forward day by day.
    Summed from the journal like kpis() (cash == sum of all operations), so the last frame
    equals kpis() and the opening capital is counted once."""
    rows = session.execute(
        select(Operation.day_number, Operation.type, func.sum(Operation.amount))
        .where(Operation.game_id == game.id, Operation.day_number <= last_day)
        .group_by(Operation.day_number, Operation.type)
    ).all()
    by_day: dict[int, dict[OperationType, int]] = {}
    for day, op_type, amount in rows:
        by_day.setdefault(day, {})[op_type] = amount
    result_types = (OperationType.SALE, OperationType.DELIVERY, *EXPENSE_TYPES)
    cash = revenue = result = 0
    frames = []
    for day in range(min(by_day, default=first_day), last_day + 1):
        sums = by_day.get(day, {})
        cash += sum(sums.values())
        revenue += sums.get(OperationType.SALE, 0)
        result += sum(sums.get(t, 0) for t in result_types)
        if day >= first_day:
            frames.append(
                {"day": day, "cash": cash, "revenue": revenue, "result": result, "stage_up": OperationType.UPGRADE in sums}
            )
    return frames


@dataclass
class ShelfEffect:
    sold: int = 0  # units customers took today
    auto: int = 0  # units the evening auto-order brought
    out: bool = False  # the shelf was empty after the day's sales


@dataclass
class OutletEffect:
    revenue: int = 0  # kopecks taken at the till today
    shelves: dict[str, ShelfEffect] = field(default_factory=dict)


def day_effects(session: Session, game: Game, day: int) -> dict[int, OutletEffect]:
    """What happened on each shelf during a closed day, read back from the journal.
    Only for the scene animation: sales, the auto-order and empty shelves."""
    effects = {o.id: OutletEffect() for o in game.outlets}
    rows = session.execute(
        select(Operation.outlet_id, Operation.type, Operation.source, Operation.amount, Operation.id, OperationLine)
        .join(OperationLine, OperationLine.operation_id == Operation.id, isouter=True)
        .where(
            Operation.game_id == game.id,
            Operation.day_number == day,
            Operation.type.in_((OperationType.SALE, OperationType.DELIVERY)),
        )
    ).all()
    counted_sales: set[int] = set()
    for outlet_id, op_type, source, amount, op_id, line in rows:
        effect = effects.setdefault(outlet_id, OutletEffect())
        if op_type == OperationType.SALE and op_id not in counted_sales:
            counted_sales.add(op_id)
            effect.revenue += amount
        if line is None:
            continue
        shelf = effect.shelves.setdefault(line.product_id, ShelfEffect())
        if op_type == OperationType.SALE:
            shelf.sold += -line.quantity
            shelf.out = shelf.out or line.stock_after == 0
        elif source == Source.AUTO:
            shelf.auto += line.quantity
    # A product nobody could buy has no sale line: it was empty all day if it is empty now
    # or the auto-order found it empty.
    for outlet in game.outlets:
        if outlet.opened_day > day:  # opened this evening, has not traded yet
            continue
        shelves = effects[outlet.id].shelves
        for item in outlet.stock_items:
            shelf = shelves.setdefault(item.product_id, ShelfEffect())
            if shelf.sold == 0 and (item.quantity - shelf.auto) == 0:
                shelf.out = True
    return effects


@dataclass
class AdaptRow:
    outlet: Outlet
    product: Product
    current: AdaptationParams
    initial: adaptation.AdaptParams

    def value(self, name: str) -> float:
        return self.current.forecast_level if name == "forecast" else getattr(self.current, name)

    def changed(self, name: str) -> bool:
        return name != "forecast" and self.value(name) != getattr(self.initial, name)


def adaptation_rows(game: Game) -> list[AdaptRow]:
    """Current adaptive values next to the initial ones from code."""
    return [
        AdaptRow(o, PRODUCTS_BY_ID[row.product_id], row, adaptation.initial_params(PRODUCTS_BY_ID[row.product_id]))
        for o in game.outlets
        for row in o.params
    ]


def load_accuracy(row: AdaptationParams) -> accuracy.Accuracy:
    return accuracy.Accuracy(row.acc_days, row.acc_abs_err, row.acc_err, row.acc_naive_abs, row.last_sales)


def accuracy_lines(game: Game) -> list[str]:
    """One line per outlet + product for the "Why" panel: MAE, bias, naive comparison."""
    several = len(game.outlets) > 1
    lines = []
    for outlet in game.outlets:
        for row in outlet.params:
            name = PRODUCTS_BY_ID[row.product_id].name
            lines.append(accuracy.summary(f"{outlet.name}, {name}" if several else name, load_accuracy(row)))
    return lines


def order_lines(game: Game) -> list[str]:
    """Last evening's auto-order per outlet + product, in plain words."""
    several = len(game.outlets) > 1
    return [
        f"{outlet.name}. {row.order_note}" if several else row.order_note
        for outlet in game.outlets
        for row in outlet.params
        if row.order_note
    ]


def why_log(session: Session, game_id: int, limit: int = 40) -> list[AdaptationLog]:
    return list(
        session.scalars(
            select(AdaptationLog).where(AdaptationLog.game_id == game_id).order_by(AdaptationLog.id.desc()).limit(limit)
        )
    )
