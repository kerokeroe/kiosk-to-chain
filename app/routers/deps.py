"""Shared dependencies and query-string parsing for the routers."""

from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_session
from app.game.domain import OperationType
from app.models import Game
from app.services.game_service import get_current_game

SessionDep = Annotated[Session, Depends(get_session)]


def current_game(session: SessionDep) -> Game:
    game = get_current_game(session)
    if game is None:
        raise HTTPException(status_code=404, detail="No game yet")
    return game


GameDep = Annotated[Game, Depends(current_game)]


# Filter forms send "" for "any", so these take strings and treat junk as "no filter"
# instead of answering 422 to a half-typed URL.
def parse_operation_type(value: str) -> OperationType | None:
    try:
        return OperationType(value) if value else None
    except ValueError:
        return None


def parse_int(value: str) -> int | None:
    return int(value) if value.isdigit() else None
