"""Glue between the database and app/game: load state, call pure logic, save results."""

from collections.abc import Iterable
from dataclasses import dataclass
from random import Random

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.game import accuracy, adaptation, defaults, explain, simulation
from app.game.catalog import PRODUCTS_BY_ID, Product, products_for
from app.game.domain import STAGE_LABELS, STAGE_UNLOCKS, EventKind, OperationType, Source, Stage
from app.game.progression import PROFILES, SECOND_OUTLET_START_CASH, check_upgrade, new_products, pay_upgrade
from app.game.simulation import EventDraft, GameError, OpDraft, OutletState, Rule, Shelf, fmt_rub
from app.models import AdaptationLog, AdaptationParams, Day, Game, GameEvent, Operation, OperationLine, Outlet, StockItem
from app.services.queries import EXPENSE_TYPES, load_accuracy

DEMO_GAME_NAME = "Демо-игра"


def initial_params(product: Product) -> AdaptationParams:
    row = AdaptationParams(product_id=product.id, rule_enabled=True, adaptive=True)
    _store_params(row, adaptation.initial_params(product))
    row.override_weight = defaults.INITIAL_OVERRIDE_WEIGHT
    return row


def _load_params(row: AdaptationParams) -> adaptation.AdaptParams:
    return adaptation.AdaptParams(
        forecast=row.forecast_level,
        alpha=row.alpha,
        safety_stock=row.safety_stock,
        reorder_point=row.reorder_point,
        order_qty=row.order_qty,
        error_avg=row.error_avg,
        stockout_streak=row.stockout_streak,
        leftover_streak=row.leftover_streak,
    )


def _store_accuracy(row: AdaptationParams, a: accuracy.Accuracy) -> None:
    row.acc_days, row.acc_abs_err, row.acc_err, row.acc_naive_abs = a.days, a.abs_err, a.err, a.naive_abs
    row.last_sales = a.last_sales


def _store_params(row: AdaptationParams, p: adaptation.AdaptParams) -> None:
    row.forecast_level = p.forecast
    row.alpha = p.alpha
    row.safety_stock = p.safety_stock
    row.reorder_point = p.reorder_point
    row.order_qty = p.order_qty
    row.error_avg = p.error_avg
    row.stockout_streak = p.stockout_streak
    row.leftover_streak = p.leftover_streak


def create_game(session: Session, name: str, seed: int) -> Game:
    """New game: one kiosk with empty shelves and the start capital as the first journal entry."""
    game = Game(name=name, seed=seed, stage=Stage.KIOSK, current_day=1)
    profile = PROFILES[Stage.KIOSK]
    outlet = Outlet(
        name=profile.name,
        kind=Stage.KIOSK,
        cash=defaults.START_CASH,
        rent_per_day=profile.rent_per_day,
        opened_day=1,
    )
    game.outlets.append(outlet)
    _add_products(outlet, products_for(Stage.KIOSK))

    session.add(game)
    session.flush()  # assigns ids to game and outlet

    # The start capital is an operation too, so "cash == sum of the journal" holds from day 1.
    session.add(
        Operation(
            game_id=game.id,
            outlet_id=outlet.id,
            day_number=1,
            type=OperationType.OPENING,
            source=Source.SYSTEM,
            amount=defaults.START_CASH,
            cash_before=0,
            cash_after=defaults.START_CASH,
            note="Стартовый капитал",
        )
    )
    session.add(
        GameEvent(
            game_id=game.id,
            outlet_id=outlet.id,
            day_number=1,
            kind=EventKind.INFO,
            message="Вы открыли ларёк у метро. Полки пустые: начните с поставки.",
        )
    )
    session.commit()
    return game


def ensure_demo_game(session: Session, seed: int) -> None:
    """On an empty database, create the demo game (fixed seed => same demo every time)."""
    if session.scalar(select(Game.id).limit(1)) is None:
        create_game(session, DEMO_GAME_NAME, seed)


def get_current_game(session: Session) -> Game | None:
    return session.scalars(select(Game).order_by(Game.id.desc()).limit(1)).first()


# --- DB <-> pure game state -------------------------------------------------------------


def _add_products(outlet: Outlet, products: Iterable[Product]) -> None:
    for product in products:
        outlet.stock_items.append(StockItem(product_id=product.id, quantity=0, sell_price=product.base_price))
        outlet.params.append(initial_params(product))


