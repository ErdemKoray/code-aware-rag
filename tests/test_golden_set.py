"""The committed golden set (eval/golden.jsonl): its shape, and its answers in the clone."""

from collections import Counter
from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.eval.golden import GoldenQuestion, QuestionType, load_golden, verify_question
from coderag.scan import scan

GOLDEN = Path(__file__).resolve().parents[1] / "eval" / "golden.jsonl"


@pytest.fixture(scope="module")
def questions() -> list[GoldenQuestion]:
    return load_golden(GOLDEN)


def test_the_set_has_fifteen_questions_with_ids_g01_to_g15(questions):
    assert [q.id for q in questions] == [f"g{n:02d}" for n in range(1, 16)]


def test_every_type_has_at_least_two_questions(questions):
    counts = Counter(q.type for q in questions)

    assert set(counts) == set(QuestionType)
    assert min(counts.values()) >= 2


def test_the_answers_come_from_the_source_and_from_the_tests(questions):
    only_source = [q for q in questions if all(f.startswith("fastapi/") for f in q.expected_files)]
    only_tests = [q for q in questions if all(f.startswith("tests/") for f in q.expected_files)]

    # More than half of the questions are answered by fastapi/ alone.
    assert len(only_source) > len(questions) / 2
    assert len(only_tests) >= 4


def test_every_expected_file_is_in_an_indexed_directory(questions):
    for question in questions:
        for file in question.expected_files:
            assert file.startswith(("fastapi/", "tests/")), f"{question.id}: {file}"


def test_questions_are_not_repeated(questions):
    texts = [q.question.lower() for q in questions]

    assert len(set(texts)) == len(texts)


def test_every_expected_file_symbol_and_line_range_exists_in_the_clone(questions):
    settings = Settings()
    root = settings.fastapi_repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    indexed = frozenset(f.path for f in scan(root, settings.max_file_size_bytes).included)

    problems = [p for question in questions for p in verify_question(question, root, indexed)]

    assert problems == []
