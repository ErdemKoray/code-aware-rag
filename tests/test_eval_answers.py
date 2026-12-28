import json
from dataclasses import replace

import pytest
from generate_helpers import make_pack

from coderag.eval.answer_notes import AnswerNote, KeyPoint
from coderag.eval.answers import (
    AnswerSection,
    JudgeSpec,
    Tools,
    cause_of,
    evaluate_answers,
    named_identifiers,
    section_from_data,
    section_to_data,
)
from coderag.eval.golden import GoldenQuestion, LineRange, QuestionType
from coderag.generate.answer import AnswerParams, SpendLimitError
from coderag.generate.cache import AnswerCache
from coderag.generate.fake import FakeGenerator
from coderag.generate.log import AnswerLog
from coderag.generate.spend import SpendGuard

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"
SCORES = {
    "correctness": {"reason": "Right.", "score": 5},
    "groundedness": {"reason": "In context.", "score": 4},
    "citations": {"reason": "Fine.", "score": 3},
}
PACK = make_pack(("fastapi/routing.py", 100, 150), ("tests/test_x.py", 5, 9))


def point(text: str, term: str) -> KeyPoint:
    return KeyPoint(
        point=text, terms=(term,), file="fastapi/routing.py", start=1, end=2, quote="x" * 8
    )


NOTE = AnswerNote(id="g01", points=(point("It is in routing", "routing.py"), point("Two", "zebra")))


def question(**changes) -> GoldenQuestion:
    values = {
        "id": "g01",
        "question": "Where does the router handle a request?",
        "type": QuestionType.FLOW,
        "expected_files": ("fastapi/routing.py",),
        "expected_symbols": ("fastapi/routing.py::f",),
        "expected_lines": (LineRange(file="fastapi/routing.py", start=140, end=160),),
    }
    return GoldenQuestion(**{**values, **changes})


def tools(tmp_path, limit=None) -> Tools:
    answer_log = AnswerLog(tmp_path / "answers.jsonl", "eval")
    judge_log = AnswerLog(tmp_path / "judge.jsonl", "eval")
    guard = None
    if limit is not None:
        guard = SpendGuard("eval", [answer_log, judge_log], daily_usd=limit, monthly_usd=limit)
    return Tools(
        answer_cache=AnswerCache.open(tmp_path / "answers.sqlite"),
        answer_log=answer_log,
        judge_cache=AnswerCache.open(tmp_path / "judge.sqlite"),
        judge_log=judge_log,
        guard=guard,
    )


def judge(model=HAIKU, reply=None, repeats=1) -> JudgeSpec:
    text = json.dumps(SCORES) if reply is None else reply
    return JudgeSpec(FakeGenerator(model, reply=text), repeats)


def run(questions, tools_, judges, pack=PACK, model=HAIKU):
    return evaluate_answers(
        questions,
        {"g01": NOTE},
        lambda _text: pack,
        FakeGenerator(model),
        AnswerParams(),
        judges,
        tools_,
    )


def test_an_answer_is_recorded_with_its_signals_and_its_scores(tmp_path):
    (record,) = run([question()], tools(tmp_path), [judge()])

    assert (record.id, record.type, record.source) == ("g01", "flow", "source")
    assert record.status == "ANSWERED" and record.model == HAIKU
    assert record.expected_files_in_context == (True,) and record.place_in_context
    assert record.points_mentioned == (True, False) and record.coverage == 0.5
    assert record.points_in_context == (False, False) and record.context_points == 0.0
    assert len(record.citations) == 1 and record.invalid_citations == 0 and not record.uncited
    assert record.score("correctness") == 5 and record.score("citations") == 3
    assert record.judged().reasons["groundedness"] == "In context."
    assert record.context_tokens > 0 and record.input_tokens > 0 and record.paid_usd > 0


def test_the_place_is_in_the_context_by_line_overlap_or_by_symbol(tmp_path):
    elsewhere = question(expected_lines=(LineRange(file="fastapi/routing.py", start=200, end=210),))
    by_symbol = question(expected_lines=(), expected_symbols=("fastapi/routing.py::f",))
    other_symbol = question(expected_lines=(), expected_symbols=("fastapi/routing.py::g",))

    records = run([elsewhere, by_symbol, other_symbol], tools(tmp_path), [judge()])

    assert [r.place_in_context for r in records] == [False, True, False]
    assert [r.expected_files_in_context for r in records] == [(True,)] * 3  # the file is in


