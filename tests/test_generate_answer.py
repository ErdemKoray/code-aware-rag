import sqlite3
from dataclasses import replace

import pytest
from generate_helpers import make_pack
from ledger_helpers import event_rows, ledger_of, settings_of, spend_rows

from coderag.context.pack import Pack
from coderag.embed.tokens import budget_tokens
from coderag.generate.answer import (
    AnswerParams,
    SpendLimitError,
    StatusFilter,
    answer_question,
    split_status,
    worst_case_usd,
)
from coderag.generate.base import GenerationError, GenerationRequest, Usage
from coderag.generate.cache import AnswerCache
from coderag.generate.fake import FakeGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord
from coderag.generate.pricing import cost_usd
from coderag.generate.spend import SpendGuard

PACK = make_pack(("fastapi/routing.py", 100, 150), ("app/main.py", 5, 9))
MODEL = "claude-haiku-5-5"  # a name with a price, the fake does the writing


def test_the_answer_is_cited_checked_and_has_no_status_line():
    answer = answer_question("How does it route?", PACK, FakeGenerator(MODEL))

    assert answer.status == "ANSWERED" and answer.text.startswith("The code is in")
    assert "STATUS" not in answer.text
    assert len(answer.citations) == 1 and not answer.invalid_citations
    assert answer.model == MODEL and not answer.from_cache
    assert answer.cost_usd is not None and answer.paid_usd == answer.cost_usd > 0


def test_the_model_is_given_the_numbered_context_and_the_fixed_instructions():
    fake = FakeGenerator()

    answer_question("How?", PACK, fake, params=AnswerParams(max_tokens=300, effort="medium"))

    (sent,) = fake.requests
    assert sent.context == PACK.render(numbered=True) and "100| line 100" in sent.context
    assert (sent.question, sent.max_tokens, sent.effort) == ("How?", 300, "medium")
    assert sent.system.startswith("You answer questions about a Python code base")


def test_invalid_citations_are_reported_not_dropped():
    answer = answer_question("How?", PACK, FakeGenerator(bad_citation=True))

    assert len(answer.citations) == 2
    (bad,) = answer.invalid_citations
    assert bad.citation.path == "no/such_file.py" and "not in the context" in bad.reason
    assert "no/such_file.py" in answer.text


def test_an_empty_context_gets_the_not_found_status():
    empty = Pack((), 0, 8000, ())

    answer = answer_question("How does the Django ORM work?", empty, FakeGenerator())

    assert answer.status == "NOT_FOUND" and answer.citations == ()


def test_the_second_ask_comes_from_the_cache_and_sends_nothing():
    fake, cache = FakeGenerator(MODEL), AnswerCache.open(":memory:")
    first = answer_question("How?", PACK, fake, cache=cache)
    shown: list[str] = []

    second = answer_question("How?", PACK, fake, cache=cache, on_text=shown.append)

    assert len(fake.requests) == 1
    assert second.from_cache and second.paid_usd == 0.0
    assert (second.text, second.usage, second.cost_usd) == (first.text, first.usage, first.cost_usd)
    assert "".join(shown) == first.text


def test_another_question_model_or_context_is_asked_again():
    fake, cache = FakeGenerator(MODEL), AnswerCache.open(":memory:")
    answer_question("How?", PACK, fake, cache=cache)

    answer_question("Why?", PACK, fake, cache=cache)
    answer_question("How?", make_pack(("a.py", 1, 2)), fake, cache=cache)
    answer_question("How?", PACK, FakeGenerator("claude-sonnet-5-6"), cache=cache)
    answer_question("How?", PACK, fake, cache=cache, params=AnswerParams(effort="high"))

    assert len(fake.requests) == 4 and cache.count() == 5


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_an_answer_that_did_not_end_on_its_own_is_not_kept(stop):
    fake, cache = FakeGenerator(stop_reason=stop), AnswerCache.open(":memory:")

    answer = answer_question("How?", PACK, fake, cache=cache)
    answer_question("How?", PACK, fake, cache=cache)

    assert answer.stop_reason == stop and cache.count() == 0 and len(fake.requests) == 2


