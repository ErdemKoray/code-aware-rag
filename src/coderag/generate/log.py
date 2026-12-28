"""What one answer or judgement cost (decision G8), as it is handed to the ledger.

No question, context or answer is in it: what is kept about a call is counts and money (S22).
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from coderag.generate.base import Usage

Purpose = Literal["use", "eval"]  # asking a question, or measuring how well it is answered


@dataclass(frozen=True, slots=True)
class LogRecord:
    model: str
    prompt_version: str
    status: str
    from_cache: bool
    usage: Usage  # of the call that made the answer
    cost_usd: float | None  # of that call, at the list price (None: no price known)
    paid_usd: float  # what this run paid: 0 for a cached answer
    citations: int
    invalid_citations: int
    seconds: float
    request_id: str | None = None


class CostLog(Protocol):
    """Where the cost of a call goes (`generate.ledger.SpendLog`)."""

    def append(self, record: LogRecord) -> None: ...
