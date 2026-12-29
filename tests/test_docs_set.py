from collections import Counter
from pathlib import Path

import pytest

from coderag.eval.answer_notes import DOC_ROOTS, DOC_SUFFIXES, load_notes, verify_note
from coderag.eval.docs_golden import load_docs_golden, section_ranges

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = load_docs_golden(ROOT / "eval" / "docs.jsonl")
CLONES = {name: ROOT / "data" / "repos" / name for name in ("fastapi", "click")}


def test_the_set_is_balanced_between_the_repositories_and_types() -> None:
    assert [q.id for q in QUESTIONS] == [f"d{n:02d}" for n in range(1, 17)]
    pairs = Counter((q.repo, q.type) for q in QUESTIONS)
    assert pairs == {
        (repo, kind): 4 for repo in ("fastapi", "click") for kind in ("install", "architecture")
    }


def test_no_question_points_at_a_file_that_is_left_out() -> None:
    for question in QUESTIONS:
        for file in question.expected_files:
            assert not file.endswith(("release-notes.md", "CHANGES.md")), question.id
            if question.repo == "fastapi" and file.startswith("docs/"):
                assert file.startswith("docs/en/"), question.id


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q.id)
def test_every_expected_section_is_in_the_clone(question) -> None:
    root = CLONES[question.repo]
    if not root.is_dir():
        pytest.skip("the repository is not cloned")
    assert section_ranges(question, root)


def test_every_question_has_key_points_that_its_clone_shows() -> None:
    notes = load_notes(ROOT / "eval" / "docs_notes.jsonl")
    assert set(notes) == {q.id for q in QUESTIONS}
    if not all(root.is_dir() for root in CLONES.values()):
        pytest.skip("the repositories are not cloned")
    problems = []
    for question in QUESTIONS:
        note = notes[question.id]
        problems += verify_note(note, CLONES[question.repo], DOC_ROOTS, DOC_SUFFIXES)
    assert problems == []