def test_the_text_is_streamed_without_the_status_line():
    shown: list[str] = []

    answer = answer_question("How?", PACK, FakeGenerator(), on_text=shown.append)

    assert "".join(shown) == answer.text and len(shown) > 3


def test_every_answer_is_logged_and_a_cached_one_costs_nothing(tmp_path):
    fake, cache = FakeGenerator(MODEL), AnswerCache.open(":memory:")
    log = ledger_of(tmp_path).log("use", event="answer")

    first = answer_question("How?", PACK, fake, cache=cache, log=log)
    answer_question("How?", PACK, fake, cache=cache, log=log)

    one, two = event_rows(settings_of(tmp_path))
    assert (one["from_cache"], two["from_cache"]) == (False, True)
    assert first.paid_usd > 0 and one["paid_usd"] == pytest.approx(first.paid_usd)
    assert two["paid_usd"] == 0 and one["citations"] == 1 and one["invalid_citations"] == 0
    assert log.ledger.paid_usd() == pytest.approx(first.paid_usd)


def guard_of(ledger: Ledger, limit: float) -> SpendGuard:
    return SpendGuard("use", ledger, daily_usd=limit, monthly_usd=limit)


def spent_before(ledger: Ledger, amount: float) -> None:
    ledger.log().append(LogRecord(MODEL, "v1", "ANSWERED", False, Usage(), 0.0, amount, 0, 0, 0.0))


@pytest.mark.parametrize("raised", [GenerationError("lost"), KeyboardInterrupt()])
def test_a_reply_that_breaks_off_after_text_is_logged_at_its_worst_case(tmp_path, raised):
    class Broken(FakeGenerator):
        def generate(self, request, on_text=None):
            on_text("STATUS: ANSWERED\nHalf of")
            raise raised

    log = ledger_of(tmp_path).log("use", event="answer")
    cache = AnswerCache.open(":memory:")

    with pytest.raises(type(raised)):
        answer_question("How?", PACK, Broken("claude-haiku-5-5"), cache=cache, log=log)

    (line,) = event_rows(settings_of(tmp_path))
    assert line["status"] == "ABORTED" and line["paid_usd"] > 0 and line["cost_usd"] is None
    assert cache.count() == 0


def test_a_call_that_fails_before_any_text_costs_nothing(tmp_path):
    class Refused(FakeGenerator):
        def generate(self, request, on_text=None):
            raise GenerationError("refused")

    log = ledger_of(tmp_path).log("use", event="answer")

    with pytest.raises(GenerationError):
        answer_question("How?", PACK, Refused("claude-haiku-5-5"), log=log)

    assert event_rows(settings_of(tmp_path)) == [] and log.ledger.paid_usd() == 0.0


def test_a_call_past_the_spend_limit_is_refused_before_anything_is_sent(tmp_path):
    fake, ledger = FakeGenerator(MODEL), ledger_of(tmp_path)
    spent_before(ledger, 1.9995)

    with pytest.raises(SpendLimitError, match="past the limit"):
        answer_question("How?", PACK, fake, log=ledger.log(), guard=guard_of(ledger, 2.0))

    assert fake.requests == [] and len(spend_rows(settings_of(tmp_path))) == 1


def test_a_call_within_the_limit_and_a_cached_one_past_it_both_go_through(tmp_path):
    fake, cache = FakeGenerator(MODEL), AnswerCache.open(":memory:")
    ledger = ledger_of(tmp_path)
    log, guard = ledger.log(), guard_of(ledger, 2.0)

    answer_question("How?", PACK, fake, cache=cache, log=log, guard=guard)
    spent_before(ledger, 5.0)
    again = answer_question("How?", PACK, fake, cache=cache, log=log, guard=guard)

    assert again.from_cache  # the answer is already there: no money, no limit to hit