def outlet_state(outlet: Outlet) -> OutletState:
    """Build the pure state the engine works on. The automation rule comes from
    AdaptationParams, so whatever adaptation changes there is what the engine applies."""
    profile = PROFILES[outlet.kind]
    return OutletState(
        outlet_id=outlet.id,
        name=outlet.name,
        cash=outlet.cash,
        rent_per_day=outlet.rent_per_day,
        salary_per_day=profile.salary_per_day,
        demand_factor=profile.demand_factor,
        shelves={i.product_id: Shelf(i.product_id, i.quantity, i.sell_price) for i in outlet.stock_items},
        rules={p.product_id: Rule(p.rule_enabled, p.reorder_point, p.order_qty) for p in outlet.params},
    )


def _write_back(outlet: Outlet, state: OutletState) -> None:
    outlet.cash = state.cash
    for item in outlet.stock_items:
        shelf = state.shelves[item.product_id]
        item.quantity = shelf.stock
        item.sell_price = shelf.price


def _record(session: Session, game: Game, day: int, ops: Iterable[OpDraft], events: Iterable[EventDraft] = ()) -> None:
    """Append drafts to the journal and the feed. Operations are only ever inserted."""
    for d in ops:
        session.add(
            Operation(
                game_id=game.id,
                outlet_id=d.outlet_id,
                day_number=day,
                type=d.type,
                source=d.source,
                amount=d.amount,
                cash_before=d.cash_before,
                cash_after=d.cash_after,
                note=d.note,
                lines=[
                    OperationLine(
                        product_id=line.product_id,
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        amount=line.amount,
                        stock_before=line.stock_before,
                        stock_after=line.stock_after,
                    )
                    for line in d.lines
                ],
            )
        )
    for e in events:
        session.add(GameEvent(game_id=game.id, outlet_id=e.outlet_id, day_number=day, kind=e.kind, message=e.message))


def _event(session: Session, game: Game, kind: EventKind, message: str, outlet_id: int | None = None) -> None:
    session.add(
        GameEvent(game_id=game.id, outlet_id=outlet_id, day_number=game.current_day, kind=kind, message=message)
    )


def _outlet(game: Game, outlet_id: int) -> Outlet:
    for outlet in game.outlets:
        if outlet.id == outlet_id:
            return outlet
    raise GameError("Такой точки нет")


# --- player actions (each one commits, or raises GameError and changes nothing) ---------


def buy_stock(session: Session, game: Game, outlet_id: int, product_id: str, qty: int) -> str:
    outlet = _outlet(game, outlet_id)
    state = outlet_state(outlet)
    op = simulation.buy(state, product_id, qty, note="Ручная закупка")
    _write_back(outlet, state)
    _record(session, game, game.current_day, [op])
    session.commit()
    product = PRODUCTS_BY_ID[product_id]
    line = op.lines[0]
    return (
        f"Поставка: {product.name} +{qty} шт. (склад {line.stock_before} → {line.stock_after}), "
        f"касса {fmt_rub(op.cash_before)} → {fmt_rub(op.cash_after)}"
    )


def change_price(session: Session, game: Game, outlet_id: int, product_id: str, price: int) -> str:
    outlet = _outlet(game, outlet_id)
    state = outlet_state(outlet)
    old = state.shelves[product_id].price if product_id in state.shelves else 0
    simulation.set_price(state, product_id, price)
    _write_back(outlet, state)
    message = f"Цена «{PRODUCTS_BY_ID[product_id].name}» в «{outlet.name}»: {fmt_rub(old)} → {fmt_rub(price)}"
    _event(session, game, EventKind.INFO, message, outlet.id)
    session.commit()
    return message


def withdraw_cash(session: Session, game: Game, outlet_id: int, amount: int) -> str:
    outlet = _outlet(game, outlet_id)
    state = outlet_state(outlet)
    op = simulation.withdraw(state, amount)
    _write_back(outlet, state)
    game.owner_withdrawn += amount
    _record(session, game, game.current_day, [op])
    message = (
        f"Владелец забрал {fmt_rub(amount)} из «{outlet.name}»: касса {fmt_rub(op.cash_before)} → "
        f"{fmt_rub(op.cash_after)}, в кармане {fmt_rub(game.owner_withdrawn)}. Это не расход магазина."
    )
    _event(session, game, EventKind.INFO, message, outlet.id)
    session.commit()
    return message


