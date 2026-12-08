"""HTML fragments that htmx swaps into the page (tables, reconciliation, feed)."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from app.models import GameEvent
from app.routers.deps import GameDep, SessionDep, parse_int, parse_operation_type
from app.services import queries
from app.web import templates

router = APIRouter(prefix="/partials", default_response_class=HTMLResponse)


@router.get("/operations")
def operations_table(
    request: Request,
    session: SessionDep,
    game: GameDep,
    q: str = "",
    type: str = "",
    outlet: str = "",
    page: int = 1,
):
    ops = queries.list_operations(
        session,
        game.id,
        q=q,
        op_type=parse_operation_type(type),
        outlet_id=parse_int(outlet),
        page=page,
    )
    return templates.TemplateResponse(
        request,
        "partials/_operations.html",
        {"ops": ops, "filters": {"q": q, "type": type, "outlet": outlet}},
    )


@router.get("/stock")
def stock_table(request: Request, game: GameDep, q: str = "", outlet: str = ""):
    rows = queries.list_stock(game, q=q, outlet_id=parse_int(outlet))
    return templates.TemplateResponse(request, "partials/_stock.html", {"rows": rows})


@router.get("/reconciliation")
def reconciliation(request: Request, session: SessionDep, game: GameDep):
    checks = queries.reconcile(session, game)
    return templates.TemplateResponse(request, "partials/_reconciliation.html", {"checks": checks})


def recent_events(session: SessionDep, game_id: int, limit: int = 30) -> list[GameEvent]:
    return list(
        session.scalars(
            select(GameEvent).where(GameEvent.game_id == game_id).order_by(GameEvent.id.desc()).limit(limit)
        )
    )


@router.get("/events")
def events_feed(request: Request, session: SessionDep, game: GameDep):
    return templates.TemplateResponse(
        request, "partials/_events.html", {"events": recent_events(session, game.id)}
    )
