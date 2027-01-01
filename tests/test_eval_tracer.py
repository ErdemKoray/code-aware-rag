"""The measurement of the tracer (sprint 31): its records and its comparisons."""

from dataclasses import replace

from coderag.context.chain import Layer as ChainLayer
from coderag.context.pack import Part
from coderag.eval.cross_stack import REPOS, CrossQuestion, Flow, Layer, Place
from coderag.eval.cross_stack_report import load_contexts
from coderag.eval.cross_stack_run import look
from coderag.eval.tracer_report import Row, Side, caveats, cited, kind_of, repeated
from coderag.eval.tracer_run import (
    BEFORE,
    LINKS,
    RUNS,
    changed,
    chosen,
    judge_context,
    load_subset,
    main,
)
from coderag.tracer.chain import Missing, Seen, TraceLink
from coderag.tracer.edges import Certainty
from coderag.tracer.loop import Ending, Status, Trace
from coderag.tracer.render import plain, written


def test_the_masker_alone_changed_two_contexts() -> None:
    for links in LINKS:
        after = load_contexts(RUNS / f"contexts-{links}.json")
        assert changed(load_contexts(BEFORE[links]), after) == ["t02", "t08"]


def test_recorded_contexts_are_not_written_again(capsys) -> None:
    assert main(["contexts"]) == 1
    assert "not written again" in capsys.readouterr().err


QUESTION = CrossQuestion(
    id="x1",
    repo="tempo",
    flow=Flow.LOGIN,
    entry="",
    question="How?",
    required=(
        Place(Layer.UI, "app/[id]/page.tsx", "Page", 10, 20, ""),
        Place(Layer.DATA, "db.sql", "t", 1, 5, ""),
    ),
    helpful=(Place(Layer.API, "help.py", "h", 1, 5, ""),),
)


def test_citations_are_found_also_in_paths_with_brackets() -> None:
    blocks = [("app/[id]/page.tsx", 1, 40), ("db.sql", 1, 9), ("page.tsx", 1, 9)]
    text = (
        "It is here [app/[id]/page.tsx:L10-12, L15] and [db.sql:L3]. Not [db.sql:L8-30], nor "
        "[other.sql:L1], and again [db.sql:L3]."
    )

    assert cited(text, blocks) == [
        ("app/[id]/page.tsx", 10, 12),
        ("app/[id]/page.tsx", 15, 15),
        ("db.sql", 3, 3),
    ]


def test_links_are_sorted_by_what_the_labels_say_of_their_file() -> None:
    assert [kind_of(QUESTION, path) for path in ("db.sql", "help.py", "x.py")] == [
        "required",
        "helpful",
        "outside",
    ]
    assert repeated([("a", 1, 5), ("a", 5, 9), ("b", 1, 5), ("a", 10, 11)]) == 1


def test_the_report_says_what_the_means_hide() -> None:
    def side(score: float, files: list[str], cut: bool = False) -> Side:
        links = tuple((path, 1, 30) for path in files)
        places = look(QUESTION.required, links)
        return Side(
            "complete", places, places, links, 9, 9, 1, 0.1, 1.0, {"correctness": score}, cut
        )

    both = ["app/[id]/page.tsx", "db.sql"]
    other = replace(QUESTION, id="x2")
    text = caveats(
        [
            Row(QUESTION, side(1.0, both, cut=True), side(5.0, both)),
            Row(other, side(4.0, both), side(3.0, ["db.sql"])),
        ]
    )

    assert "1 of 2 (x1)" in text and "correctness is 4.00 and that of the tracer 3.00" in text
    assert "in no link:** 1 of 2 (x2)" in text


def test_the_subset_is_the_committed_one() -> None:
    subset = load_subset()

    assert subset.tuning == ("t01", "t02") and len(subset.questions) == 12
    assert {question.repo for question in chosen(subset.questions)} == set(REPOS)


def test_the_judge_is_told_nothing_about_where_an_answer_comes_from() -> None:
    """The context has no reasons, and the answer no word about how it was made."""
    parts = [Part("b.py", 1, 2, "x\ny", ("f",), ("search result 1",), 0, ())]
    seen = Seen(parts)
    seen.add("a.py", 7, ["z"])
    context = judge_context(seen.parts())
    assert (
        context.startswith("### a.py:L7-7\n") and "search" not in context and "f |" not in context
    )

    link = TraceLink(
        1, ChainLayer.DATA, "a.py", 7, 7, "It is kept.", None, "said", Certainty.READ, "calls: x"
    )
    second = replace(link, id=2, previous=1)
    gap = Missing(ChainLayer.SERVICE, "the job", ("search 'job'",))
    made = Trace(
        "How?", "m", Status.PARTIAL, Ending.COST, (link, second), (gap,), "So.", 3,
        ("search 'job'",), (), 0.1, 0.1, 9.0,
    )  # fmt: skip
    text = plain(made)
    assert text == (
        "So.\n\n1. **data**: It is kept. [a.py:L7-7]\n2. **data**: It is kept. [a.py:L7-7]\n\n"
        "Not found:\n- service: the job"
    )
    for word in ("search", "read", "certain", "calls", "limit", "step", "refused", "tool"):
        assert word not in text.lower()
    assert "looked for with" in written(made) and "the cost limit was reached" in written(made)
