"""An answer produced on a worker thread and read as a sequence of events (S16).

The model call blocks, so it runs on a thread of its own and hands over what it writes through a
queue. The reader (the HTTP response) takes the events as they come; if the reader goes away it
calls `cancel`, and the next piece the worker tries to hand over stops the work.

The events are: `Started` (what the answer is made from), `Traced` (how that was found),
`Delta` (a piece of the answer), `Finished` (the checked answer and its sources) or `Failed`.
A stream ends after `Finished` or `Failed`. `prime` reads up to the first thing after `Started`
and `Traced`, so a failure before the first word (a spend limit, a refused request) can still be
an HTTP error and not a broken stream.
"""

import logging
import queue
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from coderag.generate.answer import Answer
from coderag.generate.sources import SourceBlock, SourceCitation
from coderag.service.errors import ServiceError
from coderag.service.trace import Trace

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Started:
    model: str
    question: str
    blocks: int
    files: int
    context_tokens: int
    warning: str | None = None  # the index lacks part of the repository


@dataclass(frozen=True, slots=True)
class Traced:
    trace: Trace


@dataclass(frozen=True, slots=True)
class Delta:
    text: str


@dataclass(frozen=True, slots=True)
class Finished:
    answer: Answer
    blocks: list[SourceBlock]
    citations: list[SourceCitation]
    spent_today_usd: float
    daily_limit_usd: float
    spent_month_usd: float
    monthly_limit_usd: float


@dataclass(frozen=True, slots=True)
class Failed:
    error: ServiceError


Event = Started | Traced | Delta | Finished | Failed


class StreamCancelled(Exception):
    """Raised inside the worker when the reader has gone away."""


Work = Callable[[Callable[[Event], None]], Finished]


class AnswerStream:
    """Runs `work` on a thread; `work` gets a function that hands over one event."""

    def __init__(self, work: Work) -> None:
        self._events: queue.Queue[Event] = queue.Queue()
        self._cancelled = threading.Event()
        self._buffer: list[Event] = []
        self._done = False
        self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self._thread.start()

    def _emit(self, event: Event) -> None:
        if self._cancelled.is_set():
            raise StreamCancelled
        self._events.put(event)

    def _run(self, work: Work) -> None:
        try:
            finished = work(self._emit)
            self._emit(finished)
        except StreamCancelled:
            return
        except ServiceError as error:
            self._events.put(Failed(error))
        except Exception as error:
            if self._cancelled.is_set():
                return
            log.exception("the answer failed")
            self._events.put(Failed(ServiceError("internal", f"{type(error).__name__}")))

    def cancel(self) -> None:
        """The reader is gone: stop at the next piece the worker hands over."""
        self._cancelled.set()

    def _next(self) -> Event:
        return self._events.get()

    def prime(self) -> Event | None:
        """Read up to the first event after `Started` and `Traced`; a `Failed` is returned to be
        raised.

        The events read stay in the stream and are given again by iterating.
        """
        while True:
            event = self._next()
            self._buffer.append(event)
            if not isinstance(event, Started | Traced):
                return event if isinstance(event, Failed) else None

    def __iter__(self) -> Iterator[Event]:
        while not self._done:
            event = self._buffer.pop(0) if self._buffer else self._next()
            if isinstance(event, Finished | Failed):
                self._done = True
            yield event
