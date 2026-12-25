from coderag.eval.golden import GoldenQuestion, LineRange, QuestionType
from coderag.eval.retrieval import evaluate, judge
from coderag.index.store import Hit


def hit(path: str, name: str | None, start: int = 1, end: int = 5, score: float = 0.5) -> Hit:
    return Hit(score, f"{path}-{name}", path, name, "function", start, end, False, "text")


def question(**changes) -> GoldenQuestion:
    values = {
        "id": "q1",
        "question": "Where is the function that lists the items?",
        "type": QuestionType.DEFINITION,
        "expected_files": ("app/main.py",),
        "expected_symbols": ("app/main.py::read_items",),
    }
    return GoldenQuestion(**{**values, **changes})


def test_judge_ranks_the_first_chunk_of_an_expected_file():
    result = judge(question(), [hit("x.py", "a"), hit("y.py", "b"), hit("app/main.py", "c")])

    assert (result.file_rank, result.files_found, result.found) == (3, 1, True)


def test_judge_reports_a_question_without_the_expected_file_as_not_found():
    result = judge(question(), [hit("x.py", "a")])

    assert (result.file_rank, result.files_found, result.found) == (None, 0, False)
    assert result.place_rank is None


def test_judge_counts_each_expected_file_once():
    wanted = question(
        type=QuestionType.MULTI_FILE,
        expected_files=("a.py", "b.py"),
        expected_symbols=("a.py::f",),
    )

    result = judge(wanted, [hit("a.py", "f"), hit("a.py", "g"), hit("c.py", "h")])

    assert (result.file_rank, result.files_found) == (1, 1)


def test_judge_ranks_each_expected_file_apart():
    wanted = question(
        type=QuestionType.MULTI_FILE,
        expected_files=("a.py", "b.py", "c.py"),
        expected_symbols=("a.py::f",),
    )

    result = judge(wanted, [hit("b.py", "x"), hit("a.py", "f"), hit("b.py", "y"), hit("a.py", "g")])

    assert result.file_ranks == (2, 1, None)  # in the order of expected_files


def test_the_place_is_found_by_line_overlap_when_the_question_has_lines():
    wanted = question(expected_lines=(LineRange(file="app/main.py", start=10, end=20),))

    result = judge(
        wanted,
        [hit("app/main.py", "read_items", 1, 9), hit("app/main.py", "other", 20, 30)],
    )

    assert (result.file_rank, result.place_rank) == (1, 2)


def test_the_place_is_found_by_symbol_when_the_question_has_no_lines():
    result = judge(question(), [hit("app/main.py", "other"), hit("app/main.py", "read_items")])

    assert result.place_rank == 2


def test_a_module_chunk_is_never_an_expected_symbol():
    assert judge(question(), [hit("app/main.py", None)]).place_rank is None


def test_evaluate_asks_every_question_and_reports_progress():
    asked = []
    questions = [question(), question(id="q2", question="Which helper shouts a text out loud?")]

    def search(text: str):
        asked.append(text)
        return [hit("x.py", "a"), hit("app/main.py", "read_items")]

    seen = []
    results = evaluate(questions, search, on_question=lambda n, total: seen.append((n, total)))

    assert asked == [q.question for q in questions]
    assert [r.question.id for r in results] == ["q1", "q2"]
    assert [r.file_rank for r in results] == [2, 2]
    assert seen == [(1, 2), (2, 2)]


def test_evaluate_keeps_no_more_than_the_depth_of_hits():
    many = [hit(f"f{n}.py", "a") for n in range(25)]

    (result,) = evaluate([question()], lambda text: many)

    assert len(result.hits) == 10