def next_day(session: Session, game: Game) -> str:
    """Close the current day: every outlet trades, pays costs and runs its automation;
    then the stage check and the daily report. Same seed + same actions = same day."""
    day = game.current_day
    customers = 0
    for outlet in list(game.outlets):
        state = outlet_state(outlet)
        # One RNG per (game, day, outlet): a day never depends on how many days were simulated before.
        result = simulation.simulate_day(state, day, Random(f"{game.seed}:{day}:{outlet.id}"))
        _write_back(outlet, state)
        _record(session, game, day, result.ops, result.events)
        customers += result.customers
        ordered: dict[str, int] = {}
        for op in result.ops:
            if op.source == Source.AUTO:
                for line in op.lines:
                    ordered[line.product_id] = ordered.get(line.product_id, 0) + line.quantity
        _adapt(session, game, outlet, day, result.products, ordered)
    session.flush()

    _maybe_upgrade(session, game, day)
    report = _day_report(session, game, day, customers)
    _event(
        session,
        game,
        EventKind.SALES,
        f"День {day} закрыт: {customers} покупателей, выручка {fmt_rub(report.revenue)}, "
        f"закупки {fmt_rub(report.purchases)}, расходы {fmt_rub(report.expenses)}, "
        f"результат {fmt_rub(report.profit)}.",
    )
    game.current_day += 1
    session.commit()
    return f"День {day} закрыт. Результат дня: {fmt_rub(report.profit)}"


def _day_report(session: Session, game: Game, day: int, customers: int) -> Day:
    sums = dict(
        session.execute(
            select(Operation.type, func.sum(Operation.amount))
            .where(Operation.game_id == game.id, Operation.day_number == day)
            .group_by(Operation.type)
        ).all()
    )
    revenue = sums.get(OperationType.SALE, 0)
    purchases = -sums.get(OperationType.DELIVERY, 0)
    expenses = -sum(sums.get(t, 0) for t in EXPENSE_TYPES)
    report = Day(
        game_id=game.id,
        day_number=day,
        customers=customers,
        revenue=revenue,
        purchases=purchases,
        expenses=expenses,
        profit=revenue - purchases - expenses,
    )
    session.add(report)
    return report


def last_day_report(session: Session, game: Game) -> Day | None:
    """The report of the day that was closed last (for the receipt)."""
    return session.scalars(
        select(Day).where(Day.game_id == game.id).order_by(Day.day_number.desc()).limit(1)
    ).first()


def onboarding_step(session: Session, game: Game) -> int | None:
    """First-day hint: 1 = buy stock, 2 = close the day. None after day 1."""
    if game.current_day != 1:
        return None
    bought = session.scalar(
        select(Operation.id).where(Operation.game_id == game.id, Operation.type == OperationType.DELIVERY).limit(1)
    )
    return 2 if bought else 1


def total_revenue(session: Session, game: Game) -> int:
    return session.scalar(
        select(func.coalesce(func.sum(Operation.amount), 0)).where(
            Operation.game_id == game.id, Operation.type == OperationType.SALE
        )
    )


def upgrade_status(session: Session, game: Game):
    """Progress towards the next stage, for the screen."""
    return check_upgrade(game.stage, total_revenue(session, game), game.outlets[0].cash)


def _maybe_upgrade(session: Session, game: Game, day: int) -> None:
    """Automatic stage transition at the end of the day, when the goal is reached."""
    check = upgrade_status(session, game)
    if not check.ready:
        return
    goal = check.goal
    main = game.outlets[0]
    state = outlet_state(main)
    ops = pay_upgrade(state, goal)
    _write_back(main, state)
    _record(session, game, day, ops)
    old_stage, game.stage = game.stage, goal.next_stage

    if goal.next_stage == Stage.SHOP:
        profile = PROFILES[Stage.SHOP]
        main.kind, main.name, main.rent_per_day = Stage.SHOP, profile.name, profile.rent_per_day
        added = new_products(old_stage, Stage.SHOP)
        _add_products(main, added)
        details = (
            f"новые товары: {', '.join(p.name for p in added)}; покупателей ×{profile.demand_factor:g}; "
            f"аренда {fmt_rub(profile.rent_per_day)}/день, продавец {fmt_rub(profile.salary_per_day)}/день"
        )
    else:
        profile = PROFILES[Stage.CHAIN]
        second = Outlet(name=profile.name, kind=Stage.CHAIN, cash=0, rent_per_day=profile.rent_per_day, opened_day=day + 1)
        game.outlets.append(second)
        _add_products(second, products_for(Stage.CHAIN))
        session.flush()  # id for the new outlet
        transfer = simulation.post(
            outlet_state(second),
            OperationType.TRANSFER,
            Source.SYSTEM,
            SECOND_OUTLET_START_CASH,
            f"Оборотные деньги от «{main.name}»",
        )
        second.cash = transfer.cash_after
        _record(session, game, day, [transfer])
        details = f"открыта точка «{second.name}» с {fmt_rub(SECOND_OUTLET_START_CASH)} оборотных денег"

    _record(
        session,
        game,
        day,
        [],
        [
            EventDraft(
                main.id,
                EventKind.STAGE,
                f"🎉 Новая стадия: {STAGE_LABELS[game.stage]}! Цель выполнена (выручка {fmt_rub(check.revenue)}, "
                f"касса {fmt_rub(check.cash)}), за расширение заплачено {fmt_rub(goal.upgrade_cost)}; {details}. "
                f"Открыто: {STAGE_UNLOCKS[game.stage]}.",
            )
        ],
    )


