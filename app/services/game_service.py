"""Glue between the database and app/game: load state, call pure logic, save results."""

from collections.abc import Iterable
from random import Random

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.game import defaults, simulation
from app.game.catalog import PRODUCTS_BY_ID, Product, products_for
from app.game.domain import STAGE_LABELS, STAGE_UNLOCKS, EventKind, OperationType, Source, Stage
from app.game.progression import PROFILES, SECOND_OUTLET_START_CASH, check_upgrade, new_products, pay_upgrade
from app.game.simulation import EventDraft, GameError, OpDraft, OutletState, Rule, Shelf, fmt_rub
from app.models import AdaptationParams, Day, Game, GameEvent, Operation, OperationLine, Outlet, StockItem
from app.services.queries import EXPENSE_TYPES

DEMO_GAME_NAME = "Демо-игра"


def initial_params(product: Product) -> AdaptationParams:
    return AdaptationParams(
        product_id=product.id,
        rule_enabled=True,
        reorder_point=product.default_reorder_point,
        order_qty=product.default_order_qty,
        adaptive=True,
        forecast_level=float(product.base_demand),
        alpha=defaults.INITIAL_ALPHA,
        safety_stock=defaults.INITIAL_SAFETY_STOCK,
        override_weight=defaults.INITIAL_OVERRIDE_WEIGHT,
    )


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
    session.flush()

    _maybe_upgrade(session, game, day)
    report = _day_report(session, game, day, customers)
    _event(
        session,
        game,
        EventKind.INFO,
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
