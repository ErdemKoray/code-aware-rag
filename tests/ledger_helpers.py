"""A ledger in a file of its own, and ways to look into it."""

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select

from coderag.config import Settings
from coderag.db import engine_for
from coderag.db.tables import events, spend
from coderag.generate.ledger import Ledger


def settings_of(folder: Path, **changes: Any) -> Settings:
    url = f"sqlite:///{(folder / 'ledger.sqlite').as_posix()}"
    return Settings(database_url=url, **changes)


def ledger_of(folder: Path) -> Ledger:
    return Ledger.from_settings(settings_of(folder))


def add_paid(settings: Settings, time: str, amount: float, purpose: str | None = "use") -> None:
    """A payment at a time of our choice."""
    with engine_for(settings).begin() as connection:
        connection.execute(
            insert(spend).values(
                time=datetime.fromisoformat(time),
                purpose=purpose,
                state="paid",
                amount_usd=amount,
            )
        )


def event_rows(settings: Settings) -> list[dict[str, Any]]:
    with engine_for(settings).connect() as connection:
        found = connection.execute(select(events).order_by(events.c.id))
        return [dict(row._mapping) for row in found]


def spend_rows(settings: Settings) -> list[dict[str, Any]]:
    with engine_for(settings).connect() as connection:
        found = connection.execute(select(spend).order_by(spend.c.id))
        return [dict(row._mapping) for row in found]
