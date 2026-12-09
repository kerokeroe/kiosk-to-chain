"""Jinja2 setup: one templates object with money filters and domain labels."""

from fastapi.templating import Jinja2Templates

from app.config import TEMPLATES_DIR
from app.game.adaptation import SIGNAL_LABELS
from app.game.catalog import PRODUCTS_BY_ID
from app.game.progression import GOALS
from app.game.domain import (
    EVENT_ICONS,
    OPERATION_LABELS,
    SOURCE_LABELS,
    STAGE_LABELS,
    STAGE_ORDER,
    STAGE_UNLOCKS,
    OperationType,
    stage_index,
)


def rub(kopecks: int) -> str:
    """12345 -> '123,45 ₽' (thin space between thousands)."""
    sign = "−" if kopecks < 0 else ""
    whole, kop = divmod(abs(kopecks), 100)
    return f"{sign}{whole:,}".replace(",", " ") + f",{kop:02d} ₽"


def signed_rub(kopecks: int) -> str:
    return ("+" if kopecks > 0 else "") + rub(kopecks)


templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.filters["rub"] = rub
templates.env.filters["signed_rub"] = signed_rub
templates.env.globals.update(
    PRODUCTS=PRODUCTS_BY_ID,
    STAGE_LABELS=STAGE_LABELS,
    STAGE_ORDER=STAGE_ORDER,
    STAGE_UNLOCKS=STAGE_UNLOCKS,
    OPERATION_LABELS=OPERATION_LABELS,
    OPERATION_TYPES=list(OperationType),
    SOURCE_LABELS=SOURCE_LABELS,
    SIGNAL_LABELS=SIGNAL_LABELS,
    EVENT_ICONS=EVENT_ICONS,
    GOALS=GOALS,
    stage_index=stage_index,
)
