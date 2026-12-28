import pytest
from context_fixture import World, make_world

from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.context.pack import Piece, pack
from coderag.embed.tokens import budget_tokens
from coderag.eval.context_eval import (
    ContextOutcome,
    context_report,
    evaluate_context,
    measure_context,
    outcome_of,
    rank_in_results,
)
from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.index.store import Hit


def hit(path: str, start: int, end: int, name: str | None = "f") -> Hit:
    text = "\n".join(f"line {n}" for n in range(start, end + 1))
    return Hit(0.0, f"{path}:{start}", path, name, "function", start, end, False, text)


def question(*files: str, qid: str = "g01", kind=QuestionType.FLOW) -> GoldenQuestion:
    return GoldenQuestion(
        id=qid,
        question="Where does the thing happen, and how does it end?",
        type=kind,
        expected_files=files,
        expected_symbols=tuple(f"{f}::f" for f in files),
    )


def test_a_file_only_the_graph_brought_is_gained_and_noise_is_the_unexpected_added_blocks():
    results = [hit("a.py", 1, 3)]
    pieces = [
        Piece(results[0], "search result 1", 0),
        Piece(hit("b.py", 1, 3), "callee of a", 1),  # expected: gained
        Piece(hit("c.py", 1, 3), "caller of a", 2),  # not expected: noise
    ]
    result = pack(pieces, 10_000)

    outcome = outcome_of(question("a.py", "b.py", "d.py"), results, result, seeds=1)

    assert outcome.found == ("a.py", "b.py") and outcome.gained == ("b.py",)
    assert outcome.recall == pytest.approx(2 / 3) and outcome.hit
    assert (outcome.blocks, outcome.added_blocks) == (3, 2)
    noisy = next(p for p in result.parts if p.path == "c.py")
    assert outcome.noise_tokens == budget_tokens(noisy.render())


def test_a_context_without_an_expected_file_has_no_hit_and_recall_zero():
    results = [hit("a.py", 1, 3)]
    result = pack([Piece(results[0], "search result 1", 0)], 10_000)

    outcome = outcome_of(question("z.py"), results, result, seeds=1)

    assert (outcome.recall, outcome.hit, outcome.gained) == (0.0, False, ())


def outcome(qid: str, expected, files, seed_files, tokens=100, noise=0) -> ContextOutcome:
    return ContextOutcome(
        qid, "flow", "source", tuple(expected), tuple(files), tuple(seed_files),
        tokens, len(files), 0, noise, 0,
    )  # fmt: skip


def test_the_measures_are_the_means_over_the_questions():
    outcomes = [
        outcome("g01", ["a.py"], ["a.py"], ["a.py"], tokens=100),
        outcome("g02", ["a.py", "b.py"], ["a.py", "b.py"], ["a.py"], tokens=300, noise=60),
        outcome("g03", ["x.py", "y.py"], ["a.py"], ["a.py"], tokens=200),
    ]

    m = measure_context(outcomes)

    assert m.questions == 3 and m.hits == 2 and m.gained == 1
    assert m.recall == pytest.approx((1 + 1 + 0) / 3)
    assert (m.mean_tokens, m.max_tokens) == (200, 300)
    assert m.noise_share == pytest.approx(60 / 600)


def test_no_questions_measure_as_zeros():
    m = measure_context([])

    assert (m.questions, m.recall, m.hits, m.mean_tokens, m.noise_share) == (0, 0.0, 0, 0.0, 0.0)


def test_the_rank_of_an_expected_file_in_the_results_is_that_of_its_first_chunk():
    q = question("b.py", "q.py")
    results = {q.id: [hit("a.py", 1, 2), hit("b.py", 1, 2), hit("b.py", 5, 6)]}

    assert rank_in_results([q], results) == {q.id: {"b.py": 2}}


@pytest.fixture
def world(tmp_path) -> World:
    yield from make_world(tmp_path)


def golden(world: World) -> list[GoldenQuestion]:
    return [
        GoldenQuestion(
            id="g01",
            question="How does the items endpoint get its database session?",
            type=QuestionType.DEPENDENCIES,
            expected_files=("app/main.py", "app/deps.py"),
            expected_symbols=("app/main.py::read_items",),
        )
    ]


def test_evaluating_a_context_with_and_without_the_graph_on_a_small_repository(world):
    questions = golden(world)
    results = {"g01": [world.hit("read_items")]}

    without = evaluate_context(
        questions, results, world.graph, world.store, ContextParams(ExpandParams(1, 0), 5000)
    )
    with_graph = evaluate_context(
        questions, results, world.graph, world.store, ContextParams(ExpandParams(1, 3), 5000)
    )

    assert without[0].recall == 0.5 and without[0].gained == ()
    assert with_graph[0].recall == 1.0 and with_graph[0].gained == ("app/deps.py",)
    assert with_graph[0].tokens <= 5000


def test_the_report_has_its_sections_and_says_whether_the_target_is_met(world):
    questions = golden(world)
    results = {"g01": [world.hit("read_items")]}
    chosen = ContextParams(ExpandParams(1, 3), 5000)

    report = context_report(questions, results, world.graph, world.store, chosen)

    for heading in (
        "## Summary",
        "### By question type",
        "### By half of the golden set",
        "## Which relations the graph is asked for",
        "## Questions where the graph brought expected files (1)",
        "## Questions where the graph lost expected files (0)",
        "## Expected files still missing from the context (0 questions)",
    ):
        assert heading in report
    assert "met" in report and "not met" not in report
    assert report == context_report(questions, results, world.graph, world.store, chosen)