def test_an_expected_file_that_is_not_in_the_context_is_found_out(tmp_path):
    missing = question(expected_files=("fastapi/routing.py", "fastapi/utils.py"))

    (record,) = run([missing], tools(tmp_path), [judge()])

    assert record.expected_files_in_context == (True, False) and record.context_recall == 0.5


def test_no_context_is_a_record_without_a_model_call(tmp_path):
    generator, spec = FakeGenerator(HAIKU), judge()
    records = evaluate_answers(
        [question()],
        {"g01": NOTE},
        lambda _t: None,
        generator,
        AnswerParams(),
        [spec],
        tools(tmp_path),
    )

    (record,) = records
    assert record.status == "NO_CONTEXT" and record.judgements == ()
    assert record.points_mentioned == (False, False) and not record.place_in_context
    assert generator.requests == [] and spec.generator.requests == []


def test_the_first_judge_scores_every_repeat_and_the_others_once(tmp_path):
    first, second = judge(HAIKU, repeats=2), judge(SONNET, repeats=3)

    (record,) = run([question()], tools(tmp_path), [first, second])

    assert [(j.judge, j.repeat) for j in record.judgements] == [(HAIKU, 1), (HAIKU, 2), (SONNET, 1)]
    assert record.score("correctness", SONNET) == 5 and record.judged(SONNET, 2) is None
    assert len(first.generator.requests) == 2 and len(second.generator.requests) == 1


def test_the_mean_score_is_over_the_repeats_of_the_first_judge(tmp_path):
    (record,) = run([question()], tools(tmp_path), [judge(HAIKU, repeats=2), judge(SONNET)])
    first, second, other = record.judgements
    changed = replace(second, scores={**second.scores, "correctness": 2})
    unreadable = replace(second, scores=None)

    assert replace(record, judgements=(first, changed, other)).mean_score("correctness") == 3.5
    assert replace(record, judgements=(first, unreadable, other)).mean_score("correctness") == 5
    assert replace(record, judgements=(unreadable,)).mean_score("correctness") is None
    assert replace(record, judgements=()).mean_score("correctness") is None


def test_a_second_run_is_free_and_sends_nothing(tmp_path):
    shared = tools(tmp_path)
    run([question()], shared, [judge()])

    spec = judge()
    (again,) = run([question()], shared, [spec])

    assert again.from_cache and again.paid_usd == 0 and spec.generator.requests == []
    assert again.judgements[0].from_cache and again.judgements[0].paid_usd == 0


def test_an_unreadable_judge_reply_is_asked_for_again_once_and_not_kept(tmp_path):
    spec = judge(reply="I cannot say.")

    (record,) = run([question()], tools(tmp_path), [spec])

    assert len(spec.generator.requests) == 2
    assert record.judged() is None and record.score("correctness") is None
    assert record.judgements[0].scores is None and record.judgements[0].paid_usd > 0
    assert record.cause == "ok"  # nothing known, so nothing blamed


def test_the_spend_limit_counts_the_answers_and_the_judging_together(tmp_path):
    with pytest.raises(SpendLimitError):
        run([question()], tools(tmp_path, limit=0.0000001), [judge()])


def test_progress_is_reported_per_question(tmp_path):
    seen = []

    evaluate_answers(
        [question(), question(id="g02", question="Where is the other request handled?")],
        {"g01": NOTE, "g02": replace(NOTE, id="g02")},
        lambda _t: PACK,
        FakeGenerator(HAIKU),
        AnswerParams(),
        [judge()],
        tools(tmp_path),
        on_question=lambda n, total: seen.append((n, total)),
    )

    assert seen == [(1, 2), (2, 2)]


@pytest.mark.parametrize(
    ("correctness", "place", "recall", "cause"),
    [
        (5, False, 0.0, "ok"),  # right
        (4, False, 0.0, "ok"),
        (3, False, 0.0, "search"),  # wrong and the code was not there
        (2, False, 0.5, "search"),
        (2, True, 0.0, "generation"),  # the place was there
        (1, False, 1.0, "generation"),  # the files were there, the exact place not
    ],
)
def test_the_cause_of_a_wrong_answer(tmp_path, correctness, place, recall, cause):
    scores = {**SCORES, "correctness": {"reason": "x", "score": correctness}}
    (record,) = run([question()], tools(tmp_path), [judge(reply=json.dumps(scores))])
    files = (True,) * round(recall * 2) + (False,) * (2 - round(recall * 2))
    # a record from before the key points' places were measured: the older rule
    record = replace(
        record, place_in_context=place, expected_files_in_context=files, points_in_context=()
    )

    assert cause_of(record) == cause and record.cause == cause


