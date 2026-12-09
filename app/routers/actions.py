"""Player actions (htmx POST). Each returns the re-rendered game body with a message:
green on success, red with the rule that blocked the action on GameError."""

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from app.game.simulation import GameError
from app.routers.deps import GameDep, SessionDep
from app.routers.pages import game_context
from app.services import game_service, queries
from app.web import templates

router = APIRouter(prefix="/actions", default_response_class=HTMLResponse)

FormStr = Annotated[str, Form()]


def parse_target(value: str) -> tuple[int, str]:
    """'3:water' -> (outlet 3, product 'water')."""
    outlet, _, product = value.partition(":")
    if not outlet.isdigit() or not product:
        raise GameError("Выберите точку и товар")
    return int(outlet), product


def parse_rub(value: str) -> int:
    """'55', '55,5' or '55.50' rubles -> kopecks. Decimal, not float: money stays exact."""
    try:
        kopecks = Decimal(value.strip().replace(" ", "").replace(",", ".")) * 100
    except InvalidOperation:
        raise GameError("Введите сумму в рублях, например 55 или 55,50") from None
    if kopecks != kopecks.to_integral_value():
        raise GameError("Не больше двух знаков после запятой")
    return int(kopecks)


def parse_qty(value: str) -> int:
    if not value.strip().isdigit():
        raise GameError("Количество: целое число больше нуля")
    return int(value)


def _run(request: Request, session: SessionDep, game: GameDep, action: Callable[[], str], extra: dict | None = None):
    """Run an action and re-render the body. `extra` lets an action hand more data to the
    template (the simulation summary)."""
    extra = {} if extra is None else extra
    try:
        message, error = action(), False
    except GameError as exc:
        session.rollback()
        message, error = str(exc), True
    context = game_context(
        session,
        game,
        message,
        error,
        summary=extra.get("summary"),
        receipt=extra.get("receipt"),
        effects=extra.get("effects"),
        frames=extra.get("frames"),
    )
    return templates.TemplateResponse(request, "partials/_game_body.html", context)


@router.post("/next-day")
def next_day(request: Request, session: SessionDep, game: GameDep):
    extra: dict = {}

    def action() -> str:
        message = game_service.next_day(session, game)
        extra["receipt"] = game_service.last_day_report(session, game)
        extra["effects"] = queries.day_effects(session, game, game.current_day - 1)  # for the scene animation
        return message

    return _run(request, session, game, action, extra)


@router.post("/buy")
def buy(request: Request, session: SessionDep, game: GameDep, target: FormStr, qty: FormStr):
    def action() -> str:
        outlet_id, product_id = parse_target(target)
        return game_service.buy_stock(session, game, outlet_id, product_id, parse_qty(qty))

    return _run(request, session, game, action)


@router.post("/price")
def price(request: Request, session: SessionDep, game: GameDep, target: FormStr, price: FormStr):
    def action() -> str:
        outlet_id, product_id = parse_target(target)
        return game_service.change_price(session, game, outlet_id, product_id, parse_rub(price))

    return _run(request, session, game, action)


@router.post("/withdraw")
def withdraw(request: Request, session: SessionDep, game: GameDep, outlet: FormStr, amount: FormStr):
    def action() -> str:
        if not outlet.isdigit():
            raise GameError("Выберите точку")
        return game_service.withdraw_cash(session, game, int(outlet), parse_rub(amount))

    return _run(request, session, game, action)


@router.post("/simulate")
def simulate(request: Request, session: SessionDep, game: GameDep, days: FormStr = "30"):
    extra: dict = {}

    def action() -> str:
        start = queries.kpis(session, game)
        summary = game_service.simulate_days(session, game, parse_qty(days))
        extra["summary"] = summary
        # Day-by-day KPI so the screen can replay the run before showing the summary.
        extra["frames"] = queries.sim_frames(session, game, summary.first_day, summary.last_day, start)
        return f"Просимулированы дни {summary.first_day}–{summary.last_day}. Итог адаптации — ниже."

    return _run(request, session, game, action, extra)


@router.post("/reset-adaptation")
def reset_adaptation(request: Request, session: SessionDep, game: GameDep):
    return _run(request, session, game, lambda: game_service.reset_adaptation(session, game))


@router.post("/rule")
def rule(
    request: Request,
    session: SessionDep,
    game: GameDep,
    target: FormStr,
    reorder_point: FormStr,
    order_qty: FormStr,
    enabled: FormStr = "",  # an unchecked checkbox sends nothing
):
    def action() -> str:
        outlet_id, product_id = parse_target(target)
        return game_service.configure_rule(
            session, game, outlet_id, product_id, bool(enabled), parse_qty(reorder_point), parse_qty(order_qty)
        )

    return _run(request, session, game, action)
