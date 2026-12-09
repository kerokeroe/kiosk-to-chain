"""Adaptation of the auto-order from accumulated data. Runs after each day closes and only
changes values for the FUTURE (the next evening's auto-order); past operations are never touched.

Every rule has the same shape: `rule(params, facts) -> (new_params, changes)`.
No signal -> params returned unchanged and no Change. Limits:
- alpha stays within [0.1, 0.6];
- safety stock and reorder point move at most 20% per day and never below their minimum.

Rules run in this order, each seeing the result of the previous one:
  update_forecast (data: learns from sales, stock-out days only push it up) -> adapt_alpha -> adapt_safety_stock -> adapt_reorder_point -> adapt_order_qty
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from math import ceil, floor

from app.game import defaults
from app.game.catalog import Product
from app.game.simulation import GameError

ALPHA_MIN, ALPHA_MAX, ALPHA_STEP = 0.1, 0.6, 0.05
ERROR_HIGH, ERROR_LOW = 0.4, 0.15  # thresholds for the smoothed relative forecast error
MAX_DAILY_CHANGE = 0.2  # 20%
MIN_SAFETY_STOCK = 1.0
MIN_REORDER_POINT = 5  # 20% of 5 is one whole unit, so even the smallest threshold can move
STREAK_DAYS = 2  # a stock signal must repeat this many days in a row
LEFTOVER_DAYS_OF_STOCK = 2.0  # "leftovers": at closing the shelf holds >= 2 days of forecast
ERROR_MEMORY = 0.8  # smoothed error keeps 80% of the past: roughly the last 5 days count
REORDER_DEADBAND = 1  # reorder point within 1 unit of the target: noise, not a signal
MAX_REORDER_POINT, MAX_ORDER_QTY = 500, 1000  # sanity limits for what the player can type


class Signal(StrEnum):
    STOCK_OUT = "stock_out"
    LEFTOVERS = "leftovers"
    FORECAST_ERROR = "forecast_error"
    FORECAST = "forecast"
    MANUAL_OVERRIDE = "manual_override"
    MANUAL_SETTING = "manual_setting"
    RESET = "reset"


SIGNAL_LABELS = {
    Signal.STOCK_OUT: "дефицит",
    Signal.LEFTOVERS: "остатки",
    Signal.FORECAST_ERROR: "ошибка прогноза",
    Signal.FORECAST: "прогноз спроса",
    Signal.MANUAL_OVERRIDE: "ручная закупка",
    Signal.MANUAL_SETTING: "ручная настройка",
    Signal.RESET: "сброс",
}

PARAM_LABELS = {
    "forecast": "прогноз, шт./день",
    "alpha": "alpha",
    "safety_stock": "страховой запас",
    "reorder_point": "порог автозаказа",
    "order_qty": "кол-во в автозаказе",
    "rule_enabled": "автозаказ вкл/выкл",
}


@dataclass(frozen=True)
class AdaptParams:
    """Adaptive values of one outlet + product (mirrors the AdaptationParams row)."""

    forecast: float  # expected units per day
    alpha: float  # weight of the newest day in the forecast
    safety_stock: float  # extra units kept on top of the forecast
    reorder_point: int  # auto-order fires when closing stock < this
    order_qty: int  # units per auto-order
    error_avg: float = defaults.INITIAL_ERROR_AVG  # smoothed relative forecast error
    stockout_streak: int = 0  # days in a row with customers leaving empty-handed
    leftover_streak: int = 0  # days in a row with too much left at closing


@dataclass(frozen=True)
class DayFacts:
    """What one closed day tells us about one product."""

    product: str  # product name, for the reason text
    demand: int  # units customers wanted (sold + lost)
    lost: int  # wanted but the shelf was empty
    leftover: int  # on the shelf at closing, before the evening auto-order
    manual_qty: int = 0  # units the player bought by hand today
    rule_enabled: bool = True  # the player's auto-order rule is on (off: forecast only)
    manual_weight: float = defaults.INITIAL_OVERRIDE_WEIGHT

    @property
    def sold(self) -> int:
        """What the till recorded. The forecast learns from this, as a real shop would."""
        return self.demand - self.lost

    @property
    def censored(self) -> bool:
        """The shelf was empty at closing: sales are only a lower bound of demand."""
        return self.leftover == 0


@dataclass(frozen=True)
class Change:
    product: str
    param: str
    old: float
    new: float
    signal: Signal
    why: str  # the data behind the change, in numbers

    @property
    def reason(self) -> str:
        """E.g. "Вода: порог был 8 стал 10, 2 дня подряд был дефицит (...)"."""
        if self.signal == Signal.MANUAL_SETTING:
            return f"{self.product}: {self.why}"  # "Вода: игрок задал порог 10 (было 8)"
        if self.param == "alpha":
            was = f"alpha была {self.old:.2f} стала {self.new:.2f}"
        elif self.param == "order_qty":
            was = f"автозаказ был {self.old:g} шт. стал {self.new:g} шт."
        elif self.param == "reorder_point":
            was = f"порог был {self.old:g} стал {self.new:g}"
        else:
            was = f"{PARAM_LABELS[self.param]} был {self.old:g} стал {self.new:g}"
        return f"{self.product}: {was}, {self.why}"


def initial_params(product: Product) -> AdaptParams:
    """Starting values, kept in code (catalog + defaults). "Reset adaptation" = these."""
    return AdaptParams(
        forecast=float(product.base_demand),
        alpha=defaults.INITIAL_ALPHA,
        safety_stock=defaults.INITIAL_SAFETY_STOCK,
        reorder_point=product.default_reorder_point,
        order_qty=product.default_order_qty,
    )


Result = tuple[AdaptParams, list[Change]]
Rule = Callable[[AdaptParams, DayFacts], Result]


def _round_down(x: float) -> float:
    """To 0.01, towards zero change: rounding must never push a step past 20%."""
    return floor(x * 100 + 1e-9) / 100


def _round_up(x: float) -> float:
    return ceil(x * 100 - 1e-9) / 100


def _pct(x: float) -> str:
    """0.401 -> "40,1%". One decimal, so a value just over a threshold never reads "40% > 40%"."""
    return f"{x * 100:.1f}".replace(".", ",") + "%"


def _days(n: int) -> str:
    return f"{n} дня подряд" if n < 5 else f"{n} дней подряд"


# --- data step: forecast, error, streaks (no rule, no Change) -----------------------------


def update_forecast(p: AdaptParams, f: DayFacts) -> Result:
    """Exponential smoothing on SALES: forecast += alpha x (sold - forecast).
    Stock-out day (shelf empty at closing): demand was at least `sold`, true value unknown.
    One-sided update: learn only if sales beat the forecast, never pull it down; the
    error average skips the day too. Without this every stock-out would lower the forecast,
    then the reorder point, and cause the next stock-out.
    Also keeps the stock-out / leftover streaks; errors are measured against the forecast
    made BEFORE today (that's the forecast today's auto-order relied on)."""
    if f.censored and f.sold <= p.forecast:
        forecast, error_avg = p.forecast, p.error_avg
    else:
        forecast = round(p.forecast + p.alpha * (f.sold - p.forecast), 3)
        error_avg = p.error_avg
        if not f.censored:
            error = abs(f.sold - p.forecast) / max(p.forecast, 1.0)
            # Average over roughly the last 5 days: one noisy day can't flip alpha alone.
            error_avg = round(ERROR_MEMORY * p.error_avg + (1 - ERROR_MEMORY) * error, 4)
    if f.lost > 0:
        stockouts, leftovers = p.stockout_streak + 1, 0
    elif f.leftover >= LEFTOVER_DAYS_OF_STOCK * p.forecast:
        stockouts, leftovers = 0, p.leftover_streak + 1
    else:
        stockouts, leftovers = 0, 0
    new = replace(
        p,
        forecast=forecast,
        error_avg=error_avg,
        stockout_streak=stockouts,
        leftover_streak=leftovers,
    )
    return new, []


# --- rules --------------------------------------------------------------------------------------


def adapt_alpha(p: AdaptParams, f: DayFacts) -> Result:
    """Signal: forecast error. Big error -> alpha +0.05 (follow new days faster);
    small error -> alpha -0.05 (smooth random spikes). Bounds [0.1, 0.6]."""
    if p.error_avg > ERROR_HIGH:
        new = min(ALPHA_MAX, p.alpha + ALPHA_STEP)
        why = f"прогноз ошибается: средняя ошибка {_pct(p.error_avg)} > {ERROR_HIGH:.0%}, быстрее подстраиваемся под новые продажи"
    elif p.error_avg < ERROR_LOW:
        new = max(ALPHA_MIN, p.alpha - ALPHA_STEP)
        why = f"прогноз точный: средняя ошибка {_pct(p.error_avg)} < {ERROR_LOW:.0%}, сильнее сглаживаем случайные всплески"
    else:
        return p, []
    new = round(new, 2)
    if new == p.alpha:
        return p, []  # already at the bound
    return replace(p, alpha=new), [Change(f.product, "alpha", p.alpha, new, Signal.FORECAST_ERROR, why)]


def adapt_safety_stock(p: AdaptParams, f: DayFacts) -> Result:
    """Signal: stock-out 2+ days in a row -> +20%; leftovers 2+ days in a row -> -20%.
    Never below MIN_SAFETY_STOCK."""
    if p.stockout_streak >= STREAK_DAYS:
        new = _round_down(p.safety_stock * (1 + MAX_DAILY_CHANGE))
        signal = Signal.STOCK_OUT
        why = f"{_days(p.stockout_streak)} был дефицит (сегодня ушли без товара {f.lost} из {f.demand})"
    elif p.leftover_streak >= STREAK_DAYS:
        new = max(MIN_SAFETY_STOCK, _round_up(p.safety_stock * (1 - MAX_DAILY_CHANGE)))
        signal = Signal.LEFTOVERS
        why = (
            f"{_days(p.leftover_streak)} к закрытию лежало больше двух дневных прогнозов "
            f"(сегодня {f.leftover} шт.)"
        )
    else:
        return p, []
    if new == p.safety_stock:
        return p, []
    return replace(p, safety_stock=new), [Change(f.product, "safety_stock", p.safety_stock, new, signal, why)]


def adapt_reorder_point(p: AdaptParams, f: DayFacts, cause: Change | None = None) -> Result:
    """Signal: target = ceil(forecast + safety stock) differs from the reorder point by more
    than 1 unit. Moves towards the target by at most 20% per day, never below MIN_REORDER_POINT.
    `cause`: today's safety-stock change, if any; it becomes this change's signal too."""
    target = max(MIN_REORDER_POINT, ceil(p.forecast + p.safety_stock))
    if abs(target - p.reorder_point) <= REORDER_DEADBAND:
        return p, []
    limit = floor(p.reorder_point * MAX_DAILY_CHANGE)
    step = max(-limit, min(limit, target - p.reorder_point))
    new = max(MIN_REORDER_POINT, p.reorder_point + step)
    if new == p.reorder_point:
        return p, []
    why = f"цель = прогноз {p.forecast:.1f} + запас {p.safety_stock:g} ≈ {target}"
    if abs(target - p.reorder_point) > limit:
        why += f", шаг за день ограничен 20% ({limit} шт.)"
    signal = Signal.FORECAST
    if cause is not None:
        signal, why = cause.signal, f"{cause.why}; {why}"
    return replace(p, reorder_point=new), [Change(f.product, "reorder_point", p.reorder_point, new, signal, why)]


def adapt_order_qty(p: AdaptParams, f: DayFacts) -> Result:
    """Signal: the player bought by hand a product whose auto-order rule is on.
    order_qty moves towards the player's quantity with weight 0.3: new = old + 0.3 x (manual - old)."""
    if not f.rule_enabled or f.manual_qty <= 0 or f.manual_qty == p.order_qty:
        return p, []
    new = max(1, round(p.order_qty + f.manual_weight * (f.manual_qty - p.order_qty)))
    if new == p.order_qty:
        return p, []
    why = (
        f"вы вручную докупили {f.manual_qty} шт. при включённом автозаказе, сдвиг к вашему количеству "
        f"с весом {f.manual_weight:g}: {p.order_qty} + {f.manual_weight:g} × ({f.manual_qty} − {p.order_qty}) ≈ {new}"
    )
    return replace(p, order_qty=new), [Change(f.product, "order_qty", p.order_qty, new, Signal.MANUAL_OVERRIDE, why)]


