"""The database (S22): PostgreSQL when `DATABASE_URL` is set, else a SQLite file.

The same tables and the same code serve both, as with Qdrant's server and local modes. The SQLite
file needs no one to set it up: it is made, with its tables, the first time it is used, and the
cost logs of earlier sprints are imported into it then. A PostgreSQL database is brought up to
date on purpose, with `rag db upgrade` (the compose stack does it before the services start).
"""

import threading
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from coderag.config import Settings
from coderag.db.legacy import Imported, import_logs

MIGRATIONS = Path(__file__).parent / "migrations"

_ENGINES: dict[str, Engine] = {}
_LOCK = threading.Lock()


def database_url(settings: Settings) -> str:
    """The URL of the database of the settings, with the driver this project installs."""
    if settings.database_url is not None:
        url = settings.database_url.get_secret_value()
        for short in ("postgresql://", "postgres://"):
            if url.startswith(short):
                return "postgresql+psycopg://" + url.removeprefix(short)
        return url
    return f"sqlite:///{settings.database_path.as_posix()}"


def _sqlite_engine(url: str) -> Engine:
    path = make_url(url).database
    if path and path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # No pool: a file is cheap to open, and no connection is left holding it.
    engine = create_engine(url, poolclass=NullPool, connect_args={"timeout": 30})

    # A transaction takes the write lock when it starts, so "read what was spent, then reserve"
    # cannot be done by two processes at once. The driver's own BEGIN is switched off for that.
    @event.listens_for(engine, "connect")
    def _no_implicit_begin(connection: Any, record: Any) -> None:
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def upgrade(engine: Engine) -> None:
    """Bring the tables to the newest migration (nothing happens when they are there)."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def engine_for(settings: Settings) -> Engine:
    """The engine of the settings' database, one per URL in a process."""
    url = database_url(settings)
    with _LOCK:
        engine = _ENGINES.get(url)
        if engine is not None:
            return engine
        if url.startswith("sqlite"):
            engine = _sqlite_engine(url)
            new = not inspect(engine).has_table("events")
            upgrade(engine)
            if new:
                import_logs(engine, settings.answer_log_path, settings.judge_log_path)
        else:
            engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
        _ENGINES[url] = engine
        return engine


def prepare(settings: Settings) -> Imported:
    """`rag db upgrade`: make or update the tables and take in the old cost logs."""
    engine = engine_for(settings)
    upgrade(engine)
    return import_logs(engine, settings.answer_log_path, settings.judge_log_path)
