"""The loop of a trace: ask the model, do what it asks, until it is done or a limit is reached.

Every limit is checked **before** a request is sent, against what that request can cost at most.
Two of them count tokens: `prompt_tokens` is the prompt of a single request, `total_tokens` the
prompts and outputs of all of them. The size of the next prompt is not known before it is sent, so
it is estimated from above: what the service counted last, plus twice our own count of what was
added. Whatever ends the trace, the links recorded so far are its result.
"""

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from coderag.config import Settings
from coderag.context.pack import Part
from coderag.embed.tokens import budget_tokens
from coderag.generate.base import GenerationError, Usage
from coderag.generate.ledger import LedgerError
from coderag.generate.pricing import cost_usd
from coderag.generate.spend import SpendLimitError
from coderag.tracer.chain import Missing, TraceLink, Withdrawn
from coderag.tracer.model import Allowance, Block, Turn, TurnModel, TurnRequest
from coderag.tracer.prompt import GO_ON, LAST, SYSTEM, asking, left, opening
from coderag.tracer.tools import LOOKING, NOTING, TOOLS, Result, Toolbox

CALLS = 12  # tools that look, in one turn
SAFETY = 2  # the service counted at most 1.92 times what we do (sprint 27)
FRAME = 40  # tokens around a block: its kind, the id of the call it answers
TYPICAL_RESULTS = 3_000  # tokens that the tools add in a turn, to see the last one coming


@dataclass(frozen=True, slots=True)
class Limits:
    steps: int = 10  # requests to the model
    prompt_tokens: int = 60_000  # of one request
    total_tokens: int = 350_000  # of all requests, prompts and outputs
    seconds: float = 90.0
    cost_usd: float = 0.02
    max_tokens: int = 4_000  # what one reply may write

    def __post_init__(self) -> None:
        if min(self.steps, self.prompt_tokens, self.total_tokens, self.max_tokens) < 1:
            raise ValueError("steps and tokens of a trace must be at least 1")
        if self.seconds <= 0 or self.cost_usd <= 0:
            raise ValueError("the time and the cost of a trace must be more than 0")

    @classmethod
    def from_settings(cls, settings: Settings) -> "Limits":
        return cls(
            settings.trace_max_steps,
            settings.trace_max_prompt_tokens,
            settings.trace_max_total_tokens,
            settings.trace_max_seconds,
            settings.trace_max_usd,
            settings.trace_step_max_tokens,
        )


class Ending(StrEnum):
    FINISHED = "finished"  # the model said so
    STEPS = "steps"
    PROMPT_TOKENS = "prompt_tokens"
    TOTAL_TOKENS = "total_tokens"
    TIME = "time"
    COST = "cost"
    SPEND_LIMIT = "spend_limit"  # the daily or monthly limit
    CANCELLED = "cancelled"
    MODEL = "model"  # it refused, failed, or wrote nothing that can be used


class Status(StrEnum):
    COMPLETE = "complete"  # the model finished, misses nothing and left no open point
    PARTIAL = "partial"
    NOT_FOUND = "not_found"  # not one link


@dataclass(frozen=True, slots=True)
class Step:
    """One request and what was done with its reply."""

    number: int
    calls: tuple[str, ...]  # the names of the tools, in the order of the reply
    looked: tuple[str, ...]  # what was looked for, as the program recorded it
    usage: Usage
    expected_tokens: int  # the prompt as it was estimated before it was sent
    cost_usd: float
    seconds: float


@dataclass(frozen=True, slots=True)
class Trace:
    question: str
    model: str
    status: Status
    ending: Ending
    links: tuple[TraceLink, ...]
    missing: tuple[Missing, ...]
    summary: str
    refused: int  # links that were not recorded because their lines could not be checked
    looked: tuple[str, ...]
    steps: tuple[Step, ...]
    cost_usd: float  # at the list price; a turn that broke off at its worst case
    paid_usd: float  # 0 for recorded turns
    seconds: float
    seen: tuple[Part, ...] = field(repr=False, default=())  # every line the model was shown
    detail: str = ""  # what went wrong at the service
    open: tuple[str, ...] = ()  # what the program knows of and the chain does not answer
    changed: int = 0  # links that were corrected
    withdrawn: int = 0

    @property
    def usage(self) -> Usage:
        return sum((step.usage for step in self.steps), Usage())

    @property
    def calls(self) -> int:
        return sum(len(step.calls) for step in self.steps)


class Stop(Exception):
    """Ends the trace; what was found stays."""

    def __init__(self, ending: Ending, detail: str = "") -> None:
        super().__init__(ending)
        self.ending = ending
        self.detail = detail


# A link that was told before is told again when it has changed, under the same number.
OnStep = Callable[[Step | TraceLink | Withdrawn], None]


def never() -> bool:
    return False