# --- adaptation ---------------------------------------------------------------------------------


def _manual_purchases(session: Session, outlet_id: int, day: int) -> dict[str, int]:
    """Units the player bought by hand today, per product (the manual-override signal)."""
    return dict(
        session.execute(
            select(OperationLine.product_id, func.sum(OperationLine.quantity))
            .join(Operation)
            .where(
                Operation.outlet_id == outlet_id,
                Operation.day_number == day,
                Operation.type == OperationType.DELIVERY,
                Operation.source == Source.MANUAL,
            )
            .group_by(OperationLine.product_id)
        ).all()
    )


def _adapt(
    session: Session, game: Game, outlet: Outlet, day: int, products: list[simulation.ProductDay], ordered: dict[str, int]
) -> None:
    """After the day: learn from it. New values only affect the next auto-orders."""
    manual = _manual_purchases(session, outlet.id, day)
    rows = {row.product_id: row for row in outlet.params}
    changed = 0
    for d in products:
        row = rows[d.product_id]
        facts = adaptation.DayFacts(
            product=PRODUCTS_BY_ID[d.product_id].name,
            demand=d.demand,
            lost=d.lost,
            leftover=d.leftover,
            manual_qty=manual.get(d.product_id, 0),
            rule_enabled=row.rule_enabled,
            manual_weight=row.override_weight,
        )
        # This evening's auto-order used the values from before today's adaptation: explain it with them.
        row.order_note = explain.order_breakdown(
            facts.product,
            forecast=row.forecast_level,
            safety_stock=row.safety_stock,
            leftover=d.leftover,
            reorder_point=row.reorder_point,
            order_qty=row.order_qty,
            ordered=ordered.get(d.product_id, 0),
            rule_enabled=row.rule_enabled,
        )
        # Score yesterday evening's forecast against today's sales before learning from them.
        _store_accuracy(row, accuracy.score_day(load_accuracy(row), row.forecast_level, facts.sold, facts.censored))
        new, changes = adaptation.adapt_day(_load_params(row), facts, adaptive=row.adaptive)
        _store_params(row, new)
        row.updated_on_day = day
        for c in changes:
            session.add(_log_row(game, outlet.id, d.product_id, day, c))
        changed += len(changes)
    if changed:
        _record(
            session,
            game,
            day,
            [],
            [EventDraft(outlet.id, EventKind.ADAPTATION, f"Адаптация «{outlet.name}»: {changed} изм. параметров, см. панель «Почему».")],
        )


def _log_row(game: Game, outlet_id: int, product_id: str, day: int, c: adaptation.Change) -> AdaptationLog:
    return AdaptationLog(
        game_id=game.id,
        outlet_id=outlet_id,
        product_id=product_id,
        day_number=day,
        param=c.param,
        old_value=c.old,
        new_value=c.new,
        signal=c.signal.value,
        reason=c.reason,
    )


ADAPTIVE_FIELDS = ("forecast", "alpha", "safety_stock", "reorder_point", "order_qty")


def configure_rule(
    session: Session, game: Game, outlet_id: int, product_id: str, enabled: bool, reorder_point: int, order_qty: int
) -> str:
    """The player sets the auto-order rule by hand. It becomes the new base for adaptation."""
    outlet = _outlet(game, outlet_id)
    row = next((r for r in outlet.params if r.product_id == product_id), None)
    if row is None:
        raise GameError("Этот товар ещё не продаётся в этой точке")
    product = PRODUCTS_BY_ID[product_id]
    setting = adaptation.ManualSetting(product.name, row.rule_enabled, enabled, reorder_point, order_qty)
    new, changes = adaptation.apply_manual_setting(_load_params(row), setting)
    if not changes:
        return f"Правило «{product.name}» не изменилось"
    _store_params(row, new)
    row.rule_enabled = enabled
    for c in changes:
        session.add(_log_row(game, outlet.id, product_id, game.current_day, c))
    session.commit()
    return "; ".join(c.reason for c in changes)


