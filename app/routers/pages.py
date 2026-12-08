"""Full pages."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.routers.deps import GameDep, SessionDep
from app.routers.partials import recent_events
from app.services import queries
from app.web import templates

router = APIRouter(default_response_class=HTMLResponse)


@router.get("/")
def game_screen(request: Request, session: SessionDep, game: GameDep):
    context = {
        "game": game,
        "kpis": queries.kpis(session, game),
        "stock_rows": queries.list_stock(game),
        "ops": queries.list_operations(session, game.id),
        "filters": {"q": "", "type": "", "outlet": ""},
        "checks": queries.reconcile(session, game),
        "events": recent_events(session, game.id),
    }
    return templates.TemplateResponse(request, "game.html", context)
