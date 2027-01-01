"""The record of every search and answer (S22): how long, how much, how it ended.

An event holds counts, codes and names of repositories and models, never the question, the answer
or code. Recording never fails a request: when the database cannot be written, a warning is
logged and the request goes on. (Money is another matter: a call whose spend cannot be reserved
is refused, see `generate.spend`.)
"""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, insert

from coderag.config import Settings
from coderag.db import engine_for
from coderag.db.tables import events
from coderag.embed.base import tally_tokens
from coderag.embed.pricing import estimate_cost
from coderag.generate.answer import Answer
from coderag.generate.prompt import PROMPT_VERSION, STATUS_NOT_FOUND
from coderag.tracer.loop import Ending, Trace
from coderag.tracer.prompt import TRACER_VERSION

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Event:
    kind: str  # search, context, answer, judge, trace
    source: str  # api, cli, eval
    repo: str | None = None
    mode: str | None = None
    status: str = "ok"
    not_found: bool | None = None
    latency_ms: int | None = None
    results: int | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_write_tokens: int | None = None
    cache_read_tokens: int | None = None
    context_tokens: int | None = None
    embedding_tokens: int | None = None
    cost_usd: float | None = None
    paid_usd: float | None = None
    from_cache: bool | None = None
    citations: int | None = None
    invalid_citations: int | None = None
    request_id: str | None = None
    steps: int | None = None
    tool_calls: int | None = None


def repo_name(path: Path) -> str:
    """What an event calls a repository: the name of its folder."""
    return path.resolve().name


def fill_answer(event: Event, answer: Answer) -> None:
    """What an answer event says about the answer: what this request sent, not the first call of
    a cached answer."""
    sent = None if answer.from_cache else answer.usage
    event.status = answer.status
    event.not_found = answer.status == STATUS_NOT_FOUND
    event.model = answer.model
    event.prompt_version = PROMPT_VERSION
    event.input_tokens = sent.input_tokens if sent else 0
    event.output_tokens = sent.output_tokens if sent else 0
    event.cache_write_tokens = sent.cache_write_tokens if sent else 0
    event.cache_read_tokens = sent.cache_read_tokens if sent else 0
    event.context_tokens = answer.context_tokens
    event.cost_usd = 0.0 if answer.from_cache else answer.cost_usd
    event.paid_usd = answer.paid_usd
    event.from_cache = answer.from_cache
    event.citations = len(answer.citations)
    event.invalid_citations = len(answer.invalid_citations)
    event.request_id = answer.request_id


def fill_trace(event: Event, trace: Trace) -> None:
    """What the event of a trace says about it: counts and how it ended, never what it found."""
    usage = trace.usage
    event.status = trace.status if trace.ending is Ending.FINISHED else trace.ending
    event.not_found = not trace.links
    event.results = len(trace.links)
    event.model = trace.model
    event.prompt_version = TRACER_VERSION
    event.input_tokens = usage.input_tokens
    event.output_tokens = usage.output_tokens
    event.cache_write_tokens = usage.cache_write_tokens
    event.cache_read_tokens = usage.cache_read_tokens
    event.cost_usd = trace.cost_usd
    event.paid_usd = trace.paid_usd
    event.from_cache = False
    event.citations = len(trace.links)
    event.invalid_citations = trace.refused
    event.steps = len(trace.steps)
    event.tool_calls = trace.calls


def record(open_engine: Callable[[], Engine], event: Event) -> None:
    """Keep one event and write it to the log; a failure to keep it is only a warning."""
    fields = {name: value for name, value in asdict(event).items() if value is not None}
    logger.info("event", extra={"fields": fields})
    try:
        with open_engine().begin() as connection:
            connection.execute(insert(events).values(time=datetime.now(UTC), **fields))
    except Exception as error:  # whatever the database does, the request was served
        logger.warning("an event could not be recorded: %s", type(error).__name__)


def _status_of(error: BaseException) -> str:
    code = getattr(error, "code", None)  # a ServiceError
    if isinstance(code, str):
        return code[:32]
    if isinstance(error, Exception):
        # click's way out of a command (`rag` has said what was wrong)
        return "error" if type(error).__name__ == "Exit" else type(error).__name__[:32]
    return "aborted"  # the reader went away, or Ctrl+C


@contextmanager
def observed(
    settings: Settings,
    kind: str,
    *,
    source: str,
    mode: str | None = None,
) -> Iterator[Event]:
    """Time one search or answer and record it, however it ends.

    The block fills in what it learns. The embedding tokens used inside it (on this thread) are
    counted, and their list price is added to `cost_usd`.
    """
    repo = settings.repo_id or repo_name(settings.repo_path)
    event = Event(kind, source, repo=repo, mode=mode)
    started = time.monotonic()
    with tally_tokens() as tally:
        try:
            yield event
        except BaseException as error:
            if event.status == "ok":  # the block may have said better what happened
                event.status = _status_of(error)
            raise
        finally:
            event.latency_ms = round((time.monotonic() - started) * 1000)
            event.embedding_tokens = tally.tokens
            embedding = estimate_cost(settings.voyage_model, tally.tokens) or 0.0
            event.cost_usd = (event.cost_usd or 0.0) + embedding
            record(lambda: engine_for(settings), event)