def reset_adaptation(session: Session, game: Game) -> str:
    """Restore every outlet+product to the initial values from code. Logged as signal "reset".
    Past operations are not touched."""
    count = 0
    for outlet in game.outlets:
        for row in outlet.params:
            product = PRODUCTS_BY_ID[row.product_id]
            old, initial = _load_params(row), adaptation.initial_params(product)
            for name in ADAPTIVE_FIELDS:
                before, after = getattr(old, name), getattr(initial, name)
                if before != after:
                    change = adaptation.Change(
                        product.name, name, before, after, adaptation.Signal.RESET, "сброс адаптации к исходным значениям из кода"
                    )
                    session.add(_log_row(game, outlet.id, row.product_id, game.current_day, change))
                    count += 1
            _store_params(row, initial)
            row.override_weight = defaults.INITIAL_OVERRIDE_WEIGHT
            # A new forecast starts a new score; yesterday's sales are still a fact.
            _store_accuracy(row, accuracy.Accuracy(last_sales=row.last_sales))
    message = f"Адаптация сброшена: {count} параметров вернулись к исходным значениям." if count else "Адаптация уже в исходном состоянии."
    _event(session, game, EventKind.ADAPTATION, message)
    session.commit()
    return message


@dataclass
class ParamDiff:
    outlet: str
    product: Product
    before: adaptation.AdaptParams | None  # None: the product/outlet appeared during the run
    after: adaptation.AdaptParams

    def changed(self, name: str) -> bool:
        return self.before is None or getattr(self.before, name) != getattr(self.after, name)


@dataclass
class SimSummary:
    first_day: int
    last_day: int
    stage_before: Stage
    stage_after: Stage
    revenue: int
    profit: int
    params: list[ParamDiff]
    by_signal: list[tuple[str, int]]  # (signal label, number of changes), most frequent first
    reasons: list[str]  # latest reason per changed (product, param)


def _snapshot(game: Game) -> dict[tuple[int, str], adaptation.AdaptParams]:
    return {(o.id, row.product_id): _load_params(row) for o in game.outlets for row in o.params}


def simulate_days(session: Session, game: Game, days: int) -> SimSummary:
    """Fast-forward `days` days (same as pressing "Next day") and summarise what adapted."""
    if not 1 <= days <= 365:
        raise GameError("Можно симулировать от 1 до 365 дней")
    before, stage_before, first_day = _snapshot(game), game.stage, game.current_day
    for _ in range(days):
        next_day(session, game)
    last_day = game.current_day - 1

    reports = session.scalars(
        select(Day).where(Day.game_id == game.id, Day.day_number.between(first_day, last_day))
    ).all()
    logs = session.scalars(
        select(AdaptationLog)
        .where(
            AdaptationLog.game_id == game.id,
            AdaptationLog.day_number.between(first_day, last_day),
            AdaptationLog.signal != adaptation.Signal.RESET.value,
        )
        .order_by(AdaptationLog.id)
    ).all()

    counts: dict[str, int] = {}
    latest: dict[tuple[int, str, str], AdaptationLog] = {}
    for log in logs:
        label = adaptation.SIGNAL_LABELS[adaptation.Signal(log.signal)]
        counts[label] = counts.get(label, 0) + 1
        latest[(log.outlet_id, log.product_id, log.param)] = log
    newest = sorted(latest.values(), key=lambda log: log.id, reverse=True)[:8]

    diffs = [
        ParamDiff(o.name, PRODUCTS_BY_ID[row.product_id], before.get((o.id, row.product_id)), _load_params(row))
        for o in game.outlets
        for row in o.params
    ]
    return SimSummary(
        first_day=first_day,
        last_day=last_day,
        stage_before=stage_before,
        stage_after=game.stage,
        revenue=sum(r.revenue for r in reports),
        profit=sum(r.profit for r in reports),
        params=diffs,
        by_signal=sorted(counts.items(), key=lambda kv: -kv[1]),
        reasons=[f"день {log.day_number}: {log.reason}" for log in newest],
    )
