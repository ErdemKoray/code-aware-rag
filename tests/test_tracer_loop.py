"""The loop of a trace: its turns, every limit, and what it gives when it is stopped (S31)."""

from dataclasses import replace
from types import SimpleNamespace

import anthropic
import pytest
from tracer_helpers import toolbox, write

from coderag.embed.tokens import budget_tokens
from coderag.generate.base import GenerationError, Usage
from coderag.generate.cache import AnswerCache
from coderag.generate.pricing import cost_usd
from coderag.generate.spend import SpendLimitError
from coderag.tracer.fake import ScriptedTurns
from coderag.tracer.loop import Ending, Limits, Status, Step, Tracer
from coderag.tracer.model import (
    Allowance,
    ClaudeTurns,
    PaidTurns,
    RecordedTurns,
    TurnRequest,
)
from coderag.tracer.prompt import GO_ON, LAST
from coderag.tracer.render import plain, written

HAIKU = "claude-haiku-5-5"
ROWS = "".join(f"-- row {n}\n" for n in range(1, 101))
READ = ("read", {"path": "a.sql", "start": 1, "end": 100})
DONE = ("finish", {"summary": "It is stored.", "no_step": [1, 2, 3, 4]})  # no other layers here


def link(start, previous=None, path="a.sql"):
    given = {"layer": "data", "path": path, "start": start, "end": start, "explanation": "A row."}
    return ("add_link", given | {"previous": previous or 0})


@pytest.fixture
def traced(tmp_path):
    """A trace over one file with a script, and its model."""
    root = write(tmp_path / "repo", {"a.sql": ROWS})

    def run(*script, limits=Limits(), model="fake-generator", context="nothing yet", **more):  # noqa: B008
        turns = more.pop("turns", None) or ScriptedTurns(*script, model=model)
        told = []
        tracer = Tracer(
            "Where?",
            context,
            toolbox(root, None, "a.sql"),
            turns,
            limits,
            on_step=more.pop("on_step", told.append),
            **more,
        )
        return SimpleNamespace(result=tracer.run(), turns=turns, told=told)

    return run


# --- a trace --------------------------------------------------------------------------------------


def test_a_trace_reads_records_and_finishes(traced):
    made = traced([READ], [link(3), link(5, 1)], [DONE])
    result = made.result

    assert (result.status, result.ending) == (Status.COMPLETE, Ending.FINISHED)
    assert [one.citation for one in result.links] == ["a.sql:L3-3", "a.sql:L5-5"]
    assert result.links[1].previous == 1 and result.links[1].certainty == "read"
    assert result.summary == "It is stored."
    assert [step.calls for step in result.steps] == [
        ("read",),
        ("add_link",) * 2,
        ("finish",),  # the open points are shown
        ("finish",),
    ]
    assert result.steps[0].looked == ("read a.sql:L1-100",) and result.calls == 5
    # Steps and links are told as they come: a link before the step that recorded it has ended.
    assert [type(one).__name__ for one in made.told] == [
        "Step",
        "TraceLink",
        "TraceLink",
        "Step",
        "Step",
        "Step",
    ]


def test_the_messages_only_ever_grow(traced):
    requests = traced([READ], [link(3)], [DONE]).turns.requests

    for before, after in zip(requests, requests[1:], strict=False):
        assert after.messages[: len(before.messages)] == before.messages
        assert (after.system, after.tools) == (before.system, before.tools)
    roles = [message["role"] for message in requests[-1].messages]
    assert roles == ["user", "assistant"] * 3 + ["user"]
    result, more = requests[1].messages[-1]["content"]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "use_0_0"
    assert more["text"] == "You have 9 replies left."


def test_every_tool_call_is_answered_in_one_message_and_in_order(traced):
    bad = ("read", {"path": "../x", "start": 1})
    made = traced([READ, bad, ("dance", {})], [link(3), DONE])
    results = made.turns.requests[1].messages[-1]["content"][:-1]

    assert [one["tool_use_id"] for one in results] == ["use_0_0", "use_0_1", "use_0_2"]
    assert [one.get("is_error", False) for one in results] == [False, True, True]


