"""A cited answer for a question and its context (decision G9).

The steps: the context is the pack of sprint 14, written with a line number before every line
(the model can then cite exact lines); the answer cache is asked first; on a miss the generator
writes the answer, streamed; the status line (`STATUS: ANSWERED` or `STATUS: NOT_FOUND`, the
first line of the reply) is taken off; every citation is checked against the blocks of the pack;
the call is logged with its tokens and cost. A call that would take the spend over a limit is
refused before anything is sent; one that breaks off after text has arrived was billed, so it is
logged at its worst case.
"""

import logging
import sqlite3
import time
from contextlib import nullcontext
from dataclasses import dataclass

from coderag.context.pack import Pack
from coderag.embed.tokens import budget_tokens
from coderag.generate.base import (
    Generation,
    GenerationRequest,
    Generator,
    OnText,
    Usage,
)
from coderag.generate.cache import AnswerCache, cache_key
from coderag.generate.citations import Checked, check_citations, invalid
from coderag.generate.log import AnswerLog, LogRecord
from coderag.generate.pricing import PRICES, cost_usd
from coderag.generate.prompt import (
    PROMPT_VERSION,
    STATUS_ANSWERED,
    STATUS_LINE,
    STATUS_NOT_FOUND,
    SYSTEM_PROMPT,
)
from coderag.generate.spend import SpendGuard, SpendLimitError

logger = logging.getLogger(__name__)

STATUS_UNKNOWN = "UNKNOWN"  # the reply did not start with a status line
STATUS_ABORTED = "ABORTED"  # in the log only: the reply broke off before its end

__all__ = [
    "STATUS_ABORTED",
    "STATUS_UNKNOWN",
    "Answer",
    "AnswerParams",
    "SpendLimitError",
    "StatusFilter",
    "answer_question",
    "split_status",
    "worst_case_usd",
]


@dataclass(frozen=True, slots=True)
class AnswerParams:
    max_tokens: int = 2_000
    effort: str = "low"


@dataclass(frozen=True, slots=True)
class Answer:
    text: str  # without the status line
    status: str  # ANSWERED, NOT_FOUND or UNKNOWN
    model: str
    usage: Usage  # of the call that made it (a cached answer: of the first call)
    cost_usd: float | None  # of that call at the list price
    paid_usd: float  # what this run paid
    from_cache: bool
    stop_reason: str
    seconds: float
    citations: tuple[Checked, ...]
    context_tokens: int  # the context as sent, counted for the budget (an upper estimate)
    request_id: str | None = None

    @property
    def invalid_citations(self) -> tuple[Checked, ...]:
        return tuple(invalid(self.citations))

    @property
    def uncited(self) -> bool:
        """An answer that says it found something and cites nothing."""
        return self.status == STATUS_ANSWERED and not self.citations


def split_status(reply: str) -> tuple[str, str]:
    """The status of a reply and its text without the status line."""
    head, _, rest = reply.partition("\n")
    if head.strip().startswith(STATUS_LINE):
        value = head.strip()[len(STATUS_LINE) :].strip().upper()
        status = value if value in (STATUS_ANSWERED, STATUS_NOT_FOUND) else STATUS_UNKNOWN
        return status, rest.lstrip("\n").rstrip()
    return STATUS_UNKNOWN, reply.strip()


class StatusFilter:
    """Passes a streamed reply on without its first line when that is the status line."""

    def __init__(self, out: OnText) -> None:
        self._out = out
        self._held = ""
        self._open = False  # the first line has been dealt with

    def feed(self, piece: str) -> None:
        if self._open:
            self._out(piece)
            return
        self._held += piece
        if "\n" in self._held:
            head, _, rest = self._held.partition("\n")
            self._open = True
            self._held = ""
            if head.strip().startswith(STATUS_LINE):
                rest = rest.lstrip("\n")
            else:
                rest = head + "\n" + rest
            if rest:
                self._out(rest)
        elif len(self._held) >= len(STATUS_LINE) and not self._held.startswith(STATUS_LINE):
            self._open = True  # the reply has no status line: let it through
            held, self._held = self._held, ""
            self._out(held)

    def finish(self) -> None:
        if not self._open and self._held and not self._held.startswith(STATUS_LINE):
            self._out(self._held)
        self._open = True
        self._held = ""


