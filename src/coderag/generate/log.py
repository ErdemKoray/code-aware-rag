"""The record of what every answer cost (decision G8).

One JSON line per question, appended to `data/index/answer_log.jsonl`: the purpose (`use` or
`eval`), the model, the tokens the service counted, what the call cost at the list price, what
this run actually paid (nothing for an answer from the cache) and how the citations checked out.
The sum of `paid_usd` is what has been spent, which is what the spend limits are held against
(`generate.spend`).
"""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from coderag.generate.base import Usage

Purpose = Literal["use", "eval"]  # asking a question, or measuring how well it is answered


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
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")

    def records(self) -> list[dict]:
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def spent_usd(self, since: str = "", purpose: Purpose | None = None) -> float:
        """What was paid: of the lines whose time starts with `since` (a day `2026-01-31` or a
        month `2026-01`; empty: all) and, when given, of one purpose."""
        return sum(
            float(record.get("paid_usd") or 0.0)
            for record in self.records()
            if str(record.get("time", "")).startswith(since)
            and (purpose is None or record.get("purpose") == purpose)
        )
