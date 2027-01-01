"""The calls to an API and what answers them, as a graph keeps it (S30): for the coverage report."""

import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from coderag.graph.schema import has_table
from coderag.linking import Reason, Status, Through


@dataclass(frozen=True, slots=True)
class Answer:
    """An endpoint that answers a call, or may answer it."""

    method: str
    url: str  # the path it serves
    path: str  # of the file
    line: int


@dataclass(frozen=True, slots=True)
class LinkedCall:
    """A call to an API and what is known of its other end."""

    path: str  # of the file
    line: int
    symbol: str  # the function it stands in
    is_test: bool
    method: str | None
    url: str | None  # the path it asks for
    host: str | None
    status: Status
    reason: Reason | None  # why nothing answers
    open: str | None  # why the path is not known
    through: Through | None  # what brought the two paths together
    endpoints: tuple[Answer, ...]

    @property
    def is_wrapper(self) -> bool:
        """Whether the function around the call gets the path from who calls it."""
        return self.url is None and self.open == "parameter"


@dataclass(frozen=True, slots=True)
class CallReport:
    """The calls of a repository in numbers."""

    calls: int
    matched: int
    ambiguous: int
    unmatched: int
    reasons: dict[str, int]  # why nothing answers, the most frequent first
    wrappers: int  # not counted above: the path is a parameter, so what calls them is counted
    in_tests: int  # not counted above either


_CALLS = (
    "SELECT a.id, f.path, a.start_line, s.qualname, f.is_test, a.method, a.path, a.host,"
    " l.status, l.reason, a.open, l.through FROM api_links l"
    " JOIN api_calls a ON a.id = l.call_id JOIN symbols s ON s.id = a.symbol_id"
    " JOIN files f ON f.id = s.file_id ORDER BY f.path, a.start_line, a.id"
)
_ANSWERS = (
    "SELECT k.call_id, e.method, e.path, f.path, e.start_line FROM api_link_endpoints k"
    " JOIN endpoints e ON e.id = k.endpoint_id JOIN symbols s ON s.id = e.symbol_id"
    " JOIN files f ON f.id = s.file_id ORDER BY k.call_id, k.position"
)


def linked_calls(connection: sqlite3.Connection) -> list[LinkedCall] | None:
    """Every call by its place; None for a graph from before the calls were linked."""
    if not has_table(connection, "api_links"):
        return None
    answers: dict[str, list[Answer]] = defaultdict(list)
    for call, *answer in connection.execute(_ANSWERS):
        answers[call].append(Answer(*answer))
    return [
        LinkedCall(
            path,
            line,
            symbol,
            bool(is_test),
            method,
            url,
            host,
            Status(status),
            Reason(reason) if reason is not None else None,
            why,
            Through(through) if through is not None else None,
            tuple(answers.get(call, ())),
        )
        for (
            call,
            path,
            line,
            symbol,
            is_test,
            method,
            url,
            host,
            status,
            reason,
            why,
            through,
        ) in connection.execute(_CALLS)
    ]


def report_calls(calls: Iterable[LinkedCall]) -> CallReport:
    """How many calls have their endpoint, and why the others have none."""
    calls = list(calls)
    of_code = [call for call in calls if not call.is_test]
    counted = [call for call in of_code if not call.is_wrapper]
    statuses = Counter(call.status for call in counted)
    reasons = Counter(call.reason.value for call in counted if call.reason is not None)
    return CallReport(
        len(counted),
        statuses[Status.MATCHED],
        statuses[Status.AMBIGUOUS],
        statuses[Status.UNMATCHED],
        dict(sorted(reasons.items(), key=lambda item: (-item[1], item[0]))),
        len(of_code) - len(counted),
        len(calls) - len(of_code),
    )
