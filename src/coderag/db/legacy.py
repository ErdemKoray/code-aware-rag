"""The cost logs of the sprints before S22 (`answer_log.jsonl`, `judge_log.jsonl`), taken into
the database so the spend limits still know what was paid.

Every line becomes an event and, when it paid something, a row of the ledger. The question text
the lines held is not taken: the database holds no content. A line is known by its file, its
number and its bytes, so importing again adds only what is new. The files are left as they are.
"""

import hashlib
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, insert, select

from coderag.db.tables import events, spend

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Imported:
    lines: int  # lines that could be read
    added: int  # of them, the ones the database did not have yet
    paid_usd: float  # what the added lines had paid


def _lines(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """(key, record) of every readable line of a log; a torn line is left out with a warning."""
    if not path.is_file():
        return
    for number, line in enumerate(path.read_bytes().split(b"\n"), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            time = datetime.fromisoformat(record["time"])
        except (ValueError, TypeError, KeyError):
            logger.warning("%s: line %d cannot be read and is not imported", path, number)
            continue
        key = hashlib.sha256(f"{path.name}:{number}:".encode() + line.rstrip()).hexdigest()
        yield key, {**record, "time": time.astimezone(UTC)}


def _event(key: str, record: dict[str, Any], kind: str) -> dict[str, Any]:
    cached = bool(record.get("from_cache"))
    usage = {} if cached else (record.get("usage") or {})  # a cached answer sent nothing
    paid = float(record.get("paid_usd") or 0.0)
    status = str(record.get("status") or "ok")[:32]
    return {
        "time": record["time"],
        "kind": kind,
        "source": "import",
        "status": status,
        "not_found": status == "NOT_FOUND",
        "latency_ms": None if cached else round(float(record.get("seconds") or 0.0) * 1000),
        "model": record.get("model"),
        "prompt_version": record.get("prompt_version"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "cache_write_tokens": usage.get("cache_write_tokens"),
        "cache_read_tokens": usage.get("cache_read_tokens"),
        "cost_usd": 0.0 if cached else record.get("cost_usd"),
        "paid_usd": paid,
        "from_cache": cached,
        "citations": record.get("citations"),
        "invalid_citations": record.get("invalid_citations"),
        "request_id": record.get("request_id"),
        "source_key": key,
    }


def import_logs(engine: Engine, answer_log: Path, judge_log: Path) -> Imported:
    """Take the lines of both logs that the database does not have yet."""
    read = added = 0
    paid_total = 0.0
    with engine.begin() as connection:
        known = set(
            connection.scalars(select(events.c.source_key).where(events.c.source_key.is_not(None)))
        )
        for path, kind in ((answer_log, "answer"), (judge_log, "judge")):
            for key, record in _lines(path):
                read += 1
                if key in known:
                    continue
                known.add(key)
                added += 1
                connection.execute(insert(events).values(_event(key, record, kind)))
                paid = float(record.get("paid_usd") or 0.0)
                if paid > 0:
                    paid_total += paid
                    connection.execute(
                        insert(spend).values(
                            time=record["time"],
                            purpose=record.get("purpose"),
                            state="paid",
                            model=record.get("model"),
                            amount_usd=paid,
                            source_key=key,
                        )
                    )
    return Imported(read, added, paid_total)
