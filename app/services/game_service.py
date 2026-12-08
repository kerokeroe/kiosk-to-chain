"""Glue between the database and app/game: load state, call pure logic, save results."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.game import defaults
from app.game.catalog import Product, products_for
from app.game.domain import EventKind, OperationType, Source, Stage
from app.models import AdaptationParams, Game, GameEvent, Operation, Outlet, StockItem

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
    outlet = Outlet(
        name="Ларёк у метро",
        kind=Stage.KIOSK,
        cash=defaults.START_CASH,
        rent_per_day=defaults.KIOSK_RENT_PER_DAY,
        opened_day=1,
    )
    game.outlets.append(outlet)

    for product in products_for(Stage.KIOSK):
        outlet.stock_items.append(StockItem(product_id=product.id, quantity=0, sell_price=product.base_price))
        outlet.params.append(initial_params(product))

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