def test_a_link_stands_on_what_was_shown_before_not_on_the_same_reply(traced):
    made = traced([READ, link(3)], [link(3)], [DONE])

    assert made.result.refused == 1 and len(made.result.links) == 1


def test_a_refused_link_can_be_corrected_before_the_end(traced):
    made = traced([READ], [link(3), link(400), DONE], [DONE])
    results = made.turns.requests[2].messages[-1]["content"]

    assert "correct it" in results[2]["content"]
    assert made.result.status is Status.COMPLETE and len(made.result.links) == 1


def test_text_alone_is_reminded_once(traced):
    made = traced("It is in a.sql.")

    assert (made.result.ending, made.result.status) == (Ending.MODEL, Status.NOT_FOUND)
    assert len(made.turns.requests) == 2
    assert made.turns.requests[1].messages[-1]["content"][0]["text"] == GO_ON


def test_a_missing_step_makes_it_partial(traced):
    gap = {"layer": "data", "what": "the table", "looked_in": [1]}
    made = traced(
        [READ],
        [link(3)],
        [("finish", {"summary": "So.", "missing": [gap], "no_step": [1, 2, 3]})],
    )

    assert (made.result.status, made.result.ending) == (Status.PARTIAL, Ending.FINISHED)
    assert made.result.missing[0].looked == ("read a.sql:L1-100",)


def test_open_points_are_shown_once_and_what_stays_open_makes_it_partial(traced):
    made = traced([READ], [link(3), link(5)], [("finish", {"summary": "So.", "no_step": [1, 9]})])
    shown = made.turns.requests[3].messages[-1]["content"][0]

    assert shown["is_error"] and "1. link 2 (a.sql:L5-5) follows no other link" in shown["content"]
    assert "2. no link is on the layer screen" in shown["content"]
    assert len(made.turns.requests) == 4 and made.result.ending is Ending.FINISHED
    assert made.result.status is Status.PARTIAL
    assert made.result.open == tuple(
        f"no link is on the layer {layer}" for layer in ("screen", "request", "endpoint")
    )
    assert "Not followed up:\n- no link is on the layer screen" in written(made.result)
    assert "layer" not in plain(made.result)  # the judge is not told


def test_in_the_last_reply_nothing_can_be_asked_back(traced):
    made = traced([READ], [link(3), DONE], limits=Limits(steps=2))

    assert made.result.ending is Ending.FINISHED and made.result.status is Status.PARTIAL
    assert len(made.result.open) == 3


def test_a_link_is_corrected_and_taken_back(traced):
    change = ("change_link", {"number": 2, "previous": 1, "rules": "Only ten rows."})
    made = traced(
        [READ], [link(3), link(5), link(7, 2)], [change, ("withdraw_link", {"number": 1})], [DONE]
    )
    result = made.result

    assert [(one.id, one.previous) for one in result.links] == [(2, None), (3, 2)]
    assert (result.changed, result.withdrawn, result.status) == (1, 1, Status.COMPLETE)
    told = [(type(one).__name__, one.id) for one in made.told if not isinstance(one, Step)]
    assert told[3:] == [("TraceLink", 2), ("Withdrawn", 1), ("TraceLink", 2)]
    assert "1. **data**: A row. Only ten rows. [a.sql:L5-5]" in plain(result)


def test_a_refused_correction_holds_the_end_back(traced):
    made = traced([READ], [link(3), ("change_link", {"number": 1, "start": 400}), DONE], [DONE])

    assert (
        "a link above was refused" in made.turns.requests[2].messages[-1]["content"][2]["content"]
    )
    assert made.result.links[0].start_line == 3


def test_a_reply_that_was_cut_does_not_do_its_last_call(traced):
    turns = ScriptedTurns([READ], [link(3), link(4)], [DONE], stop_reason="max_tokens")
    made = traced(turns=turns)

    # The only call of the first reply was cut, so nothing was read.
    assert made.result.looked == () and made.result.links == ()


def test_no_more_than_so_many_tools_in_one_reply(traced):
    made = traced([READ] * 14, [DONE])

    assert len(made.result.looked) == 12


# --- limits ---------------------------------------------------------------------------------------


