from dataclasses import replace
from random import Random

import pytest

from app.game.adaptation import (
    ALPHA_MAX,
    ALPHA_MIN,
    MIN_REORDER_POINT,
    MIN_SAFETY_STOCK,
    REORDER_DEADBAND,
    AdaptParams,
    DayFacts,
    ManualSetting,
    Signal,
    adapt_alpha,
    adapt_day,
    adapt_order_qty,
    adapt_reorder_point,
    adapt_safety_stock,
    apply_manual_setting,
    initial_params,
    update_forecast,
)
from app.game.catalog import PRODUCTS_BY_ID
from app.game.defaults import INITIAL_ALPHA, INITIAL_SAFETY_STOCK
from app.game.simulation import GameError, OutletState, Rule, Shelf, simulate_day

WATER = PRODUCTS_BY_ID["water"]


def params(**kw) -> AdaptParams:
    base = AdaptParams(forecast=12.0, alpha=0.3, safety_stock=2.0, reorder_point=14, order_qty=30, error_avg=0.25)
    return replace(base, **kw)


def facts(**kw) -> DayFacts:
    base = DayFacts(product="Вода", demand=12, lost=0, leftover=10)
    return replace(base, **kw)


def assert_unchanged(result, before):
    new, changes = result
    assert new == before and changes == []


# --- forecast (data step) ------------------------------------------------------------------


def test_forecast_moves_by_alpha_of_the_surprise():
    new, changes = update_forecast(params(forecast=10.0, alpha=0.3), facts(demand=20))
    assert new.forecast == 13.0  # 10 + 0.3 x (20 - 10)
    assert changes == []


def test_error_is_averaged_over_several_days():
    p, _ = update_forecast(params(forecast=10.0, error_avg=0.25), facts(demand=20))  # today's error 100%
    assert p.error_avg == 0.4  # 0.8 x 0.25 + 0.2 x 1.0


def test_forecast_unchanged_when_demand_equals_forecast():
    new, _ = update_forecast(params(forecast=12.0), facts(demand=12))
    assert new.forecast == 12.0


def test_forecast_learns_from_sales_not_from_lost_customers():
    new, _ = update_forecast(params(forecast=10.0), facts(demand=15, lost=0, leftover=5))
    assert new.forecast == 11.5  # sold 15: 10 + 0.3 x (15 - 10)


def test_stockout_day_with_sales_below_forecast_leaves_forecast_and_error_alone():
    # 6 on the shelf, all sold, 6 more customers left: demand >= 6, true value unknown.
    p = params(forecast=10.0, error_avg=0.25)
    new, _ = update_forecast(p, facts(demand=12, lost=6, leftover=0))
    assert new.forecast == 10.0  # plain smoothing on sales would give 10 + 0.3 x (6 - 10) = 8.8
    assert new.error_avg == 0.25  # the day's error is unknown, so it does not count


def test_stockout_day_with_sales_above_forecast_pushes_forecast_up():
    new, _ = update_forecast(params(forecast=10.0, error_avg=0.25), facts(demand=13, lost=2, leftover=0))
    assert new.forecast == 10.3  # sold 11 >= demand floor: 10 + 0.3 x (11 - 10)
    assert new.error_avg == 0.25


def test_shelf_emptied_exactly_counts_as_censored():
    new, _ = update_forecast(params(forecast=10.0), facts(demand=7, lost=0, leftover=0))
    assert new.forecast == 10.0  # sold 7 with an empty shelf: maybe more wanted


def test_repeated_stockouts_do_not_drag_the_forecast_down():
    p = params(forecast=10.0)
    for _ in range(10):
        p, _ = update_forecast(p, facts(demand=12, lost=6, leftover=0))
    assert p.forecast == 10.0  # plain smoothing on sales would sink towards 6


def test_streaks_count_stockouts_and_leftovers():
    p, _ = update_forecast(params(stockout_streak=1), facts(lost=3))
    assert (p.stockout_streak, p.leftover_streak) == (2, 0)
    p, _ = update_forecast(params(leftover_streak=1), facts(leftover=30))  # 30 >= 2 x 12
    assert (p.stockout_streak, p.leftover_streak) == (0, 2)


# --- rule: alpha ----------------------------------------------------------------------------------


def test_alpha_goes_up_on_big_forecast_error():
    new, [c] = adapt_alpha(params(alpha=0.3, error_avg=0.5), facts())
    assert new.alpha == 0.35 and c.signal == Signal.FORECAST_ERROR
    assert c.reason.startswith("Вода: alpha была 0.30 стала 0.35") and "50,0%" in c.reason


def test_alpha_reason_never_reads_equal_numbers_as_greater():
    _, [c] = adapt_alpha(params(alpha=0.3, error_avg=0.401), facts())
    assert "средняя ошибка 40,1% > 40%" in c.reason


