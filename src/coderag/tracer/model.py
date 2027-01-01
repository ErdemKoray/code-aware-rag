"""One turn of a model that uses tools: the interface, Claude, what it costs, and recorded turns.

The layers are put around each other: `ClaudeTurns` asks the service, `PaidTurns` holds the worst
case of a turn against the spend limits before it is sent and puts its cost in the ledger, and
`RecordedTurns` (the evaluation and the tests) gives a turn that was asked before without asking.
"""

import json
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Any, Protocol

import anthropic

from coderag.config import MissingSettingError, Settings, require
from coderag.generate.base import GenerationError, Usage
from coderag.generate.cache import AnswerCache, digest
from coderag.generate.claude import CACHE, service_errors, usage_of
from coderag.generate.log import CostLog, LogRecord
from coderag.generate.pricing import PRICES, cost_usd
from coderag.generate.spend import SpendGuard
from coderag.tracer.prompt import TRACER_VERSION

Block = dict[str, Any]
SILENCE = 30.0  # seconds without a word from the service


@dataclass(frozen=True, slots=True)
class TurnRequest:
    """Everything the model gets. The messages only ever grow: what was sent stays as it was."""

    system: str
    tools: list[Block]
    messages: list[Block]
    max_tokens: int
    effort: str


@dataclass(frozen=True, slots=True)
class Allowance:
    worst_usd: float  # what the turn may cost at most
    seconds: float  # how long it may take


@dataclass(frozen=True, slots=True)
class Turn:
    content: list[Block]  # as it is sent back with the next request
    usage: Usage
    stop_reason: str
    seconds: float
    request_id: str | None = None
    recorded: bool = False  # nothing was sent for it


OnEvent = Callable[[], None]  # called for every event of the stream; what it raises ends the turn


class TurnModel(Protocol):
    @property
    def model(self) -> str: ...

    def turn(self, request: TurnRequest, allowed: Allowance, on_event: OnEvent) -> Turn: ...


class ClaudeTurns:
    def __init__(
        self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None
    ) -> None:
        self._key = api_key
        self._model = model
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=1)

    @classmethod
    def from_settings(cls, settings: Settings, model: str) -> "ClaudeTurns":
        if model not in PRICES:
            raise MissingSettingError(f"no list price is known for the model {model!r}")
        return cls(require(settings.anthropic_api_key, "ANTHROPIC_API_KEY"), model)

    @property
    def model(self) -> str:
        return self._model

    def _redact(self, text: str) -> str:
        return text.replace(self._key, "***") if self._key else text

    def turn(self, request: TurnRequest, allowed: Allowance, on_event: OnEvent) -> Turn:
        started = time.monotonic()
        with service_errors(self._model, self._redact):
            with self._client.messages.stream(
                model=self._model,
                max_tokens=request.max_tokens,
                system=[{"type": "text", "text": request.system, "cache_control": CACHE}],  # type: ignore[typeddict-item]
                tools=request.tools,  # type: ignore[arg-type]
                messages=_marked(request.messages),  # type: ignore[arg-type]
                output_config={"effort": request.effort},  # type: ignore[typeddict-item]
                timeout=min(max(allowed.seconds, 1.0), SILENCE),
            ) as stream:
                for _ in _unbroken(stream):
                    on_event()
                final = stream.get_final_message()
        return Turn(
            [_as_sent(block) for block in final.content],
            usage_of(final),
            str(final.stop_reason),
            time.monotonic() - started,
            getattr(final, "_request_id", None),
        )


def _unbroken(stream: Iterable[Any]) -> Iterator[Any]:
    """The events of a stream; a connection that breaks in the middle is a `GenerationError` too."""
    events = iter(stream)
    while True:
        try:
            event = next(events)
        except StopIteration:
            return
        except anthropic.APIError:  # `service_errors` has the words for it
            raise
        except Exception as error:
            raise GenerationError(f"the answer broke off ({type(error).__name__})") from None
        yield event