def worst_case_usd(model: str, request: GenerationRequest) -> float | None:
    """What the call costs at most: the whole prompt written to the prompt cache (the dearest way
    to send it), the output up to the limit."""
    known = PRICES.get(model)
    if known is None:
        return None
    prompt = budget_tokens(request.system + request.context + request.question)
    return cost_usd(model, Usage(cache_write_tokens=prompt, output_tokens=request.max_tokens))


def answer_question(
    question: str,
    pack: Pack,
    generator: Generator,
    *,
    params: AnswerParams | None = None,
    cache: AnswerCache | None = None,
    log: AnswerLog | None = None,
    guard: SpendGuard | None = None,
    on_text: OnText | None = None,
    keep_cut: bool = False,
) -> Answer:
    """Answer the question from the pack, from the cache when it has been asked before.

    A reply cut at the output limit is not kept, so asking again asks the model again. With
    `keep_cut` (an evaluation, which must give the same numbers when it is run again) it is kept
    under a key of its own, which a call without `keep_cut` never reads, and it stays marked as
    cut.
    """
    params = params or AnswerParams()
    context = pack.render(numbered=True)
    request = GenerationRequest(SYSTEM_PROMPT, context, question, params.max_tokens, params.effort)
    key = cache_key(
        generator.model, question, context, effort=params.effort, max_tokens=params.max_tokens
    )
    cached = cache.get(key) if cache is not None else None
    stop_reason = "end_turn"
    cut_key = f"{key}:max_tokens"
    if cached is None and keep_cut and cache is not None:
        cached = cache.get(cut_key)
        stop_reason = "max_tokens"
    worst = worst_case_usd(generator.model, request) or 0.0
    held = guard.reserve(worst) if guard is not None and cached is None else nullcontext()
    with held:  # the line of the log is written before the reservation is given up
        if cached is not None:
            generation = Generation(cached.text, generator.model, cached.usage, stop_reason)
            seconds = cached.seconds
            status, body = split_status(cached.text)
            if on_text is not None and body:
                on_text(body)
        else:
            shown = StatusFilter(on_text) if on_text is not None else None
            received = False

            def take(piece: str) -> None:
                nonlocal received
                received = True
                if shown is not None:
                    shown.feed(piece)

            started = time.monotonic()
            try:
                generation = generator.generate(request, take)
            except BaseException:  # also a reader that went away, or Ctrl+C
                if received and log is not None:
                    log.append(_aborted(generator.model, question, worst, started))
                raise
            if shown is not None:
                shown.finish()
            seconds = generation.seconds
            status, body = split_status(generation.text)
            kept = generation.stop_reason == "end_turn" or (
                keep_cut and generation.stop_reason == "max_tokens"
            )
            if cache is not None and kept and generation.text.strip():
                try:  # the call is paid for: it must reach the log and the reader
                    cache.put(
                        key if generation.stop_reason == "end_turn" else cut_key,
                        model=generator.model,
                        question=question,
                        context=context,
                        text=generation.text,
                        usage=generation.usage,
                        seconds=seconds,
                    )
                except (sqlite3.Error, OSError):
                    logger.warning("the answer could not be kept in the cache", exc_info=True)
        cost = cost_usd(generator.model, generation.usage)
        paid = 0.0 if cached is not None else (cost or 0.0)
        checked = tuple(check_citations(body, pack.parts))
        result = Answer(
            text=body,
            status=status,
            model=generator.model,
            usage=generation.usage,
            cost_usd=cost,
            paid_usd=paid,
            from_cache=cached is not None,
            stop_reason=generation.stop_reason,
            seconds=seconds,
            citations=checked,
            context_tokens=pack.tokens,
            request_id=generation.request_id,
        )
        if log is not None:
            log.append(
                LogRecord(
                    model=generator.model,
                    prompt_version=PROMPT_VERSION,
                    question=question,
                    status=status,
                    from_cache=result.from_cache,
                    usage=generation.usage,
                    cost_usd=cost,
                    paid_usd=paid,
                    citations=len(checked),
                    invalid_citations=len(result.invalid_citations),
                    seconds=seconds,
                    request_id=generation.request_id,
                )
            )
    return result


def _aborted(model: str, question: str, worst: float, started: float) -> LogRecord:
    """The line of a call that broke off: its usage is unknown, so it counts at its worst case."""
    return LogRecord(
        model=model,
        prompt_version=PROMPT_VERSION,
        question=question,
        status=STATUS_ABORTED,
        from_cache=False,
        usage=Usage(),
        cost_usd=None,
        paid_usd=worst,
        citations=0,
        invalid_citations=0,
        seconds=time.monotonic() - started,
    )