def test_a_run_survives_the_round_trip_through_json(tmp_path):
    records = run([question()], tools(tmp_path), [judge(HAIKU, repeats=2), judge(SONNET)])
    section = AnswerSection(
        model=HAIKU,
        judges=(HAIKU, SONNET),
        repeats=2,
        settings={"effort": "low", "max_tokens": 1000},
        records=tuple(records),
    )

    again = section_from_data(json.loads(json.dumps(section_to_data(section))))

    assert again == section
    assert again.paid_usd == section.paid_for_answers_usd + section.paid_for_judging_usd > 0


def test_identifiers_are_the_distinct_names_in_backticks_that_are_not_plain_words():
    answer = (
        "`snake_case` and `CamelCase` and `a.b()` and `None`, `str`, `x`, `snake_case`, `a/b.py`"
    )

    assert named_identifiers(answer) == ("snake_case", "CamelCase", "a.b")


def test_a_name_the_context_does_not_have_lowers_the_identifier_share(tmp_path):
    reply = "STATUS: ANSWERED\nUses `line` and `made_up_name` [fastapi/routing.py:L100-110]."
    generator = FakeGenerator(HAIKU, reply=reply)

    (record,) = evaluate_answers(
        [question()],
        {"g01": NOTE},
        lambda _t: PACK,
        generator,
        AnswerParams(),
        [judge()],
        tools(tmp_path),
    )

    assert record.identifiers == 1  # `line` is a plain word, only the made up name counts
    assert (record.identifiers_in_context, record.identifier_share) == (0, 0.0)


def test_a_dotted_name_is_in_the_context_when_each_part_is(tmp_path):
    reply = "STATUS: ANSWERED\nSee `Router.line` [fastapi/routing.py:L100-110]."
    generator = FakeGenerator(HAIKU, reply=reply)
    pack = make_pack(("fastapi/routing.py", 100, 150))

    (record,) = evaluate_answers(
        [question()],
        {"g01": NOTE},
        lambda _t: pack,
        generator,
        AnswerParams(),
        [judge()],
        tools(tmp_path),
    )

    assert record.identifiers == 1 and record.identifiers_in_context == 0  # "Router" is not there
    assert record.identifier_share == 0.0


def test_a_key_point_is_in_the_context_when_half_of_its_lines_are(tmp_path):
    def located(start: int, end: int, file: str = "fastapi/routing.py") -> KeyPoint:
        return KeyPoint(point="p", terms=("x",), file=file, start=start, end=end, quote="x" * 8)

    points = (
        located(100, 110),  # all of it in the block 100-150
        located(140, 159),  # 11 of 20 lines
        located(145, 164),  # 6 of 20 lines
        located(100, 110, "fastapi/utils.py"),  # another file
    )
    note = AnswerNote(id="g01", points=points)

    (record,) = evaluate_answers(
        [question()], {"g01": note}, lambda _t: PACK, FakeGenerator(HAIKU), AnswerParams(),
        [judge()], tools(tmp_path),
    )  # fmt: skip

    assert record.points_in_context == (True, True, False, False)
    assert record.context_points == 0.5


@pytest.mark.parametrize(
    ("found", "correctness", "cause"),
    [
        ((True, True, False), 2, "generation"),  # most of the code was there
        ((True, False, False), 2, "search"),  # most of it was not
        ((True, False), 3, "generation"),  # half is enough
        ((False, False), 5, "ok"),  # right is right
    ],
)
def test_the_cause_follows_the_share_of_key_points_whose_code_was_in_the_context(
    tmp_path, found, correctness, cause
):
    scores = {**SCORES, "correctness": {"reason": "x", "score": correctness}}
    (record,) = run([question()], tools(tmp_path), [judge(reply=json.dumps(scores))])

    assert replace(record, points_in_context=found).cause == cause
