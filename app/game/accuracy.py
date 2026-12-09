"""How good the forecast is, per outlet and product, against a naive forecast.

MAE  (mean absolute error) = average of |forecast - sold|: how many units we miss by, on average.
bias (mean signed error)   = average of (forecast - sold): below zero the forecast is too low.
Naive forecast: "tomorrow sells like today" (yesterday's sales). If smoothing is not more
accurate than that, it is not worth having.

Both are scored on the same days: the shelf did not run out (sales equal demand; on a
stock-out day the true error is unknown) and yesterday's sales are known.
"""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Accuracy:
    days: int = 0  # days scored
    abs_err: float = 0.0  # sum of |forecast - sold|
    err: float = 0.0  # sum of (forecast - sold)
    naive_abs: float = 0.0  # sum of |yesterday's sales - sold|
    last_sales: int | None = None  # yesterday's sales, the naive forecast for today

    @property
    def mae(self) -> float:
        return self.abs_err / self.days if self.days else 0.0

    @property
    def bias(self) -> float:
        return self.err / self.days if self.days else 0.0

    @property
    def naive_mae(self) -> float:
        return self.naive_abs / self.days if self.days else 0.0


def score_day(acc: Accuracy, forecast: float, sold: int, censored: bool) -> Accuracy:
    """Score the forecast made before today against today's sales."""
    if censored or acc.last_sales is None:
        return replace(acc, last_sales=sold)
    return Accuracy(
        days=acc.days + 1,
        abs_err=round(acc.abs_err + abs(forecast - sold), 3),
        err=round(acc.err + (forecast - sold), 3),
        naive_abs=acc.naive_abs + abs(acc.last_sales - sold),
        last_sales=sold,
    )


def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",").replace("-", "−")


def summary(product: str, acc: Accuracy) -> str:
    """One line for the "Why" panel, e.g.
    "Вода: MAE 2,1 шт., bias −0,4 (занижает); «как вчера» MAE 3,0 — наш точнее на 30% (12 дн.)"."""
    if not acc.days:
        return f"{product}: оценивать пока не по чему (нужен день без дефицита, начиная со второго)"
    if abs(acc.bias) < 0.1:
        lean = "без смещения"
    else:
        lean = "занижает" if acc.bias < 0 else "завышает"
    line = f"{product}: MAE {_num(acc.mae)} шт., bias {_num(acc.bias)} ({lean}); «как вчера» MAE {_num(acc.naive_mae)}"
    if acc.naive_mae > 0:
        gain = round((1 - acc.mae / acc.naive_mae) * 100)
        if gain > 0:
            line += f" — наш точнее на {gain}%"
        elif gain < 0:
            line += f" — наш хуже на {-gain}%"
        else:
            line += " — одинаково"
    return f"{line} ({acc.days} дн.)"
