"""The events of `POST /query` written as server-sent events (S16).

Order of a stream: `start` and `trace`, then `delta` for every piece of the answer, then
`sources` and `done`; a stream that fails after it started ends with `error` instead. Each event is
`event: <name>\\ndata: <one line of JSON>\\n\\n`.

The events of an index job (S24) are one kind, `job`, sent when something about the job changed.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator

from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from coderag.api import schemas
from coderag.service.errors import ServiceError
from coderag.service.stream import AnswerStream, Delta, Event, Failed, Finished, Started, Traced

HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
JOB_POLL_SECONDS = 0.5
KEEPALIVE_SECONDS = 15.0  # a comment line, so an idle connection is not taken for dead
FINISHED = ("succeeded", "failed", "cancelled")


def format_event(name: str, data: BaseModel) -> str:
    return f"event: {name}\ndata: {data.model_dump_json()}\n\n"


def encode(event: Event) -> Iterator[str]:
    """The text of one event of the service (a finished answer is two SSE events)."""
    if isinstance(event, Started):
        yield format_event(
            "start",
            schemas.StartEvent(
                model=event.model,
                question=event.question,
                blocks=event.blocks,
                files=event.files,
                context_tokens=event.context_tokens,
                warning=event.warning,
            ),
        )
    elif isinstance(event, Traced):
        yield format_event("trace", schemas.TraceEvent.model_validate(event.trace))
    elif isinstance(event, Delta):
        yield format_event("delta", schemas.DeltaEvent(text=event.text))
    elif isinstance(event, Finished):
        answer = event.answer
        yield format_event(
            "sources",
            schemas.SourcesEvent(
                blocks=[schemas.SourceBlock.model_validate(block) for block in event.blocks],
                citations=[schemas.Citation.model_validate(item) for item in event.citations],
                invalid_citations=len(answer.invalid_citations),
                uncited=answer.uncited,
            ),
        )
        usage = answer.usage
        yield format_event(
            "done",
            schemas.DoneEvent(
                status=answer.status,
                model=answer.model,
                from_cache=answer.from_cache,
                stop_reason=answer.stop_reason,
                usage=schemas.Usage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                ),
                cost_usd=answer.cost_usd,
                paid_usd=answer.paid_usd,
                seconds=answer.seconds,
                spent_today_usd=event.spent_today_usd,
                daily_limit_usd=event.daily_limit_usd,
                spent_month_usd=event.spent_month_usd,
                monthly_limit_usd=event.monthly_limit_usd,
            ),
        )
    elif isinstance(event, Failed):
        yield format_event(
            "error", schemas.ErrorEvent(code=event.error.code, detail=event.error.detail)
        )


async def stream_events(stream: AnswerStream) -> AsyncIterator[str]:
    """The stream as text, piece by piece; the worker is told to stop if the client leaves."""
    try:
        async for event in iterate_in_threadpool(iter(stream)):
            for text in encode(event):
                yield text
    finally:
        stream.cancel()


async def job_events(
    read: Callable[[], schemas.JobResponse], poll: float = JOB_POLL_SECONDS
) -> AsyncIterator[str]:
    """The job as `read` gives it, each time it differs, until it is over."""
    sent, quiet = "", 0.0
    while True:
        try:
            job = await run_in_threadpool(read)
        except ServiceError as error:  # the repository was removed, or the database is away
            yield format_event("error", schemas.ErrorEvent(code=error.code, detail=error.detail))
            return
        text = format_event("job", job)
        if text != sent:
            yield text
            sent, quiet = text, 0.0
        if job.state in FINISHED:
            return
        await asyncio.sleep(poll)
        quiet += poll
        if quiet >= KEEPALIVE_SECONDS:
            yield ": waiting\n\n"
            quiet = 0.0