def test_the_number_of_steps(traced):
    made = traced([READ], [link(3)], [READ], limits=Limits(steps=3))

    assert made.result.ending is Ending.STEPS and len(made.turns.requests) == 3
    assert (made.result.status, len(made.result.links)) == (Status.PARTIAL, 1)
    assert made.turns.requests[2].messages[-1]["content"][-1]["text"] == LAST
    assert made.result.steps[2].looked == ()  # looking in the last reply would show nobody anything


def test_a_single_step_is_told_at_once_that_it_is_the_last(traced):
    made = traced([DONE], limits=Limits(steps=1))

    assert made.turns.requests[0].messages[0]["content"][-1]["text"] == LAST


def test_the_tokens_of_one_request(traced):
    """The prompt grows by what the tools add; the sum of the requests is far from its limit."""
    first = traced([READ], [DONE]).result.steps[0]
    limit = first.expected_tokens + 100
    made = traced([READ], limits=Limits(prompt_tokens=limit, total_tokens=10_000_000))

    assert made.result.ending is Ending.PROMPT_TOKENS
    assert all(step.expected_tokens <= limit for step in made.result.steps)
    assert made.result.usage.prompt_tokens < 10_000_000


def test_a_context_that_is_too_long_is_never_sent(traced):
    made = traced([DONE], context="word " * 50_000)

    assert made.result.ending is Ending.PROMPT_TOKENS and made.turns.requests == []
    assert made.result.status is Status.NOT_FOUND


def test_the_tokens_of_all_requests_together(traced):
    """Every single request is far below its own limit; their sum is not."""
    limits = Limits(steps=50, prompt_tokens=10_000_000, total_tokens=40_000)
    made = traced([("search", {"query": "x"})], limits=limits)
    result = made.result
    used = result.usage.prompt_tokens + result.usage.output_tokens

    assert result.ending is Ending.TOTAL_TOKENS and len(result.steps) > 2
    assert used <= 40_000
    assert max(step.expected_tokens for step in result.steps) < 40_000 / 2


def test_the_time(traced):
    ticks = iter(range(0, 10_000, 5))
    made = traced([READ], limits=Limits(seconds=60), clock=lambda: float(next(ticks)))

    assert made.result.ending is Ending.TIME and made.result.steps


def test_the_time_ends_a_reply_that_is_being_written(traced):
    made = traced([READ], turns=ScriptedTurns([READ], wait=0.05), limits=Limits(seconds=0.04))

    assert made.result.ending is Ending.TIME and made.result.steps == ()


def test_the_time_the_context_took_counts(traced):
    made = traced([READ], limits=Limits(seconds=60), elapsed=61.0)

    assert made.result.ending is Ending.TIME and made.turns.requests == []


def test_the_cost_is_checked_before_sending_against_the_worst_case(traced):
    limits = Limits(steps=50, cost_usd=0.01)
    made = traced([("search", {"query": "x"})], limits=limits, model=HAIKU)
    result, allowed = made.result, made.turns.allowed

    assert result.ending is Ending.COST and len(result.steps) > 2
    spent = 0.0
    for step, one in zip(result.steps, allowed, strict=True):
        worst = Usage(cache_write_tokens=step.expected_tokens, output_tokens=limits.max_tokens)
        assert one.worst_usd == cost_usd(HAIKU, worst)
        assert spent + one.worst_usd <= limits.cost_usd  # before it was sent
        assert step.cost_usd <= one.worst_usd
        spent += step.cost_usd
    assert result.cost_usd == pytest.approx(spent) and result.cost_usd <= limits.cost_usd


def test_a_trace_that_cannot_be_paid_sends_nothing(traced):
    made = traced([DONE], limits=Limits(cost_usd=0.0001), model=HAIKU)

    assert made.result.ending is Ending.COST and made.turns.requests == []


def test_the_last_request_is_announced_before_a_limit_is_reached(traced):
    made = traced(
        [("search", {"query": "x"})], limits=Limits(steps=50, cost_usd=0.012), model=HAIKU
    )
    told = [
        message["content"][-1]["text"] == LAST
        for message in made.turns.requests[-1].messages
        if message["role"] == "user"
    ]

    assert any(told)


