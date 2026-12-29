"""The check of answers with documentation in the context (S23): the rule of eval/README.md, the
spending ceiling and the report."""

from test_eval_answers import HAIKU, PACK, judge, tools

from coderag.config import Settings
from coderag.eval.answer_notes import AnswerNote, KeyPoint
from coderag.eval.answers import evaluate_answers
from coderag.eval.docs_answers import (
    Asked,
    DocType,
    asked,
    decide,
    limits,
    render,
    scores_of,
)
from coderag.eval.docs_golden import DocQuestion, ExpectedSection
from coderag.generate.answer import AnswerParams
from coderag.generate.fake import FakeGenerator
from coderag.generate.spend import Spent


def scores(**changes):
    """Every set as it must be for the rule to hold, with the given sets replaced."""
    made = {
        "golden": {f"g{i}": (4.0, 4.0) for i in range(10)},
        "click": {f"c{i}": (4.0, 4.0) for i in range(10)},
        "heldout": {f"h{i}": (4.0, 4.0) for i in range(10)},
        "docs": {f"d{i}": (2.0, 4.0) for i in range(4)},
    }
    return {**made, **changes}


def failed(checks) -> list[str]:
    return [check.name for check in checks if not check.passed]


def test_the_rule_holds_when_code_answers_stay_and_documentation_answers_gain():
    assert failed(decide(scores())) == []


def test_each_code_set_has_its_own_limit_for_the_mean():
    down_one = {f"q{i}": (4.0, 3.0 if i == 0 else 4.0) for i in range(10)}  # mean -0.10
    down_two = {f"q{i}": (4.0, 3.0 if i < 2 else 4.0) for i in range(10)}  # mean -0.20
    down_three = {f"q{i}": (4.0, 3.0 if i < 3 else 4.0) for i in range(10)}

    assert failed(decide(scores(golden=down_one, click=down_two, heldout=down_one))) == []
    assert failed(decide(scores(golden=down_two))) == ["FastAPI golden: mean difference"]
    assert failed(decide(scores(heldout=down_two))) == ["held-out: mean difference"]
    assert failed(decide(scores(click=down_three))) == ["click: mean difference"]


def test_at_most_three_code_questions_may_drop_by_two_points_or_more():
    def with_drops(prefix: str, count: int, size: float = 2.0):
        found = {f"{prefix}{i}": (3.0, 5.0) for i in range(10)}
        found.update({f"{prefix}{i}": (5.0, 5.0 - size) for i in range(count)})
        return found

    name = "code questions: at most 3 drop by 2 points or more"
    three = scores(golden=with_drops("g", 2), click=with_drops("c", 1))
    four = scores(golden=with_drops("g", 2), heldout=with_drops("h", 2))
    smaller = scores(golden=with_drops("g", 4, size=1.5))

    assert failed(decide(three)) == []
    assert failed(decide(four)) == [name]
    assert decide(four)[-1].detail.startswith("4: g0 (-2.0)")
    assert failed(decide(smaller)) == []


def test_the_documentation_questions_must_gain_half_a_point():
    half = {f"d{i}": (3.0, 3.5) for i in range(4)}
    less = {**half, "d0": (3.0, 3.0)}

    assert failed(decide(scores(docs=half))) == []
    assert failed(decide(scores(docs=less))) == ["documentation: mean difference"]


def test_more_than_two_unjudged_questions_in_a_set_fail_the_rule():
    two = {**{f"q{i}": (4.0, 4.0) for i in range(8)}, "a": (None, 4.0), "b": (4.0, None)}
    three = {**two, "c": (None, None)}

    assert failed(decide(scores(golden=two))) == []
    assert failed(decide(scores(golden=three))) == ["FastAPI golden: questions judged"]


def test_a_run_may_spend_no_more_than_its_ceiling_nor_pass_the_usual_limits():
    settings = Settings(eval_daily_limit_usd=1.0, eval_monthly_limit_usd=5.0)

    assert limits(Spent(0.0, 0.25), settings, 0.5) == (0.5, 0.75)
    assert limits(Spent(0.75, 4.75), settings, 0.5) == (1.0, 5.0)


def test_a_documentation_question_is_answered_like_any_other(tmp_path):
    question = DocQuestion(
        id="d01",
        repo="fastapi",
        type="install",
        question="How do I install it without the cloud tool?",
        expected=(ExpectedSection("docs/en/docs/index.md", "Install"),),
    )
    note = AnswerNote(
        id="d01",
        points=(
            KeyPoint(point="p", terms=("t",), file="README.md", start=1, end=1, quote="x" * 8),
        ),
    )
    records = evaluate_answers(
        [asked(question)],
        {"d01": note},
        lambda _: PACK,
        FakeGenerator(HAIKU),
        AnswerParams(),
        [judge(repeats=2)],
        tools(tmp_path),
    )

    assert asked(question) == Asked(
        "d01", question.question, DocType.INSTALL, ("docs/en/docs/index.md",)
    )
    assert records[0].type == "install"
    assert records[0].mean_score("correctness") == 5
    by_set = {name: {"off": records, "extra": records} for name in ("golden", "click")}
    by_set |= {name: {"off": records, "extra": records} for name in ("heldout", "docs")}
    assert scores_of(by_set)["docs"] == {"d01": (5.0, 5.0)}
    report = render(by_set, HAIKU, 0.0)
    assert "does not hold" in report  # the documentation questions gained nothing
    assert "## Limitations" in report
