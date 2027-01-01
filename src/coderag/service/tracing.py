"""A trace that runs on a thread of its own and is read as a sequence of events (S31).

The events are `TraceStarted` (with the id by which it can be cancelled), a `Step` for every
request to the model, a `TraceLink` as soon as a link is recorded and again when it is corrected,
`Withdrawn` when the model takes one back, and at the end `TraceFinished` or `Failed`. Cancelling
is no failure: the model is stopped, also in the middle of a reply, and the trace ends with the
links it has. A reader that goes away cancels too, so nobody pays for a trace that nobody reads.
"""

import logging
import queue
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from coderag.service.errors import ServiceError
from coderag.service.stream import Failed
from coderag.tracer.chain import TraceLink, Withdrawn
from coderag.tracer.loop import Limits, Step, Trace

log = logging.getLogger(__name__)
POLL_SECONDS = 0.5


@dataclass(frozen=True, slots=True)
class TraceStarted:
    id: str
    model: str
    question: str
    blocks: int
    files: int
    context_tokens: int
    limits: Limits
    warning: str | None = None  # the index lacks part of the repository


@dataclass(frozen=True, slots=True)
class TraceFinished:
    trace: Trace
    text: str  # the answer, written from the links
    spent_today_usd: float
    daily_limit_usd: float
    spent_month_usd: float
    monthly_limit_usd: float


TraceEvent = TraceStarted | Step | TraceLink | Withdrawn | TraceFinished | Failed
Emit = Callable[[TraceEvent], None]
Work = Callable[["TraceStream"], TraceFinished]


class TraceStream:
    def __init__(self, repo: str, work: Work, over: Callable[["TraceStream"], None]) -> None:
        self.id = uuid.uuid4().hex
        self.repo = repo
        self._events: queue.Queue[TraceEvent] = queue.Queue()
        self._cancelled = threading.Event()
        self._first: TraceEvent | None = None
        self._over = over
        self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)

    def start(self) -> None:
        self._thread.start()

    def emit(self, event: TraceEvent) -> None:
        self._events.put(event)

    def _run(self, work: Work) -> None:
        try:
            last: TraceEvent = work(self)
        except ServiceError as error:
            last = Failed(error)
        except Exception as error:
            log.exception("the trace failed")
            last = Failed(ServiceError("internal", type(error).__name__))
        self._over(self)
        self._events.put(last)

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def poll(self, seconds: float = POLL_SECONDS) -> TraceEvent | None:
        """The next event, or None when none came in this time: a reader that waits without an end
        could not be interrupted."""
        if self._first is not None:
            event, self._first = self._first, None
            return event
        try:
            return self._events.get(timeout=seconds)
        except queue.Empty:
            return None

    def prime(self) -> Failed | None:
        """Wait for the first event, which iterating gives again. A failure before the model is
        asked is returned, so that it can still be an ordinary error."""
        while self._first is None:
            self._first = self.poll()
        return self._first if isinstance(self._first, Failed) else None

    def __iter__(self) -> Iterator[TraceEvent]:
        event: TraceEvent | None = None
        while not isinstance(event, TraceFinished | Failed):
            event = self.poll()
            if event is not None:
                yield event
