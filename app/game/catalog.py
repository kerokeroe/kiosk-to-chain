"""Product catalog. Kept as constants, not a table: the player can't add products,
so a table would only add migrations and seed code. All money is in kopecks."""

from dataclasses import dataclass

from app.game.domain import Stage, stage_index


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    emoji: str
    unit_cost: int  # supplier price per unit, kopecks
    base_price: int  # default shelf price, kopecks
    base_demand: int  # units per day in a kiosk at base_price
    unlock_stage: Stage
    default_reorder_point: int  # automation rule: order when stock < this
    default_order_qty: int  # automation rule: how many units to order


PRODUCTS: tuple[Product, ...] = (
    Product("water", "Вода 0,5 л", "💧", 2500, 5000, 12, Stage.KIOSK, 8, 30),
    Product("bread", "Хлеб", "🍞", 3000, 5500, 10, Stage.KIOSK, 6, 20),
    Product("chips", "Чипсы", "🥔", 6000, 11000, 6, Stage.KIOSK, 5, 15),
    Product("milk", "Молоко 1 л", "🥛", 7000, 11000, 9, Stage.SHOP, 6, 20),
    Product("coffee", "Кофе с собой", "☕", 4000, 15000, 7, Stage.SHOP, 5, 20),
)

PRODUCTS_BY_ID: dict[str, Product] = {p.id: p for p in PRODUCTS}


def products_for(stage: Stage) -> list[Product]:
    """Products available at this stage (everything unlocked up to and including it)."""
    return [p for p in PRODUCTS if stage_index(p.unlock_stage) <= stage_index(stage)]