# --- the status line ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "status", "text"),
    [
        ("STATUS: ANSWERED\nThe answer.", "ANSWERED", "The answer."),
        ("STATUS: NOT_FOUND\n\nNot there.\n", "NOT_FOUND", "Not there."),
        ("STATUS: SOMETHING\nx", "UNKNOWN", "x"),
        ("No status line.\nSecond.", "UNKNOWN", "No status line.\nSecond."),
        ("STATUS: ANSWERED", "ANSWERED", ""),
        ("", "UNKNOWN", ""),
    ],
)
def test_the_status_line_is_the_first_line_of_the_reply(reply, status, text):
    assert split_status(reply) == (status, text)


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 100])
def test_the_filter_passes_on_the_text_whatever_the_size_of_the_pieces(size):
    reply = "STATUS: ANSWERED\nLine one.\nLine two."
    out: list[str] = []
    filtered = StatusFilter(out.append)

    for start in range(0, len(reply), size):
        filtered.feed(reply[start : start + size])
    filtered.finish()

    assert "".join(out) == "Line one.\nLine two."


@pytest.mark.parametrize("reply", ["No status here.\nMore.", "Hi", "STATUSES differ.\nx"])
def test_a_reply_without_a_status_line_goes_through_whole(reply):
    out: list[str] = []
    filtered = StatusFilter(out.append)

    for character in reply:
        filtered.feed(character)
    filtered.finish()

    assert "".join(out) == reply


def test_an_answer_that_found_something_and_cites_nothing_is_flagged_but_not_a_refusal():
    bare = answer_question("How?", PACK, FakeGenerator(reply="STATUS: ANSWERED\nNo citation."))
    refusal = answer_question("How?", PACK, FakeGenerator(reply="STATUS: NOT_FOUND\nNot there."))
    plain = answer_question("How?", PACK, FakeGenerator())

    assert (bare.uncited, refusal.uncited, plain.uncited) == (True, False, False)


def test_a_citation_that_lost_its_l_counts_as_invalid():
    reply = "STATUS: ANSWERED\nIt is in `a.py` [fastapi/routing.py:100-120]."

    answer = answer_question("How?", PACK, FakeGenerator(reply=reply))

    (bad,) = answer.invalid_citations
    assert "without the L" in bad.reason and not answer.uncited


def test_a_cut_reply_is_kept_only_for_an_evaluation_and_stays_marked(tmp_path):
    class Cut(FakeGenerator):
        def generate(self, request, on_text=None):
            return replace(super().generate(request, on_text), stop_reason="max_tokens")

    cache = AnswerCache.open(":memory:")
    generator = Cut("claude-haiku-5-5")

    first = answer_question("q?", PACK, generator, cache=cache, keep_cut=True)
    again = answer_question("q?", PACK, generator, cache=cache, keep_cut=True)
    plain = answer_question("q?", PACK, generator, cache=cache)

    assert first.stop_reason == again.stop_reason == "max_tokens"
    assert again.from_cache and again.text == first.text and again.paid_usd == 0.0
    assert not plain.from_cache and len(generator.requests) == 2


def test_a_cache_that_cannot_be_written_does_not_lose_the_answer_or_its_cost(tmp_path):
    class Locked(AnswerCache):
        def put(self, *args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

    log = ledger_of(tmp_path).log()

    answer = answer_question(
        "How?",
        PACK,
        FakeGenerator("claude-haiku-5-5"),
        cache=Locked.open(":memory:"),
        log=log,
    )

    assert answer.text and log.ledger.paid_usd() > 0


def test_the_worst_case_prices_the_prompt_as_a_cache_write():
    request = GenerationRequest("s" * 3000, "c" * 3000, "q" * 3000, 100, "low")
    prompt = budget_tokens(request.system + request.context + request.question)

    worst = worst_case_usd("claude-haiku-5-5", request)

    assert worst == cost_usd(
        "claude-haiku-5-5", Usage(cache_write_tokens=prompt, output_tokens=100)
    )
    assert worst > cost_usd("claude-haiku-5-5", Usage(input_tokens=prompt, output_tokens=100))