@pytest.mark.parametrize("field", ["steps", "prompt_tokens", "total_tokens", "seconds", "cost_usd"])
def test_a_limit_of_nothing_is_no_limit(field):
    with pytest.raises(ValueError):
        replace(Limits(), **{field: 0})


def test_the_next_prompt_is_estimated_from_above(traced):
    made = traced([READ], [link(3)], [READ], [DONE])

    for step in made.result.steps:
        assert step.usage.prompt_tokens <= step.expected_tokens


# --- stopping and failing -------------------------------------------------------------------------


def test_cancelling_between_two_requests_keeps_what_was_found(traced):
    stopped = []
    made = traced(
        [READ],
        [link(3)],
        [READ],
        cancelled=lambda: bool(stopped),
        on_step=lambda one: (
            stopped.append(1) if isinstance(one, Step) and one.number == 2 else None
        ),
    )

    assert made.result.ending is Ending.CANCELLED and len(made.turns.requests) == 2
    assert (made.result.status, len(made.result.links)) == (Status.PARTIAL, 1)


def test_cancelling_while_the_model_writes_counts_the_worst_case(traced):
    asked = []

    def cancelled():
        asked.append(1)
        return len(asked) > 1  # not before the request, but at its first event

    made = traced([READ], cancelled=cancelled, model=HAIKU)

    assert made.result.ending is Ending.CANCELLED and made.result.steps == ()
    assert made.result.cost_usd == made.turns.allowed[0].worst_usd > 0


def test_a_failure_after_the_first_reply_keeps_what_was_found(traced):
    made = traced([READ], [link(3)], GenerationError("the service is away"))

    assert made.result.ending is Ending.MODEL and made.result.detail == "the service is away"
    assert len(made.result.links) == 1


@pytest.mark.parametrize("error", [GenerationError("away"), SpendLimitError("no money")])
def test_a_failure_before_anything_was_found_is_raised(traced, error):
    with pytest.raises(type(error)):
        traced(error)


def test_the_spend_limit_of_the_day_ends_a_trace(traced):
    made = traced([READ], SpendLimitError("spent $0.50 today"))

    assert made.result.ending is Ending.SPEND_LIMIT and made.result.steps


def test_a_refusal_ends_the_trace(traced):
    made = traced(turns=ScriptedTurns("", stop_reason="refusal"))

    assert made.result.ending is Ending.MODEL and "refused" in made.result.detail


# --- the layers around the model ------------------------------------------------------------------

REQUEST = TurnRequest(
    "rules", [], [{"role": "user", "content": [{"type": "text", "text": "x"}]}], 9, "low"
)
ALLOWED = Allowance(0.5, 60.0)


def never():
    return None


def test_a_recorded_turn_is_not_asked_again(tmp_path):
    cache = AnswerCache.open(tmp_path / "turns.sqlite")
    inner = ScriptedTurns([READ], model=HAIKU)
    first = RecordedTurns(cache, HAIKU, inner).turn(REQUEST, ALLOWED, never)
    again = RecordedTurns(cache, HAIKU).turn(REQUEST, ALLOWED, never)

    assert (again.content, again.usage, again.stop_reason) == (
        first.content,
        first.usage,
        first.stop_reason,
    )
    assert again.recorded and not first.recorded and len(inner.requests) == 1
    with pytest.raises(GenerationError):  # another run of the same question is another turn
        RecordedTurns(cache, HAIKU, repeat=1).turn(REQUEST, ALLOWED, never)
    with pytest.raises(GenerationError):
        RecordedTurns(cache, HAIKU).turn(replace(REQUEST, effort="high"), ALLOWED, never)
    cache.close()


def test_recorded_turns_take_the_time_they_took_and_cost_nothing_again(traced, tmp_path):
    cache = AnswerCache.open(tmp_path / "turns.sqlite")
    asked = ScriptedTurns([READ], [link(3)], [DONE], model=HAIKU, wait=0.02)
    first = traced(turns=RecordedTurns(cache, HAIKU, asked)).result
    again = traced(turns=RecordedTurns(cache, HAIKU)).result

    assert (again.links, again.cost_usd) == (first.links, first.cost_usd)
    assert first.paid_usd == first.cost_usd > 0 and again.paid_usd == 0
    assert again.seconds >= 0.06
    cache.close()


