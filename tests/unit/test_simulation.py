from random import Random

import pytest

from app.game.catalog import PRODUCTS_BY_ID
from app.game.demand import expected_demand, sample_demand, weekday_factor
from app.game.domain import EventKind, OperationType, Source
from app.game.simulation import GameError, OutletState, Rule, Shelf, auto_order, buy, set_price, simulate_day, withdraw

WATER = PRODUCTS_BY_ID["water"]  # unit cost 25 ₽, price 50 ₽


def make_state(cash=500_000, stock=0, rule=None, rent=30_000, salary=0) -> OutletState:
    return OutletState(
        outlet_id=1,
        name="Ларёк",
        cash=cash,
        rent_per_day=rent,
        salary_per_day=salary,
        demand_factor=1.0,
        shelves={"water": Shelf("water", stock, WATER.base_price)},
        rules={"water": rule} if rule else {},
    )


def assert_journal_matches(state: OutletState, start_cash: int, start_stock: int, ops) -> None:
    """The core invariant: cash and stock equal the start plus the sum of the journal."""
    assert state.cash == start_cash + sum(op.amount for op in ops)
    for op in ops:
        assert op.cash_after == op.cash_before + op.amount
    assert state.shelves["water"].stock == start_stock + sum(line.quantity for op in ops for line in op.lines)


# --- demand -------------------------------------------------------------------


def test_expected_demand_at_base_price_on_a_weekday():
    assert expected_demand(12, 5000, 5000, 1.0, day_number=1) == 12


def test_higher_price_lowers_demand():
    assert expected_demand(12, 5000, 10000, 1.0, 1) < expected_demand(12, 5000, 5000, 1.0, 1)


def test_weekend_is_busier():
    assert weekday_factor(6) == weekday_factor(7) > weekday_factor(1)
    assert weekday_factor(8) == 1.0


def test_sample_demand_is_seeded_and_never_negative():
    a = [sample_demand(3.0, Random(7)) for _ in range(5)]
    b = [sample_demand(3.0, Random(7)) for _ in range(5)]
    assert a == b
    rng = Random(1)
    assert all(sample_demand(0.5, rng) >= 0 for _ in range(500))
    assert sample_demand(0, rng) == 0


# --- buying, prices, withdrawal ----------------------------------------------------


def test_buy_moves_stock_up_and_cash_down():
    state = make_state(cash=100_000)
    op = buy(state, "water", 10)
    assert op.type == OperationType.DELIVERY and op.source == Source.MANUAL
    assert op.amount == -25_000
    assert (op.cash_before, op.cash_after) == (100_000, 75_000)
    assert (op.lines[0].stock_before, op.lines[0].stock_after) == (0, 10)
    assert state.cash == 75_000 and state.shelves["water"].stock == 10


def test_manual_buy_without_enough_cash_is_rejected_and_changes_nothing():
    state = make_state(cash=10_000)
    with pytest.raises(GameError, match="Не хватает денег.*максимум 4 шт"):
        buy(state, "water", 5)
    assert state.cash == 10_000 and state.shelves["water"].stock == 0


@pytest.mark.parametrize("qty", [0, -3])
def test_buy_needs_positive_quantity(qty):
    with pytest.raises(GameError):
        buy(make_state(), "water", qty)


def test_buy_unknown_product_for_this_outlet():
    with pytest.raises(GameError, match="не продаётся"):
        buy(make_state(), "coffee", 1)


def test_set_price():
    state = make_state()
    set_price(state, "water", 6000)
    assert state.shelves["water"].price == 6000
    with pytest.raises(GameError):
        set_price(state, "water", 0)


def test_withdraw_takes_cash_out_but_not_more_than_there_is():
    state = make_state(cash=50_000)
    op = withdraw(state, 20_000)
    assert op.type == OperationType.WITHDRAWAL and op.amount == -20_000 and state.cash == 30_000
    with pytest.raises(GameError, match="Нельзя вывести"):
        withdraw(state, 30_001)
    with pytest.raises(GameError):
        withdraw(state, 0)


# --- automation rule ---------------------------------------------------------------


def test_auto_order_fires_below_reorder_point():
    state = make_state(stock=5, rule=Rule(True, reorder_point=8, order_qty=30))
    op, event = auto_order(state, "water")
    assert op.source == Source.AUTO and op.lines[0].quantity == 30
    assert event.kind == EventKind.AUTOMATION and "5 < 8" in event.message
    assert state.shelves["water"].stock == 35


@pytest.mark.parametrize("rule", [Rule(True, 8, 30), Rule(False, 100, 30)])
def test_auto_order_stays_quiet_when_stock_is_enough_or_rule_is_off(rule):
    state = make_state(stock=8, rule=rule)
    assert auto_order(state, "water") == (None, None)


def test_auto_order_is_cut_to_affordable_quantity():
    state = make_state(cash=2_600 * 4, stock=0, rule=Rule(True, 8, 30))  # enough for 4 units
    op, event = auto_order(state, "water")
    assert op.lines[0].quantity == 4
    assert event.kind == EventKind.WARNING and "урезан с 30" in event.message


def test_auto_order_is_skipped_with_no_money():
    state = make_state(cash=2_000, stock=0, rule=Rule(True, 8, 30))
    op, event = auto_order(state, "water")
    assert op is None and "пропущен" in event.message
    assert state.cash == 2_000


# --- the day ---------------------------------------------------------------------------


def test_cannot_sell_more_than_in_stock():
    state = make_state(stock=3)
    state.demand_factor = 5.0  # far more customers than units
    result = simulate_day(state, 1, Random(1))
    day = result.products[0]
    assert day.sold == 3 and day.lost == day.demand - 3 and day.leftover == 0
    assert state.shelves["water"].stock == 0
    assert any(e.kind == EventKind.STOCK_OUT and "закончился" in e.message for e in result.events)


def test_empty_shelf_sells_nothing_but_rent_is_paid():
    state = make_state(cash=100_000, stock=0)
    result = simulate_day(state, 1, Random(1))
    assert [op.type for op in result.ops] == [OperationType.RENT]
    assert state.cash == 70_000


def test_day_is_deterministic_for_the_same_seed():
    a, b = make_state(stock=50), make_state(stock=50)
    ra, rb = simulate_day(a, 3, Random(42)), simulate_day(b, 3, Random(42))
    assert ra.ops == rb.ops and a == b


def test_salary_and_negative_cash_warning():
    state = make_state(cash=10_000, rent=30_000, salary=50_000)
    result = simulate_day(state, 1, Random(1))
    assert result.total(OperationType.RENT, OperationType.SALARY) == -80_000
    assert state.cash == -70_000
    assert any(e.kind == EventKind.WARNING and "в минусе" in e.message for e in result.events)


def test_many_days_keep_cash_and_stock_equal_to_the_journal():
    state = make_state(cash=500_000, stock=0, rule=Rule(True, 8, 30))
    ops = [buy(state, "water", 20)]
    rng = Random(2026)
    for day in range(1, 61):
        result = simulate_day(state, day, rng)
        ops += result.ops
        if day % 10 == 0:
            ops.append(withdraw(state, max(1, state.cash // 4)))
    assert_journal_matches(state, 500_000, 0, ops)
    assert any(op.source == Source.AUTO for op in ops)
    # Sales lines: stock goes down and money comes in at the shelf price.
    sale = next(op for op in ops if op.type == OperationType.SALE)
    assert sale.amount == sum(line.amount for line in sale.lines) > 0
