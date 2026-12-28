"""The held-out set (S19): well formed, true to the clone, and apart from the golden set."""

from collections import Counter
from itertools import combinations, product
from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.eval.answer_notes import load_notes, verify_note
from coderag.eval.golden import GoldenQuestion, QuestionType, load_golden, verify_question
from coderag.scan import scan

EVAL = Path(__file__).resolve().parents[1] / "eval"


@pytest.fixture(scope="module")
def heldout() -> list[GoldenQuestion]:
    return load_golden(EVAL / "heldout.jsonl")


def share(first: GoldenQuestion, second: GoldenQuestion) -> float:
    shared = set(first.expected_symbols) & set(second.expected_symbols)
    return len(shared) / min(len(first.expected_symbols), len(second.expected_symbols))


def test_there_are_twenty_five_questions_five_of_each_type(heldout):
    assert [q.id for q in heldout] == [f"h{n:02d}" for n in range(1, 26)]
    assert Counter(q.type for q in heldout) == dict.fromkeys(QuestionType, 5)


def test_no_question_covers_the_places_of_a_golden_one_or_of_another_held_out_one(heldout):
    golden = load_golden(EVAL / "golden.jsonl")
    for first, second in [*product(heldout, golden), *combinations(heldout, 2)]:
        assert share(first, second) < 0.75, f"{first.id} and {second.id}"
    texts = {q.question.lower() for q in golden}
    assert not texts & {q.question.lower() for q in heldout}


def test_every_question_has_its_key_points(heldout):
    assert list(load_notes(EVAL / "heldout_notes.jsonl")) == [q.id for q in heldout]


def test_the_places_and_the_points_are_in_the_clone(heldout):
    settings = Settings()
    root = settings.fastapi_repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    indexed = frozenset(f.path for f in scan(root, settings.max_file_size_bytes).included)

    problems = [p for q in heldout for p in verify_question(q, root, indexed)]
    notes = load_notes(EVAL / "heldout_notes.jsonl")
    problems += [p for note in notes.values() for p in verify_note(note, root)]

    assert problems == []
