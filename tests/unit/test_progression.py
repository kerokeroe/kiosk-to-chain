from app.game.domain import OperationType, Stage
from app.game.progression import GOALS, SECOND_OUTLET_START_CASH, check_upgrade, new_products, pay_upgrade
from app.game.simulation import OutletState


def test_not_ready_lists_what_is_missing():
    check = check_upgrade(Stage.KIOSK, total_revenue=1_000_000, main_cash=2_000_000)
    assert not check.ready
    assert check.missing() == ["выручка ещё 20 000 ₽"]


def test_ready_when_revenue_and_cash_are_reached():
    goal = GOALS[Stage.KIOSK]
    assert check_upgrade(Stage.KIOSK, goal.min_revenue, goal.min_cash).ready


def test_chain_is_the_last_stage():
    check = check_upgrade(Stage.CHAIN, 10**12, 10**12)
    assert check.goal is None and not check.ready and check.missing() == []


def test_shop_unlocks_milk_and_coffee():
    assert [p.id for p in new_products(Stage.KIOSK, Stage.SHOP)] == ["milk", "coffee"]
    assert new_products(Stage.SHOP, Stage.CHAIN) == []


def test_min_cash_covers_what_the_upgrade_takes():
    assert GOALS[Stage.KIOSK].min_cash >= GOALS[Stage.KIOSK].upgrade_cost
    assert GOALS[Stage.SHOP].min_cash >= GOALS[Stage.SHOP].upgrade_cost + SECOND_OUTLET_START_CASH


def test_pay_upgrade_to_chain_is_expense_plus_transfer():
    main = OutletState(1, "Магазин", cash=6_000_000, rent_per_day=0, salary_per_day=0, demand_factor=1, shelves={})
    ops = pay_upgrade(main, GOALS[Stage.SHOP])
    assert [op.type for op in ops] == [OperationType.UPGRADE, OperationType.TRANSFER]
    assert main.cash == 6_000_000 - GOALS[Stage.SHOP].upgrade_cost - SECOND_OUTLET_START_CASH
