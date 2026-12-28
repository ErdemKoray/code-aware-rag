import json

import pytest
from ledger_helpers import event_rows, ledger_of, settings_of

from coderag.eval.judge import (
    CRITERIA,
    JUDGE_VERSION,
    JudgeItem,
    JudgeParseError,
    build_request,
    cache_key,
    judge_answer,
    parse_judgement,
)
from coderag.generate.answer import SpendLimitError
from coderag.generate.cache import AnswerCache
from coderag.generate.fake import FakeGenerator
from coderag.generate.spend import SpendGuard

GOOD = {
    "correctness": {"reason": "All points.", "score": 5},
    "groundedness": {"reason": "In the context.", "score": 4},
    "citations": {"reason": "Mostly.", "score": 3},
}
ITEM = JudgeItem(
    question="Where is X?",
    points=("X is in a.py", "X has two fields"),
    context="### a.py:L1-3\n  1| x = 1",
    status="ANSWERED",
    answer="X is in `a.py` [a.py:L1-3].",
)


def reply(data=GOOD) -> str:
    return json.dumps(data)


def test_the_request_has_the_rubric_the_context_and_the_item():
    request = build_request(ITEM)

    assert "correctness" in request.system and "groundedness" in request.system
    assert request.context == ITEM.context
    assert "QUESTION: Where is X?" in request.question
    assert "1. X is in a.py\n2. X has two fields" in request.question
    assert "STATUS: ANSWERED" in request.question and "X is in `a.py`" in request.question
    assert "INVALID" not in request.question  # the citation checker's verdict is not shown


def test_a_reply_is_read_into_three_scores_with_reasons():
    scores = parse_judgement("Here it is:\n" + reply())

    assert {name: score.score for name, score in scores.items()} == {
        "correctness": 5,
        "groundedness": 4,
        "citations": 3,
    }
    assert scores["correctness"].reason == "All points."


@pytest.mark.parametrize(
    "text",
    [
        "no json here",
        "{broken",
        reply({"correctness": GOOD["correctness"]}),
        reply({**GOOD, "citations": {"reason": "x", "score": 6}}),
        reply({**GOOD, "citations": {"reason": "x", "score": 3.5}}),
        reply({**GOOD, "citations": {"reason": "x", "score": "3"}}),
        reply({**GOOD, "citations": {"reason": "x"}}),
        "[1, 2]",
    ],
)
def test_a_reply_that_is_not_the_rubrics_json_is_refused(text):
    with pytest.raises(JudgeParseError):
        parse_judgement(text)


def test_a_judgement_is_cached_logged_and_free_the_second_time(tmp_path):
    generator = FakeGenerator(model="claude-haiku-5-5", reply=reply())
    cache = AnswerCache.open(tmp_path / "judge.sqlite")
    log = ledger_of(tmp_path).log("eval", event="judge")

    first = judge_answer(ITEM, generator, cache=cache, log=log)
    again = judge_answer(ITEM, generator, cache=cache, log=log)

    assert first.ok and first.scores["correctness"].score == 5 and not first.from_cache
    assert again.from_cache and again.paid_usd == 0 and again.scores == first.scores
    assert len(generator.requests) == 1  # the second one sent nothing
    (event,) = event_rows(settings_of(tmp_path))
    assert event["prompt_version"] == JUDGE_VERSION
    assert first.paid_usd > 0 and log.ledger.paid_usd("eval") == pytest.approx(first.paid_usd)


def test_a_repeat_is_a_new_scoring_of_the_same_answer(tmp_path):
    generator = FakeGenerator(model="claude-haiku-5-5", reply=reply())
    cache = AnswerCache.open(tmp_path / "judge.sqlite")

    judge_answer(ITEM, generator, cache=cache, repeat=1)
    second = judge_answer(ITEM, generator, cache=cache, repeat=2)

    assert not second.from_cache and len(generator.requests) == 2
    assert cache_key("m", ITEM, 1) != cache_key("m", ITEM, 2)


def test_the_key_follows_the_model_the_answer_and_the_context():
    base = cache_key("m", ITEM, 1)
    other = JudgeItem(ITEM.question, ITEM.points, ITEM.context, ITEM.status, "another answer")
    changed_context = JudgeItem(ITEM.question, ITEM.points, "x", ITEM.status, ITEM.answer)

    assert len({base, cache_key("n", ITEM, 1), cache_key("m", other, 1)}) == 3
    assert cache_key("m", changed_context, 1) != base


def test_an_unreadable_reply_is_reported_and_not_cached(tmp_path):
    generator = FakeGenerator(model="claude-haiku-5-5", reply="I think it is fine.")
    cache = AnswerCache.open(tmp_path / "judge.sqlite")
    log = ledger_of(tmp_path).log("eval", event="judge")

    result = judge_answer(ITEM, generator, cache=cache, log=log)

    assert not result.ok and result.reply == "I think it is fine."
    assert cache.count() == 0 and event_rows(settings_of(tmp_path))[0]["status"] == "UNREADABLE"
    assert result.paid_usd > 0  # the call was paid for


def test_a_reply_cut_off_at_the_limit_is_not_a_judgement(tmp_path):
    generator = FakeGenerator(model="claude-haiku-5-5", reply=reply(), stop_reason="max_tokens")
    cache = AnswerCache.open(tmp_path / "judge.sqlite")

    result = judge_answer(ITEM, generator, cache=cache)

    assert not result.ok and cache.count() == 0


def test_the_spend_limit_stops_a_judgement_before_it_is_sent(tmp_path):
    generator = FakeGenerator(model="claude-haiku-5-5", reply=reply())
    guard = SpendGuard("eval", ledger_of(tmp_path), daily_usd=0.000001, monthly_usd=1.0)

    with pytest.raises(SpendLimitError, match="EVAL_DAILY_LIMIT_USD"):
        judge_answer(ITEM, generator, guard=guard)

    assert generator.requests == []


def test_quotes_left_unescaped_in_a_reason_do_not_lose_the_scores():
    reply = (
        '{"correctness": {"reason": "Shows ["foo","bar"] as asked.", "score": 4}, '
        '"groundedness": {"reason": "All shown.", "score": 5}, '
        '"citations": {"reason": "The "read" lines.", "score": 3}}'
    )

    scores = parse_judgement(reply)

    assert [scores[name].score for name in CRITERIA] == [4, 5, 3]
    assert scores["correctness"].reason == 'Shows ["foo","bar"] as asked.'


@pytest.mark.parametrize("score", ["9", "4.5"])
def test_the_lenient_reading_still_refuses_a_wrong_score(score):
    reply = (
        '{"correctness": {"reason": "A "quote".", "score": ' + score + "}, "
        '"groundedness": {"reason": "x", "score": 5}, "citations": {"reason": "y", "score": 3}}'
    )

    with pytest.raises(JudgeParseError):
        parse_judgement(reply)