def _marked(messages: list[Block]) -> list[Block]:
    """The messages with the prompt cache told to keep them up to the last two of the user. One
    would not do: a turn can add more blocks than the service looks back for what it has kept."""
    marked = list(messages)
    for at in [at for at, one in enumerate(messages) if one["role"] == "user"][-2:]:
        *others, last = messages[at]["content"]
        content = [*others, {**last, "cache_control": CACHE}]
        marked[at] = {"role": "user", "content": content}
    return marked


_FIELDS = {
    "text": ("text",),
    "thinking": ("thinking", "signature"),
    "redacted_thinking": ("data",),
    "tool_use": ("id", "name", "input"),
}


def _as_sent(block: Any) -> Block:
    """A block of a reply as the next request holds it, unchanged and without what the SDK adds."""
    fields = _FIELDS.get(block.type)
    if fields is None:
        raise GenerationError(f"the model answered with a block of the kind {block.type!r}")
    return {"type": block.type, **{name: getattr(block, name) for name in fields}}


class PaidTurns:
    """Refuses a turn that could pass a spend limit, and records what every other one cost."""

    def __init__(self, inner: TurnModel, guard: SpendGuard, log: CostLog) -> None:
        self._inner = inner
        self._guard = guard
        self._log = log

    @property
    def model(self) -> str:
        return self._inner.model

    def turn(self, request: TurnRequest, allowed: Allowance, on_event: OnEvent) -> Turn:
        began = False

        def watch() -> None:
            nonlocal began
            began = True
            on_event()

        started = time.monotonic()
        with self._guard.reserve(allowed.worst_usd):
            try:
                turn = self._inner.turn(request, allowed, watch)
            except BaseException:
                if began:  # it was billed, and nobody says how much: the worst case counts
                    self._append("ABORTED", Usage(), allowed.worst_usd, started)
                raise
            if not turn.recorded:
                paid = cost_usd(self.model, turn.usage) or 0.0
                self._append("TURN", turn.usage, paid, started, turn.request_id)
        return turn

    def _append(
        self, status: str, usage: Usage, paid: float, started: float, request_id: str | None = None
    ) -> None:
        self._log.append(
            LogRecord(
                model=self.model,
                prompt_version=TRACER_VERSION,
                status=status,
                from_cache=False,
                usage=usage,
                cost_usd=cost_usd(self.model, usage),
                paid_usd=paid,
                citations=0,
                invalid_citations=0,
                seconds=time.monotonic() - started,
                request_id=request_id,
            )
        )


class RecordedTurns:
    """A turn is kept under everything that led to it, so a trace that is run again sends nothing.
    `repeat` tells runs of the same question apart. Without `inner` nothing can be sent."""

    def __init__(
        self, cache: AnswerCache, model: str, inner: TurnModel | None = None, repeat: int = 0
    ) -> None:
        self._cache = cache
        self._model = model
        self._inner = inner
        self._repeat = repeat

    @property
    def model(self) -> str:
        return self._model

    def turn(self, request: TurnRequest, allowed: Allowance, on_event: OnEvent) -> Turn:
        told = [request.system, request.tools, request.messages, request.max_tokens, request.effort]
        written = json.dumps([self._model, self._repeat, *told], ensure_ascii=False, sort_keys=True)
        key = digest(written)
        kept = self._cache.get(key)
        if kept is not None:
            made = json.loads(kept.text)
            return Turn(
                made["content"], kept.usage, made["stop_reason"], kept.seconds, recorded=True
            )
        if self._inner is None:
            raise GenerationError("this turn is not recorded, and nothing may be sent")
        turn = self._inner.turn(request, allowed, on_event)
        text = json.dumps({"content": turn.content, "stop_reason": turn.stop_reason})
        self._cache.put(
            key,
            model=self._model,
            question="",
            context="",
            text=text,
            usage=turn.usage,
            seconds=turn.seconds,
            version=TRACER_VERSION,
        )
        return replace(turn, recorded=False)