class Guard:
    def __init__(self):
        self.held = []

    def reserve(self, worst):
        self.held.append(worst)
        from contextlib import nullcontext

        return nullcontext()


def test_a_paid_turn_is_reserved_at_its_worst_case_and_recorded():
    guard, log = Guard(), []
    inner = ScriptedTurns([READ], model=HAIKU)
    turn = PaidTurns(inner, guard, log).turn(REQUEST, ALLOWED, never)

    assert guard.held == [0.5]
    (record,) = log
    assert record.paid_usd == cost_usd(HAIKU, turn.usage) and record.status == "TURN"


def test_a_turn_that_breaks_off_is_recorded_at_its_worst_case():
    log = []

    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        PaidTurns(ScriptedTurns([READ], model=HAIKU), Guard(), log).turn(REQUEST, ALLOWED, stop)
    assert [(record.status, record.paid_usd) for record in log] == [("ABORTED", 0.5)]

    with pytest.raises(GenerationError):  # nothing came, so nothing was billed
        PaidTurns(ScriptedTurns(GenerationError("x")), Guard(), log).turn(REQUEST, ALLOWED, never)
    assert len(log) == 1


class Stream:
    def __init__(self, events, final):
        self._events, self._final = events, final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for event in self._events:
            if isinstance(event, Exception):
                raise event
            yield event

    def get_final_message(self):
        return self._final


def claude(events=("a", "b"), content=(), error=None):
    usage = SimpleNamespace(
        input_tokens=1, output_tokens=2, cache_creation_input_tokens=3, cache_read_input_tokens=None
    )
    final = SimpleNamespace(content=content, usage=usage, stop_reason="tool_use", _request_id="r")
    calls = []

    def stream(**arguments):
        calls.append(arguments)
        if error:
            raise error
        return Stream(events, final)

    client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    return ClaudeTurns("sk-key", HAIKU, client=client), calls


def test_what_is_sent_to_claude():
    blocks = [
        SimpleNamespace(type="thinking", thinking="", signature="sig", extra=1),
        SimpleNamespace(type="text", text="hm", parsed_output=None),
        SimpleNamespace(type="tool_use", id="t", name="read", input={"path": "a"}, caller=None),
    ]
    model, calls = claude(content=blocks)
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "c"}]},
        {"role": "user", "content": [{"type": "text", "text": "d"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "e"}]},
        {"role": "user", "content": [{"type": "text", "text": "f"}]},
    ]
    events = []
    turn = model.turn(replace(REQUEST, messages=messages), ALLOWED, lambda: events.append(1))

    (call,) = calls
    assert call["model"] == HAIKU and call["output_config"] == {"effort": "low"}
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    marked = [
        block["text"]
        for message in call["messages"]
        for block in message["content"]
        if "cache_control" in block
    ]
    assert marked == ["d", "f"]  # with the system at most the four that are allowed
    assert "cache_control" not in str(messages)  # what is kept stays as it was
    assert not {"thinking", "tool_choice", "temperature", "fallbacks"} & set(call)
    assert call["timeout"] == 30.0
    assert turn.content == [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "text", "text": "hm"},
        {"type": "tool_use", "id": "t", "name": "read", "input": {"path": "a"}},
    ]
    assert (turn.usage, turn.request_id, len(events)) == (Usage(1, 2, 3, 0), "r", 2)


def test_what_can_go_wrong_at_claude_is_one_kind_of_error():
    for broken in (
        claude(events=("a", OSError("reset")))[0],
        claude(content=[SimpleNamespace(type="surprise")])[0],
        claude(error=anthropic.APIConnectionError(request=None))[0],
    ):
        with pytest.raises(GenerationError) as raised:
            broken.turn(REQUEST, ALLOWED, never)
        assert "sk-key" not in str(raised.value)


def test_the_first_prompt_counts_the_tools_and_the_instructions(traced):
    request = traced([DONE]).turns.requests[0]
    told = budget_tokens(request.system + str(request.tools) + str(request.messages))

    assert traced([DONE]).result.steps[0].expected_tokens >= told
