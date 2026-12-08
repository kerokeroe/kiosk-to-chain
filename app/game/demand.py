"""Demand model: how many units customers want of one product on one day.

expected = base_demand x outlet factor x weekday factor x (base_price / price) ^ elasticity
actual   = expected + random noise (normal, spread sqrt(expected), like a Poisson count)
"""

from random import Random

PRICE_ELASTICITY = 1.5  # price +10% -> demand about -13%
WEEKEND_FACTOR = 1.3  # days 6 and 7 of each week are busier


def weekday_factor(day_number: int) -> float:
    """Day 1 is a Monday; days 6, 7, 13, 14, ... are the weekend."""
    return WEEKEND_FACTOR if day_number % 7 in (6, 0) else 1.0


def expected_demand(base_demand: int, base_price: int, price: int, outlet_factor: float, day_number: int) -> float:
    if price <= 0:
        raise ValueError("price must be positive")
    price_factor = (base_price / price) ** PRICE_ELASTICITY
    return base_demand * outlet_factor * weekday_factor(day_number) * price_factor


def sample_demand(expected: float, rng: Random) -> int:
    """Random whole number of units around `expected`, never negative."""
    if expected <= 0:
        return 0
    return max(0, round(rng.gauss(expected, expected**0.5)))
