"""Database tables. Money columns are integer kopecks."""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.game.domain import EventKind, OperationType, Source, Stage


def _now() -> datetime:
    return datetime.now(UTC)


def _enum(enum_cls: type[StrEnum]) -> Enum:
    # Store the enum value ("delivery"), as plain text: readable in the DB file.
    return Enum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda cls: [member.value for member in cls],
    )


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    stage: Mapped[Stage] = mapped_column(_enum(Stage), default=Stage.KIOSK)
    current_day: Mapped[int] = mapped_column(default=1)
    seed: Mapped[int]
    # Money the owner took out. Never part of outlet cash or expenses.
    owner_withdrawn: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    outlets: Mapped[list["Outlet"]] = relationship(
        back_populates="game", order_by="Outlet.id", cascade="all, delete-orphan"
    )


class Outlet(Base):
    """One store location. Cash is kept per outlet."""

    __tablename__ = "outlets"

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[Stage] = mapped_column(_enum(Stage))
    cash: Mapped[int] = mapped_column(default=0)
    rent_per_day: Mapped[int]
    opened_day: Mapped[int]

    game: Mapped[Game] = relationship(back_populates="outlets")
    stock_items: Mapped[list["StockItem"]] = relationship(
        back_populates="outlet", order_by="StockItem.id", cascade="all, delete-orphan"
    )
    params: Mapped[list["AdaptationParams"]] = relationship(
        back_populates="outlet", order_by="AdaptationParams.id", cascade="all, delete-orphan"
    )


class StockItem(Base):
    __tablename__ = "stock_items"
    __table_args__ = (UniqueConstraint("outlet_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    outlet_id: Mapped[int] = mapped_column(ForeignKey("outlets.id"))
    product_id: Mapped[str] = mapped_column(String(30))  # key in game.catalog.PRODUCTS_BY_ID
    quantity: Mapped[int] = mapped_column(default=0)
    sell_price: Mapped[int]

    outlet: Mapped[Outlet] = relationship(back_populates="stock_items")


class Day(Base):
    """Daily report, stored so the history doesn't need recomputing."""

    __tablename__ = "days"
    __table_args__ = (UniqueConstraint("game_id", "day_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    day_number: Mapped[int]
    customers: Mapped[int] = mapped_column(default=0)
    revenue: Mapped[int] = mapped_column(default=0)
    purchases: Mapped[int] = mapped_column(default=0)
    expenses: Mapped[int] = mapped_column(default=0)
    profit: Mapped[int] = mapped_column(default=0)


class Operation(Base):
    """Journal header. Append-only: rows are never updated or deleted."""

    __tablename__ = "operations"
    __table_args__ = (
        Index("ix_operations_game_day", "game_id", "day_number"),
        Index("ix_operations_outlet_type", "outlet_id", "type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    outlet_id: Mapped[int] = mapped_column(ForeignKey("outlets.id"))
    day_number: Mapped[int]
    type: Mapped[OperationType] = mapped_column(_enum(OperationType))
    source: Mapped[Source] = mapped_column(_enum(Source))
    amount: Mapped[int]  # signed change of outlet cash
    cash_before: Mapped[int]
    cash_after: Mapped[int]
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)

    outlet: Mapped[Outlet] = relationship()
    lines: Mapped[list["OperationLine"]] = relationship(
        back_populates="operation", order_by="OperationLine.id", cascade="all, delete-orphan"
    )


class OperationLine(Base):
    """One product inside an operation (a delivery or a receipt can hold several)."""

    __tablename__ = "operation_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    operation_id: Mapped[int] = mapped_column(ForeignKey("operations.id"), index=True)
    product_id: Mapped[str] = mapped_column(String(30))
    quantity: Mapped[int]  # signed change of stock
    unit_price: Mapped[int]
    amount: Mapped[int]
    stock_before: Mapped[int]
    stock_after: Mapped[int]

    operation: Mapped[Operation] = relationship(back_populates="lines")


class GameEvent(Base):
    """Event feed: automation fired, stage reached, order skipped, etc."""

    __tablename__ = "game_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"), index=True)
    outlet_id: Mapped[int | None] = mapped_column(ForeignKey("outlets.id"))
    day_number: Mapped[int]
    kind: Mapped[EventKind] = mapped_column(_enum(EventKind))
    message: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=_now)


class AdaptationParams(Base):
    """Current automation rule + adaptive values for one outlet and product."""

    __tablename__ = "adaptation_params"
    __table_args__ = (UniqueConstraint("outlet_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    outlet_id: Mapped[int] = mapped_column(ForeignKey("outlets.id"))
    product_id: Mapped[str] = mapped_column(String(30))
    # Player's rule: "when stock < reorder_point, order order_qty".
    rule_enabled: Mapped[bool] = mapped_column(default=True)
    reorder_point: Mapped[int]
    order_qty: Mapped[int]
    adaptive: Mapped[bool] = mapped_column(default=True)  # let adaptation tune the rule
    # Adaptive values (floats are fine: these are not money).
    forecast_level: Mapped[float]
    alpha: Mapped[float]
    safety_stock: Mapped[float]
    override_weight: Mapped[float]
    # Memory of recent days that the rules need (see game/adaptation.py).
    error_avg: Mapped[float] = mapped_column(default=0.25)
    stockout_streak: Mapped[int] = mapped_column(default=0)
    leftover_streak: Mapped[int] = mapped_column(default=0)
    updated_on_day: Mapped[int] = mapped_column(default=0)
    # Forecast accuracy, see game/accuracy.py: sums over the scored days.
    acc_days: Mapped[int] = mapped_column(default=0)
    acc_abs_err: Mapped[float] = mapped_column(default=0.0)
    acc_err: Mapped[float] = mapped_column(default=0.0)
    acc_naive_abs: Mapped[float] = mapped_column(default=0.0)
    last_sales: Mapped[int | None] = mapped_column(default=None)
    # Last evening's auto-order in plain words (game/explain.py), shown in the "Why" panel.
    order_note: Mapped[str] = mapped_column(String(300), default="")

    outlet: Mapped[Outlet] = relationship(back_populates="params")


class AdaptationLog(Base):
    """The "Why" panel: every adaptation change with the data that caused it."""

    __tablename__ = "adaptation_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"), index=True)
    outlet_id: Mapped[int] = mapped_column(ForeignKey("outlets.id"))
    product_id: Mapped[str] = mapped_column(String(30))
    day_number: Mapped[int]
    param: Mapped[str] = mapped_column(String(40))
    old_value: Mapped[float]
    new_value: Mapped[float]
    signal: Mapped[str] = mapped_column(String(40))  # stock_out / leftovers / forecast_error / manual_override / reset
    reason: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=_now)
