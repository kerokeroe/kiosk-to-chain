"""Full pages."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.models import Game
from app.routers.deps import GameDep, SessionDep
from app.routers.partials import recent_events
from app.services import queries
from app.services.game_service import onboarding_step, upgrade_status
from app.web import templates

router = APIRouter(default_response_class=HTMLResponse)


def game_context(
    session: Session, game: Game, flash: str = "", error: bool = False, summary=None, receipt=None, effects=None, frames=None
) -> dict:
    """Everything the game body shows. Actions re-render the whole body with a flash message."""
    return {
        "game": game,
        "kpis": queries.kpis(session, game),
        "upgrade": upgrade_status(session, game),
        "onboarding": onboarding_step(session, game),
        "stock_rows": queries.list_stock(game),
        "ops": queries.list_operations(session, game.id),
        "checks": queries.reconcile(session, game),
        "events": recent_events(session, game.id),
        "adapt_rows": queries.adaptation_rows(game),
        "why": queries.why_log(session, game.id),
        "accuracy": queries.accuracy_lines(game),
        "orders": queries.order_lines(game),
        "summary": summary,
        "receipt": receipt,  # daily report shown as a till receipt right after "Next day"
        "effects": effects or {},  # what happened on the shelves today: drives the scene animation
        "frames": frames,  # KPI per simulated day: the "Simulate" replay
        "flash": flash,
        "flash_error": error,
    }


@router.get("/")
def game_screen(request: Request, session: SessionDep, game: GameDep):
    return templates.TemplateResponse(request, "game.html", game_context(session, game))