def test_alpha_goes_down_on_small_forecast_error():
    new, _ = adapt_alpha(params(alpha=0.3, error_avg=0.05), facts())
    assert new.alpha == 0.25


def test_alpha_unchanged_without_signal():
    p = params(error_avg=0.25)
    assert_unchanged(adapt_alpha(p, facts()), p)


@pytest.mark.parametrize("error, bound", [(0.9, ALPHA_MAX), (0.0, ALPHA_MIN)])
def test_alpha_stays_in_bounds_after_many_days(error, bound):
    p = params(error_avg=error)
    for _ in range(50):
        p, _ = adapt_alpha(p, facts())
    assert p.alpha == bound
    assert_unchanged(adapt_alpha(p, facts()), p)  # at the bound: no more changes


# --- rule: safety stock -----------------------------------------------------------------------------


def test_safety_stock_up_20_percent_after_two_days_of_stockouts():
    new, [c] = adapt_safety_stock(params(safety_stock=2.0, stockout_streak=2), facts(lost=4, demand=14))
    assert new.safety_stock == 2.4 and c.signal == Signal.STOCK_OUT
    assert c.reason == "Вода: страховой запас был 2 стал 2.4, 2 дня подряд был дефицит (сегодня ушли без товара 4 из 14)"


def test_safety_stock_down_20_percent_after_two_days_of_leftovers():
    new, [c] = adapt_safety_stock(params(safety_stock=5.0, leftover_streak=2), facts(leftover=30))
    assert new.safety_stock == 4.0 and c.signal == Signal.LEFTOVERS


@pytest.mark.parametrize("streaks", [dict(), dict(stockout_streak=1), dict(leftover_streak=1)])
def test_safety_stock_unchanged_without_signal(streaks):
    p = params(**streaks)  # one day is not "in a row" yet
    assert_unchanged(adapt_safety_stock(p, facts()), p)


def test_safety_stock_never_below_minimum():
    p = params(safety_stock=3.0, leftover_streak=5)
    for _ in range(30):
        p, _ = adapt_safety_stock(p, facts())
    assert p.safety_stock == MIN_SAFETY_STOCK


def test_safety_stock_grows_at_most_20_percent_a_day():
    p = params(safety_stock=2.0, stockout_streak=9)
    for _ in range(10):
        before = p.safety_stock
        p, _ = adapt_safety_stock(p, facts(lost=1))
        assert p.safety_stock <= before * 1.2 + 1e-9


# --- rule: reorder point -------------------------------------------------------------------------------


def test_reorder_point_moves_towards_forecast_plus_safety_by_at_most_20_percent():
    new, [c] = adapt_reorder_point(params(reorder_point=8, forecast=12.0, safety_stock=2.0), facts())
    assert new.reorder_point == 9  # target 14, but 20% of 8 = 1 unit per day
    assert c.signal == Signal.FORECAST and "шаг за день ограничен 20% (1 шт.)" in c.reason


def test_reorder_point_goes_down_when_the_target_is_lower():
    new, _ = adapt_reorder_point(params(reorder_point=20, forecast=10.0, safety_stock=2.0), facts())
    assert new.reorder_point == 16  # 20 - 20%


@pytest.mark.parametrize("reorder_point", [13, 14, 15])  # target 14; +-1 unit is noise
def test_reorder_point_unchanged_when_on_target(reorder_point):
    p = params(reorder_point=reorder_point, forecast=12.0, safety_stock=2.0)
    assert_unchanged(adapt_reorder_point(p, facts()), p)


def test_reorder_point_never_below_minimum():
    p = params(reorder_point=12, forecast=0.5, safety_stock=1.0)
    for _ in range(30):
        p, _ = adapt_reorder_point(p, facts())
        assert p.reorder_point >= MIN_REORDER_POINT
    assert p.reorder_point <= MIN_REORDER_POINT + REORDER_DEADBAND  # settled next to the minimum


def test_reorder_point_change_caused_by_stockouts_carries_that_signal():
    p = params(reorder_point=8, stockout_streak=2)
    p, safety = adapt_safety_stock(p, facts(lost=3))
    new, [c] = adapt_reorder_point(p, facts(), cause=safety[0])
    assert c.signal == Signal.STOCK_OUT
    assert c.reason.startswith("Вода: порог был 8 стал 9, 2 дня подряд был дефицит")


# --- rule: manual purchase -> order quantity -------------------------------------------------------------


def test_manual_purchase_pulls_order_qty_with_weight_0_3():
    new, [c] = adapt_order_qty(params(order_qty=30), facts(manual_qty=50))
    assert new.order_qty == 36  # 30 + 0.3 x (50 - 30)
    assert c.signal == Signal.MANUAL_OVERRIDE and "вручную докупили 50 шт." in c.reason