def nobody(event: Step | TraceLink | Withdrawn) -> None:
    return None


class Tracer:
    """One trace. `elapsed` is the time the question has taken before (its context)."""

    def __init__(
        self,
        question: str,
        context: str,
        tools: Toolbox,
        model: TurnModel,
        limits: Limits,
        effort: str = "medium",
        *,
        cancelled: Callable[[], bool] = never,
        on_step: OnStep = nobody,
        elapsed: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._question = question
        self._tools = tools
        self._model = model
        self._limits = limits
        self._effort = effort
        self._cancelled = cancelled
        self._tell = on_step
        self._clock = clock
        self._began = clock() - elapsed
        self._replayed = 0.0  # seconds that recorded turns took when they were asked
        self._steps: list[Step] = []
        self._cost = 0.0
        self._paid = 0.0
        self._used = 0  # tokens of all requests
        self._reminded = False
        first = [
            {"type": "text", "text": opening(context)},
            {"type": "text", "text": asking(question)},
        ]
        fixed = SYSTEM + json.dumps(TOOLS, ensure_ascii=False)
        self._expected = SAFETY * budget_tokens(fixed) + _at_most(first)
        self._messages: list[Block] = [{"role": "user", "content": first}]
        if limits.steps == 1:
            self._add([{"type": "text", "text": LAST}])

    # --- limits ----------------------------------------------------------------------------------

    def _elapsed(self) -> float:
        return self._clock() - self._began + self._replayed

    def _worst(self, prompt: int) -> float:
        """The whole prompt written to the cache, the dearest way to send it, and a full output."""
        usage = Usage(cache_write_tokens=prompt, output_tokens=self._limits.max_tokens)
        return cost_usd(self._model.model, usage) or 0.0

    def _reached(self) -> Ending | None:
        """The limit that the next request could pass."""
        limits, prompt = self._limits, self._expected
        if len(self._steps) >= limits.steps:
            return Ending.STEPS
        if prompt > limits.prompt_tokens:
            return Ending.PROMPT_TOKENS
        if self._used + prompt + limits.max_tokens > limits.total_tokens:
            return Ending.TOTAL_TOKENS
        if self._elapsed() >= limits.seconds:
            return Ending.TIME
        if self._cost + self._worst(prompt) > limits.cost_usd:
            return Ending.COST
        return None

    def _is_last(self) -> bool:
        """Whether no other request is likely to fit after the next one. Only an announcement: the
        limits are checked again when it comes to that."""
        limits, last = self._limits, self._steps[-1]
        after = self._expected + last.usage.output_tokens + TYPICAL_RESULTS
        mean = self._elapsed() / len(self._steps)
        return (
            len(self._steps) + 1 >= limits.steps
            or after > limits.prompt_tokens
            or self._used + self._expected + after + limits.max_tokens > limits.total_tokens
            or self._elapsed() + 2 * mean > limits.seconds
            or self._cost + last.cost_usd + self._worst(after) > limits.cost_usd
        )

    def _watch(self) -> None:
        """Called while the model writes."""
        if self._cancelled():
            raise Stop(Ending.CANCELLED)
        if self._elapsed() >= self._limits.seconds:
            raise Stop(Ending.TIME)

    # --- the turns -------------------------------------------------------------------------------

    def _add(self, content: list[Block]) -> None:
        """More for the model: a new message, or more of the one that was not sent yet."""
        if self._messages[-1]["role"] == "user":
            self._messages[-1]["content"] += content
        else:
            self._messages.append({"role": "user", "content": content})
        self._expected += _at_most(content)

    def _ask(self) -> Turn:
        if self._cancelled():
            raise Stop(Ending.CANCELLED)
        reached = self._reached()
        if reached is not None:
            raise Stop(reached)
        worst = self._worst(self._expected)
        request = TurnRequest(
            SYSTEM, TOOLS, list(self._messages), self._limits.max_tokens, self._effort
        )
        allowed = Allowance(worst, self._limits.seconds - self._elapsed())
        began = False

        def watch() -> None:
            nonlocal began
            began = True
            self._watch()

        try:
            turn = self._model.turn(request, allowed, watch)
        except BaseException:
            if began:  # billed, and nobody says how much
                self._cost += worst
                self._paid += worst
            raise
        if turn.recorded:
            self._replayed += turn.seconds
        return turn

    def _step(self) -> bool:
        """One request and what it asks for; whether the trace goes on."""
        expected = self._expected
        turn = self._ask()
        usage = turn.usage
        cost = cost_usd(self._model.model, usage) or 0.0
        self._cost += cost
        self._paid += 0.0 if turn.recorded else cost
        self._used += usage.prompt_tokens + usage.output_tokens
        self._expected = usage.prompt_tokens + usage.output_tokens
        wanted = [block for block in turn.content if block["type"] == "tool_use"]
        before = len(self._tools.looked)
        last = len(self._steps) + 1 >= self._limits.steps
        results, finished = self._use(wanted, turn.stop_reason == "max_tokens", last)
        step = Step(
            len(self._steps) + 1,
            tuple(block["name"] for block in wanted),
            tuple(self._tools.looked[before:]),
            usage,
            expected,
            cost,
            turn.seconds,
        )
        self._steps.append(step)
        self._tell(step)
        if finished:
            return False
        if turn.stop_reason == "refusal":
            raise Stop(Ending.MODEL, "the model refused to answer")
        if not turn.content:
            raise Stop(Ending.MODEL, "the model wrote nothing")
        self._messages.append({"role": "assistant", "content": turn.content})
        if results:
            self._add(results)
        elif self._reminded:
            raise Stop(Ending.MODEL, "the model ended without finishing the trace")
        else:
            self._reminded = True
            self._add([{"type": "text", "text": GO_ON}])
        replies = 1 if self._is_last() else self._limits.steps - len(self._steps)
        self._add([{"type": "text", "text": left(replies)}])
        return True

    def _use(self, wanted: Sequence[Block], cut: bool, last: bool) -> tuple[list[Block], bool]:
        """Do what a reply asks for. What it writes down comes first: it must stand on what was
        shown before, not on what the same reply asks to see."""
        done: dict[int, Result] = {}
        refused = False
        self._tools.last = last
        looking = [at for at, block in enumerate(wanted) if block["name"] in LOOKING]
        too_many = set(looking[CALLS:])
        order = sorted(
            range(len(wanted)), key=lambda at: (_rank(wanted[at]["name"]), at)
        )  # links, then the end, then what looks
        for at in order:
            block = wanted[at]
            name = block["name"]
            if self._cancelled():
                raise Stop(Ending.CANCELLED)
            if at in too_many:
                result = Result(f"not done: at most {CALLS} of these in one reply", ok=False)
            elif cut and at == len(wanted) - 1:
                result = Result("not done: your reply was cut before it ended", ok=False)
            elif last and name in LOOKING:
                result = Result("not done: this was the last reply", ok=False)
            elif name == "finish" and refused and not last:
                result = Result("not finished: a link above was refused; correct it", ok=False)
            else:
                result = self._tools.run(name, block["input"])
            refused = refused or (name in NOTING and not result.ok)
            done[at] = result
            if result.link is not None:
                self._tell(result.link)
            if result.withdrawn is not None:
                self._tell(result.withdrawn)
            for link in result.changed:
                self._tell(link)
            if result.finished:
                return [], True
        return [
            {
                "type": "tool_result",
                "tool_use_id": wanted[at]["id"],
                "content": done[at].text,
                **({} if done[at].ok else {"is_error": True}),
            }
            for at in range(len(wanted))
        ], False

    def run(self) -> Trace:
        """The whole trace. A failure before the first reply is raised: then there is nothing."""
        ending, detail = Ending.FINISHED, ""
        try:
            while self._step():
                pass
        except Stop as stop:
            ending, detail = stop.ending, stop.detail
        except LedgerError:
            raise
        except SpendLimitError as error:
            if not self._steps:
                raise
            ending, detail = Ending.SPEND_LIMIT, str(error)
        except GenerationError as error:
            if not self._steps:
                raise
            ending, detail = Ending.MODEL, str(error)
            if self._elapsed() >= self._limits.seconds:  # the service did not answer in time
                ending = Ending.TIME
        return self._result(ending, detail)

    def _result(self, ending: Ending, detail: str) -> Trace:
        chain = self._tools.chain
        status = Status.PARTIAL if chain.links else Status.NOT_FOUND
        if chain.links and ending is Ending.FINISHED and not chain.missing and not chain.open:
            status = Status.COMPLETE
        return Trace(
            question=self._question,
            model=self._model.model,
            status=status,
            ending=ending,
            links=tuple(chain.links),
            missing=tuple(chain.missing),
            summary=chain.summary,
            refused=chain.refused,
            looked=tuple(self._tools.looked),
            steps=tuple(self._steps),
            cost_usd=self._cost,
            paid_usd=self._paid,
            seconds=self._elapsed(),
            seen=tuple(chain.seen.parts()),
            detail=detail,
            open=tuple(chain.open),
            changed=chain.changed,
            withdrawn=chain.withdrawn,
        )


def _rank(name: str) -> int:
    return 0 if name in NOTING else 1 if name == "finish" else 2


def _at_most(content: Sequence[Block]) -> int:
    """The tokens of blocks, estimated from above."""
    return SAFETY * budget_tokens(_text(content)) + FRAME * len(content)


def _text(content: Sequence[dict[str, Any]]) -> str:
    return "\n".join(str(block.get("text") or block.get("content") or "") for block in content)
