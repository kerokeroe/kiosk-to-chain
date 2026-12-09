"""Database engine and session helpers."""

from collections.abc import Iterator
from pathlib import Path

from fastapi import Request
from sqlalchemy import Engine, MetaData, create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url)

    # FastAPI runs sync endpoints in a thread pool; SQLite's default forbids
    # using a connection from another thread.
    connect_args = {"check_same_thread": False}
    if url in ("sqlite://", "sqlite:///:memory:"):
        # In-memory DB lives inside one connection: share it (used by tests).
        engine = create_engine(url, connect_args=connect_args, poolclass=StaticPool)
    else:
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args=connect_args)

    # SQLite ignores foreign keys unless asked per connection.
    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return engine


class StaleSchemaError(RuntimeError):
    """The database file was made by an older version of the app."""


def check_schema(engine: Engine, metadata: MetaData) -> None:
    """There are no migrations: create_all adds missing tables but not missing columns.
    Fail at startup with a plain message instead of an SQL error on the first request."""
    insp = inspect(engine)
    missing = [
        f"{table.name}.{column.name}"
        for table in metadata.sorted_tables
        if insp.has_table(table.name)
        for column in table.columns
        if column.name not in {c["name"] for c in insp.get_columns(table.name)}
    ]
    if missing:
        raise StaleSchemaError(
            f"База данных {engine.url.render_as_string(hide_password=True)} создана старой версией приложения: "
            f"нет колонок {', '.join(missing)}. Миграций в проекте нет. Удалите файл базы и запустите снова, "
            "демо-игра создастся заново."
        )


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with request.app.state.session_factory() as session:
        yield session