@pytest.mark.parametrize(
    "f", [facts(manual_qty=0), facts(manual_qty=30), facts(manual_qty=50, rule_enabled=False)]
)
def test_order_qty_unchanged_without_manual_signal(f):
    p = params(order_qty=30)
    assert_unchanged(adapt_order_qty(p, f), p)


# --- whole day, reset, determinism -------------------------------------------------------------------


def test_not_adaptive_updates_forecast_only():
    p = params(stockout_streak=5, error_avg=0.9)
    new, changes = adapt_day(p, facts(demand=28, lost=8, leftover=0), adaptive=False)  # sold 20 > forecast 12
    assert changes == []
    assert (new.alpha, new.safety_stock, new.reorder_point) == (p.alpha, p.safety_stock, p.reorder_point)
    assert new.forecast != p.forecast


def test_reset_returns_the_initial_values_from_code():
    p = initial_params(WATER)
    for _ in range(20):
        p, _ = adapt_day(p, facts(demand=30, lost=20, manual_qty=60))
    assert p != initial_params(WATER)  # adaptation really moved things
    reset = initial_params(WATER)
    assert (reset.alpha, reset.safety_stock) == (INITIAL_ALPHA, INITIAL_SAFETY_STOCK)
    assert (reset.reorder_point, reset.order_qty) == (WATER.default_reorder_point, WATER.default_order_qty)
    assert reset.forecast == WATER.base_demand and reset.stockout_streak == 0


def run_adaptation(seed: int, days: int = 40) -> list[str]:
    """Engine + adaptation, wired like the service does it, without the DB."""
    state = OutletState(1, "Ларёк", 500_000, 30_000, 0, 1.0, {"water": Shelf("water", 0, WATER.base_price)})
    p = initial_params(WATER)
    rng = Random(seed)
    log = []
    for day in range(1, days + 1):
        state.rules["water"] = Rule(True, p.reorder_point, p.order_qty)
        result = simulate_day(state, day, rng)
        d = result.products[0]
        p, changes = adapt_day(p, DayFacts("Вода", d.demand, d.lost, d.leftover))
        log += [c.reason for c in changes]
    return log


def test_same_seed_gives_the_same_adaptation():
    assert run_adaptation(42) == run_adaptation(42)
    assert run_adaptation(42)  # and something did adapt


def test_different_seed_gives_a_different_history():
    assert run_adaptation(1) != run_adaptation(2)


def test_safety_stock_shrinks_at_most_20_percent_a_day():
    p = params(safety_stock=9.99, leftover_streak=9)
    for _ in range(10):
        before = p.safety_stock
        p, _ = adapt_safety_stock(p, facts())
        assert p.safety_stock >= before * 0.8 - 1e-9


# --- rule: manual setting by the player ------------------------------------------------------------


def setting(**kw) -> ManualSetting:
    base = ManualSetting(product="Вода", enabled_before=True, enabled=True, reorder_point=14, order_qty=30)
    return replace(base, **kw)


def test_manual_setting_becomes_the_new_base_and_is_logged():
    new, [c] = apply_manual_setting(params(reorder_point=8), setting(reorder_point=10))
    assert new.reorder_point == 10
    assert c.signal == Signal.MANUAL_SETTING and c.reason == "Вода: игрок задал порог 10 (было 8)"


def test_manual_setting_logs_each_changed_value():
    _, changes = apply_manual_setting(params(), setting(enabled=False, order_qty=40))
    assert [c.param for c in changes] == ["rule_enabled", "order_qty"]
    assert "выключил" in changes[0].reason and "количество 40 шт. (было 30)" in changes[1].reason


def test_manual_setting_unchanged_values_give_no_change():
    p = params(reorder_point=14, order_qty=30)
    assert_unchanged(apply_manual_setting(p, setting()), p)


@pytest.mark.parametrize("kw", [dict(reorder_point=4), dict(reorder_point=501), dict(order_qty=0)])
def test_manual_setting_out_of_range_is_rejected(kw):
    with pytest.raises(GameError):
        apply_manual_setting(params(), setting(**kw))


def test_adaptation_after_manual_setting_starts_from_the_new_value():
    p, _ = apply_manual_setting(params(reorder_point=8, forecast=12.0, safety_stock=2.0), setting(reorder_point=30))
    new, [c] = adapt_reorder_point(p, facts())
    assert (c.old, new.reorder_point) == (30, 24)  # target 14, step limited to 20% of 30 = 6


def test_disabled_rule_updates_forecast_only():
    p = params(stockout_streak=5, error_avg=0.9)
    new, changes = adapt_day(p, facts(demand=28, lost=8, leftover=0, manual_qty=50, rule_enabled=False))
    assert changes == [] and new.forecast != p.forecast
    assert (new.alpha, new.safety_stock, new.reorder_point, new.order_qty) == (p.alpha, p.safety_stock, p.reorder_point, p.order_qty)