@dataclass(frozen=True)
class ManualSetting:
    """The player edited the auto-order rule of one product."""

    product: str
    enabled_before: bool
    enabled: bool
    reorder_point: int
    order_qty: int


def apply_manual_setting(p: AdaptParams, s: ManualSetting) -> Result:
    """Signal: the player set the rule by hand. The typed values become the new base;
    adaptation continues from them with the same limits. Unchanged values: no Change."""
    if not MIN_REORDER_POINT <= s.reorder_point <= MAX_REORDER_POINT:
        raise GameError(
            f"Порог: от {MIN_REORDER_POINT} до {MAX_REORDER_POINT} шт. "
            f"(ниже {MIN_REORDER_POINT} адаптация порог не опускает)"
        )
    if not 1 <= s.order_qty <= MAX_ORDER_QTY:
        raise GameError(f"Количество в автозаказе: от 1 до {MAX_ORDER_QTY} шт.")

    changes = []
    if s.enabled != s.enabled_before:
        why = "игрок включил автозаказ" if s.enabled else "игрок выключил автозаказ: товар не дозаказывается и не адаптируется, прогноз считается дальше"
        changes.append(Change(s.product, "rule_enabled", float(s.enabled_before), float(s.enabled), Signal.MANUAL_SETTING, why))
    if s.reorder_point != p.reorder_point:
        why = f"игрок задал порог {s.reorder_point} (было {p.reorder_point})"
        changes.append(Change(s.product, "reorder_point", p.reorder_point, s.reorder_point, Signal.MANUAL_SETTING, why))
    if s.order_qty != p.order_qty:
        why = f"игрок задал количество {s.order_qty} шт. (было {p.order_qty})"
        changes.append(Change(s.product, "order_qty", p.order_qty, s.order_qty, Signal.MANUAL_SETTING, why))
    return replace(p, reorder_point=s.reorder_point, order_qty=s.order_qty), changes


# --- one day for one product ---------------------------------------------------------------------


def adapt_day(p: AdaptParams, f: DayFacts, *, adaptive: bool = True) -> Result:
    """Learn from one closed day. The forecast always updates; the rules only when `adaptive`
    and the player's auto-order rule is on."""
    p, _ = update_forecast(p, f)
    if not adaptive or not f.rule_enabled:
        return p, []
    changes: list[Change] = []
    p, c = adapt_alpha(p, f)
    changes += c
    p, safety = adapt_safety_stock(p, f)
    changes += safety
    p, c = adapt_reorder_point(p, f, cause=safety[0] if safety else None)
    changes += c
    p, c = adapt_order_qty(p, f)
    changes += c
    return p, changes
