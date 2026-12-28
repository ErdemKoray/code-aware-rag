"""The ten questions about the second repository (S20), checked against its pinned clone."""

from collections import Counter
from pathlib import Path

import pytest

from coderag.config import Settings
from coderag.eval.answer_notes import load_notes, verify_note
from coderag.eval.golden import load_golden, verify_question
from coderag.graph.build import repository_revision
from coderag.scan import scan

CLONE = Path("data/repos/click")
REVISION = "click@cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"  # tag 8.5.1
QUESTIONS = load_golden(Path("eval/click.jsonl"))
NOTES = load_notes(Path("eval/click_notes.jsonl"))


def test_there_are_ten_questions_two_of_each_type_each_with_its_points():
    assert len(QUESTIONS) == 10
    assert set(Counter(question.type for question in QUESTIONS).values()) == {2}
    assert sorted(NOTES) == sorted(question.id for question in QUESTIONS)


def test_every_question_and_point_is_in_the_pinned_clone():
    if not CLONE.is_dir():
        pytest.skip("the click clone is not here (see reports/second-repo.md)")
    assert repository_revision(CLONE) == REVISION
    indexed = frozenset(file.path for file in scan(CLONE, Settings().max_file_size_bytes).included)

    problems = [p for question in QUESTIONS for p in verify_question(question, CLONE, indexed)]
    problems += [p for note in NOTES.values() for p in verify_note(note, CLONE, ("src/", "tests/"))]

    assert problems == []
