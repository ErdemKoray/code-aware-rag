"""The record of what every answer cost (decision G8).

One JSON line per question, appended to `data/index/answer_log.jsonl`: the model, the tokens the
service counted, what the call cost at the list price, what this run actually paid (nothing for
an answer from the cache) and how the citations checked out. The sum of `paid_usd` is what has
been spent, which is what the spend limit is held against.
"""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from coderag.generate.base import Usage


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
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def append(self, record: LogRecord) -> None:
        line = {"time": datetime.now(UTC).isoformat(timespec="seconds"), **asdict(record)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")

    def records(self) -> list[dict]:
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def spent_usd(self) -> float:
        return sum(float(record.get("paid_usd") or 0.0) for record in self.records())
