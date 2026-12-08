"""Stages kiosk -> shop -> chain: transition conditions, costs and what each stage changes.

A stage is reached at the end of a day when BOTH hold for the main outlet:
total revenue (all time) >= min_revenue and cash >= min_cash. The upgrade cost is then
paid from that cash (an UPGRADE operation, counted as an expense).
"""

from dataclasses import dataclass

from app.game.catalog import Product, products_for
from app.game.domain import OperationType, Source, Stage
from app.game.simulation import OpDraft, OutletState, post, fmt_rub


@dataclass(frozen=True)
class OutletProfile:
    name: str
    rent_per_day: int
    salary_per_day: int
    demand_factor: float  # multiplies every product's base demand


PROFILES = {
    Stage.KIOSK: OutletProfile("Ларёк у метро", 30_000, 0, 1.0),
    Stage.SHOP: OutletProfile("Магазин у метро", 60_000, 50_000, 1.8),
    # The second outlet, opened at the "chain" stage (outlet.kind == CHAIN).
    Stage.CHAIN: OutletProfile("Магазин в спальном районе", 50_000, 50_000, 1.5),
}
SECOND_OUTLET_START_CASH = 1_000_000  # 10 000 ₽ moved from the main outlet as working money


@dataclass(frozen=True)
class StageGoal:
    next_stage: Stage
    min_revenue: int  # all-time revenue of the game, kopecks
    min_cash: int  # cash of the main outlet, kopecks
    upgrade_cost: int  # paid on transition (expense)


GOALS = {
    Stage.KIOSK: StageGoal(Stage.SHOP, min_revenue=3_000_000, min_cash=1_500_000, upgrade_cost=1_000_000),
    Stage.SHOP: StageGoal(Stage.CHAIN, min_revenue=15_000_000, min_cash=5_000_000, upgrade_cost=3_000_000),
}


@dataclass(frozen=True)
class UpgradeCheck:
    goal: StageGoal | None  # None: already the last stage
    revenue: int
    cash: int

    @property
    def ready(self) -> bool:
        return self.goal is not None and self.revenue >= self.goal.min_revenue and self.cash >= self.goal.min_cash

    def missing(self) -> list[str]:
        """Human-readable list of what is still missing (empty when ready)."""
        if self.goal is None:
            return []
        out = []
        if self.revenue < self.goal.min_revenue:
            out.append(f"выручка ещё {fmt_rub(self.goal.min_revenue - self.revenue)}")
        if self.cash < self.goal.min_cash:
            out.append(f"касса ещё {fmt_rub(self.goal.min_cash - self.cash)}")
        return out


def check_upgrade(stage: Stage, total_revenue: int, main_cash: int) -> UpgradeCheck:
    return UpgradeCheck(GOALS.get(stage), total_revenue, main_cash)


def new_products(old: Stage, new: Stage) -> list[Product]:
    """Products that become available when moving from `old` to `new`."""
    had = {p.id for p in products_for(old)}
    return [p for p in products_for(new) if p.id not in had]


def pay_upgrade(main: OutletState, goal: StageGoal) -> list[OpDraft]:
    """Money side of a transition, from the main outlet. To the chain it also moves
    working money to the new outlet: a TRANSFER pair is zero-sum, not an expense."""
    label = "Переезд в магазин" if goal.next_stage == Stage.SHOP else "Открытие второй точки"
    ops = [post(main, OperationType.UPGRADE, Source.SYSTEM, -goal.upgrade_cost, label)]
    if goal.next_stage == Stage.CHAIN:
        ops.append(
            post(
                main,
                OperationType.TRANSFER,
                Source.SYSTEM,
                -SECOND_OUTLET_START_CASH,
                f"Оборотные деньги для «{PROFILES[Stage.CHAIN].name}»",
            )
        )
    return ops
