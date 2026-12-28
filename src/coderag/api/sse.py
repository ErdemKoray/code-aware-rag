"""The events of `POST /query` written as server-sent events (S16).

Order of a stream: `start` and `trace`, then `delta` for every piece of the answer, then
`sources` and `done`; a stream that fails after it started ends with `error` instead. Each event is
`event: <name>\\ndata: <one line of JSON>\\n\\n`.
"""

from collections.abc import AsyncIterator, Iterator

from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool

from coderag.api import schemas
from coderag.service.stream import AnswerStream, Delta, Event, Failed, Finished, Started, Traced

HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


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
