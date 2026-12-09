"""Domain vocabulary shared by the game logic, the database and the templates."""

from enum import StrEnum


class Stage(StrEnum):
    KIOSK = "kiosk"
    SHOP = "shop"
    CHAIN = "chain"


STAGE_ORDER: tuple[Stage, ...] = (Stage.KIOSK, Stage.SHOP, Stage.CHAIN)

STAGE_LABELS = {
    Stage.KIOSK: "Ларёк",
    Stage.SHOP: "Магазин",
    Stage.CHAIN: "Торговая сеть",
}

# What each stage unlocks. Transition conditions live in game/progression.py.
STAGE_UNLOCKS = {
    Stage.KIOSK: "3 товара, ручные закупки, правило автозаказа",
    Stage.SHOP: "+2 товара, продавец на зарплате, больше покупателей",
    Stage.CHAIN: "вторая точка, сравнение точек, адаптивный автозаказ везде",
}


def stage_index(stage: Stage) -> int:
    return STAGE_ORDER.index(stage)


class OperationType(StrEnum):
    OPENING = "opening"  # start capital, so that cash == sum of the journal from day 1
    DELIVERY = "delivery"  # supplier delivery: stock up, cash down
    SALE = "sale"  # customer receipt: stock down, cash up
    RENT = "rent"
    SALARY = "salary"
    UPGRADE = "upgrade"  # moving to the next stage / opening an outlet
    TRANSFER = "transfer"  # money moved between own outlets: zero-sum, not an expense
    WITHDRAWAL = "withdrawal"  # owner takes money: NOT an expense, goes to the owner's pocket


OPERATION_LABELS = {
    OperationType.OPENING: "Стартовый капитал",
    OperationType.DELIVERY: "Поставка",
    OperationType.SALE: "Продажа",
    OperationType.RENT: "Аренда",
    OperationType.SALARY: "Зарплата",
    OperationType.UPGRADE: "Расширение",
    OperationType.TRANSFER: "Перевод между точками",
    OperationType.WITHDRAWAL: "Вывод владельцу",
}


class Source(StrEnum):
    MANUAL = "manual"  # the player clicked something
    AUTO = "auto"  # an automation rule fired
    SYSTEM = "system"  # the game itself (opening, daily rent, customers)


SOURCE_LABELS = {
    Source.MANUAL: "вручную",
    Source.AUTO: "автоматика",
    Source.SYSTEM: "система",
}


class EventKind(StrEnum):
    INFO = "info"
    SALES = "sales"  # day closed: customers, revenue, result
    STOCK_OUT = "stock_out"  # customers left because the shelf was empty
    AUTOMATION = "automation"
    ADAPTATION = "adaptation"
    STAGE = "stage"
    WARNING = "warning"


# Icon per event kind for the feed.
EVENT_ICONS = {
    EventKind.INFO: "ℹ️",
    EventKind.SALES: "💰",
    EventKind.STOCK_OUT: "📉",
    EventKind.AUTOMATION: "🚚",
    EventKind.ADAPTATION: "🧠",
    EventKind.STAGE: "🎉",
    EventKind.WARNING: "⚠️",
}
