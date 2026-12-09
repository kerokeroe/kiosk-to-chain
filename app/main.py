"""App factory. `create_app(url)` lets tests run against an in-memory database."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from app import config, models  # noqa: F401  (models must be imported before create_all)
from app.db import Base, check_schema, make_engine
from app.routers import actions, pages, partials
from app.services.game_service import ensure_demo_game


def create_app(database_url: str | None = None) -> FastAPI:
    engine = make_engine(database_url or config.DATABASE_URL)
    session_factory = sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(engine)  # no Alembic: the schema is created on startup
        check_schema(engine, Base.metadata)  # an old database file: stop with a clear message
        with session_factory() as session:
            ensure_demo_game(session, config.DEMO_SEED)
        yield
        engine.dispose()

    app = FastAPI(title="От ларька до торговой сети", lifespan=lifespan)
    app.state.session_factory = session_factory
    app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
    app.include_router(pages.router)
    app.include_router(partials.router)
    app.include_router(actions.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
