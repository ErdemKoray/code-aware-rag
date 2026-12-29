import json

import pytest

from coderag.eval.answer_notes import (
    DOC_ROOTS,
    DOC_SUFFIXES,
    AnswerNote,
    KeyPoint,
    coverage,
    load_notes,
    parse_note,
    points_mentioned,
    verify_note,
)


def point(**overrides) -> dict:
    data = {
        "point": "It joins the scopes with a space.",
        "terms": ["scope_str"],
        "file": "fastapi/mod.py",
        "start": 2,
        "end": 3,
        "quote": 'self.scope_str: str = " ".join(self.scopes)',
    }
    return {**data, **overrides}


def note(count: int = 3, **overrides) -> dict:
    return {"id": "g01", "points": [point(**overrides) for _ in range(count)]}


@pytest.fixture
def clone(tmp_path):
    target = tmp_path / "fastapi" / "mod.py"
    target.parent.mkdir()
    target.write_text(
        "class SecurityScopes:\n    def __init__(self):\n"
        '        self.scope_str: str = " ".join(self.scopes)\n',
        encoding="utf-8",
    )
    return tmp_path


def test_a_note_is_read_with_every_field():
    parsed = parse_note(note())

    assert parsed.id == "g01" and len(parsed.points) == 3
    assert parsed.points[0] == KeyPoint(
        point="It joins the scopes with a space.",
        terms=("scope_str",),
        file="fastapi/mod.py",
        start=2,
        end=3,
        quote='self.scope_str: str = " ".join(self.scopes)',
    )


@pytest.mark.parametrize(
    "data",
    [
        note(count=2),
        note(count=6),
        note(terms=[]),
        note(terms=["a", "b", "c", "d"]),
        note(start="2"),
        {**note(), "extra": 1},
        {"id": "g01", "points": [{**point(), "extra": 1}] * 3},
    ],
)
def test_a_note_of_the_wrong_shape_is_refused(data):
    with pytest.raises(ValueError):
        parse_note(data)


def test_a_point_that_is_in_the_code_checks_out(clone):
    assert verify_note(parse_note(note()), clone) == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"file": "docs/mod.py"}, "under fastapi/ or tests/"),
        ({"file": "fastapi/other.py"}, "does not exist"),
        ({"file": "../fastapi/mod.py"}, "under fastapi/ or tests/"),
        ({"end": 99}, "has 3 lines"),
        ({"start": 3, "end": 2}, "has 3 lines"),
        ({"quote": "not in the file at all"}, "is not in fastapi/mod.py:2-3"),
        ({"quote": "self"}, "shorter than 8"),
        ({"terms": ["nowhere"]}, "term 'nowhere'"),
        (
            {"start": 1, "end": 1, "terms": ["class"], "quote": 'self.scope_str: str = " ".join'},
            "is not in",
        ),
    ],
)
def test_a_point_that_is_not_in_the_code_is_found_out(clone, overrides, message):
    problems = verify_note(parse_note(note(**overrides)), clone)

    assert problems and message in problems[0]


def test_a_point_may_not_cite_a_long_stretch(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text("x = 1  # a line\n" * 100, encoding="utf-8")

    problems = verify_note(
        parse_note(note(file="tests/t.py", start=1, end=60, quote="x = 1  # a line", terms=["x"])),
        tmp_path,
    )

    assert problems and "more than 40 lines" in problems[0]


def test_load_reads_lines_and_refuses_a_repeated_id(tmp_path):
    path = tmp_path / "notes.jsonl"
    path.write_text(json.dumps(note()) + "\n\n", encoding="utf-8")
    assert list(load_notes(path)) == ["g01"]

    path.write_text(json.dumps(note()) + "\n" + json.dumps(note()) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate id g01"):
        load_notes(path)


def test_the_share_of_points_an_answer_mentions():
    parsed = AnswerNote(
        id="g01",
        points=(
            KeyPoint(point="a", terms=("scope_str",), file="f", start=1, end=1, quote="q"),
            KeyPoint(
                point="b", terms=("401", "WWW-Authenticate"), file="f", start=1, end=1, quote="q"
            ),
            KeyPoint(point="c", terms=("None",), file="f", start=1, end=1, quote="q"),
        ),
    )
    answer = "It sets `scope_str`, and raises 401 with a www-authenticate header. Nonexistent."

    assert points_mentioned(answer, parsed) == (True, True, False)  # "None" is not a word of it
    assert coverage(answer, parsed) == pytest.approx(2 / 3)
    assert coverage("", parsed) == 0.0


def test_every_golden_question_has_key_points_that_are_in_the_clone():
    from pathlib import Path

    from coderag.config import Settings
    from coderag.eval.golden import load_golden

    root = Path(__file__).resolve().parents[1] / "eval"
    questions = load_golden(root / "golden.jsonl")
    notes = load_notes(root / "answer_notes.jsonl")

    assert sorted(notes) == sorted(q.id for q in questions)  # a note for each, none extra
    clone = Settings().repo_path
    if not clone.is_dir():
        pytest.skip(f"FastAPI clone not found at {clone}")
    problems = [problem for note in notes.values() for problem in verify_note(note, clone)]

    assert problems == []


def test_a_point_may_cite_markdown_only_where_markdown_is_asked_for(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "why.md").write_text("# Why\nIt nests commands.\n", encoding="utf-8")
    data = note(file="docs/why.md", start=2, end=2, quote="It nests commands.", terms=["nests"])
    parsed = parse_note(data)

    assert verify_note(parsed, tmp_path, DOC_ROOTS, DOC_SUFFIXES) == []
    assert "is not a .py file" in verify_note(parsed, tmp_path)[0]
