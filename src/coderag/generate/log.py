"""The record of what every answer cost (decision G8).

One JSON line per question, appended to `data/index/answer_log.jsonl`: the purpose (`use` or
`eval`), the model, the tokens the service counted, what the call cost at the list price, what
this run actually paid (nothing for an answer from the cache) and how the citations checked out.
The sum of `paid_usd` is what has been spent, which is what the spend limits are held against
(`generate.spend`), so no line may be lost: the threads of one process write and read one at a
time, and a torn line (a crash, a full disk) is skipped with a warning and does not take the next
one with it.
"""

import json
import logging
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from coderag.generate.base import Usage

Purpose = Literal["use", "eval"]  # asking a question, or measuring how well it is answered

_FILE_LOCK = threading.Lock()  # appending is not atomic between threads on Windows
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LogRecord:
    model: str
    prompt_version: str
    question: str
    status: str
    from_cache: bool
    usage: Usage  # of the call that made the answer
    cost_usd: float | None  # of that call, at the list price (None: no price known)
    paid_usd: float  # what this run paid: 0 for a cached answer
    citations: int
    invalid_citations: int
    seconds: float
    request_id: str | None = None


class AnswerLog:
    def __init__(self, path: Path | str, purpose: Purpose = "use") -> None:
        self.path = Path(path)
        self.purpose: Purpose = purpose  # of the lines this object writes

    def append(self, record: LogRecord) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        line = {"time": now, "purpose": self.purpose, **asdict(record)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = (json.dumps(line, ensure_ascii=False) + "\n").encode("utf-8")
        with _FILE_LOCK, self.path.open("a+b") as handle:  # writes go to the end
            if handle.seek(0, 2) > 0:
                handle.seek(-1, 2)
                if handle.read(1) != b"\n":  # a torn last line: do not glue this one to it
                    data = b"\n" + data
            handle.write(data)

    def records(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with _FILE_LOCK:
            lines = self.path.read_bytes().split(b"\n")
        records = []
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:  # not JSON, or cut inside a character
                record = None
            if isinstance(record, dict):
                records.append(record)
            else:
                logger.warning("%s: line %d cannot be read and is not counted", self.path, number)
        return records

    def spent_usd(self, since: str = "", purpose: Purpose | None = None) -> float:
        """What was paid: of the lines whose time starts with `since` (a day `2026-01-31` or a
        month `2026-01`; empty: all) and, when given, of one purpose."""
        return sum(
            float(record.get("paid_usd") or 0.0)
            for record in self.records()
            if str(record.get("time", "")).startswith(since)
            and (purpose is None or record.get("purpose") == purpose)
        )
