import json
from pathlib import Path

import pytest

from coderag.eval.golden import (
    GoldenQuestion,
    LineRange,
    QuestionType,
    load_golden,
    parse_question,
    symbol_spans,
    verify_question,
)


def valid(**overrides) -> dict:
    data = {
        "id": "g01",
        "question": "Where is the helper that builds the greeting defined?",
        "type": "definition",
        "expected_files": ["pkg/mod.py"],
        "expected_symbols": ["pkg/mod.py::greet"],
    }
    return {**data, **overrides}


# --- the schema ------------------------------------------------------------------


def test_a_minimal_question_has_the_defaults():
    question = parse_question(valid())

    assert question.type is QuestionType.DEFINITION
    assert question.expected_lines == ()
    assert question.note == ""


def test_every_field_is_read():
    question = parse_question(
        valid(
            expected_lines=[{"file": "pkg/mod.py", "start": 1, "end": 3}],
            note="Because.",
        )
    )

    assert question.expected_lines == (LineRange(file="pkg/mod.py", start=1, end=3),)
    assert question.note == "Because."


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"extra": 1}, "unknown field"),
        ({"type": "essay"}, "type must be one of"),
        ({"id": 1}, "id must be a string"),
        ({"id": " "}, "id must not be empty"),
        ({"question": "Too short?"}, "at least 15 characters"),
        ({"question": "A long question\nover two lines?"}, "one line"),
        ({"question": "Where is the thing in main.py defined?"}, "must not name a file"),
        ({"expected_files": []}, "expected_files must not be empty"),
        ({"expected_files": ["pkg/mod.py", "pkg/mod.py"]}, "duplicate"),
        ({"expected_files": "pkg/mod.py"}, "list of strings"),
        ({"expected_files": ["/abs/mod.py"], "expected_symbols": ["/abs/mod.py::f"]}, "relative"),
        ({"expected_files": ["pkg\\mod.py"], "expected_symbols": ["pkg\\mod.py::f"]}, "relative"),
        ({"expected_files": ["../mod.py"], "expected_symbols": ["../mod.py::f"]}, "relative"),
        ({"expected_files": ["pkg/mod.txt"], "expected_symbols": ["pkg/mod.txt::f"]}, "relative"),
        ({"expected_symbols": []}, "expected_symbols must not be empty"),
        ({"expected_symbols": ["pkg/mod.py::f", "pkg/mod.py::f"]}, "duplicate"),
        ({"expected_symbols": ["pkg/mod.py"]}, "must be 'file::name'"),
        ({"expected_symbols": ["pkg/other.py::f"]}, "must be 'file::name'"),
        ({"expected_symbols": ["pkg/mod.py::"]}, "must be 'file::name'"),
        ({"type": "multi_file"}, "at least two files"),
        ({"expected_lines": [{"file": "pkg/other.py", "start": 1, "end": 2}]}, "not expected"),
        ({"expected_lines": [{"file": "pkg/mod.py", "start": 3, "end": 2}]}, "invalid line range"),
        ({"expected_lines": [{"file": "pkg/mod.py", "start": 0, "end": 2}]}, "invalid line range"),
        (
            {"expected_lines": [{"file": "pkg/mod.py", "start": "1", "end": 2}]},
            "{file, start, end}",
        ),
        ({"expected_lines": [{"file": "pkg/mod.py", "start": 1}]}, "{file, start, end}"),
        ({"expected_lines": {"file": "pkg/mod.py"}}, "must be a list"),
    ],
)
def test_bad_questions_are_rejected_with_a_reason(change, message):
    with pytest.raises(ValueError, match=message):
        parse_question(valid(**change))


def test_missing_fields_and_non_objects_are_rejected():
    data = valid()
    del data["question"]

    with pytest.raises(ValueError, match="missing field"):
        parse_question(data)
    with pytest.raises(ValueError, match="JSON object"):
        parse_question(["not", "an", "object"])


def test_a_multi_file_question_with_two_files_is_fine():
    question = parse_question(
        valid(
            type="multi_file",
            expected_files=["pkg/mod.py", "pkg/other.py"],
            expected_symbols=["pkg/mod.py::greet", "pkg/other.py::use"],
        )
    )

    assert question.type is QuestionType.MULTI_FILE


# --- loading -----------------------------------------------------------------------


def write_lines(path: Path, *items: object) -> Path:
    path.write_text("\n".join(json.dumps(item) for item in items) + "\n", encoding="utf-8")
    return path


def test_load_reads_every_line_and_skips_blank_ones(tmp_path):
    path = tmp_path / "golden.jsonl"
    path.write_text(
        json.dumps(valid(id="g01")) + "\n\n" + json.dumps(valid(id="g02")) + "\n", encoding="utf-8"
    )

    assert [q.id for q in load_golden(path)] == ["g01", "g02"]


def test_load_names_the_line_of_a_bad_question(tmp_path):
    path = write_lines(tmp_path / "golden.jsonl", valid(id="g01"), valid(id="g02", type="x"))

    with pytest.raises(ValueError, match=r"golden.jsonl:2: type must be one of"):
        load_golden(path)


def test_load_rejects_broken_json_and_duplicate_ids(tmp_path):
    broken = tmp_path / "broken.jsonl"
    broken.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"broken.jsonl:1: not valid JSON"):
        load_golden(broken)

    duplicate = write_lines(tmp_path / "dup.jsonl", valid(id="g01"), valid(id="g01"))
    with pytest.raises(ValueError, match="duplicate id"):
        load_golden(duplicate)


# --- checking against a repository -----------------------------------------------------

MODULE = b'''\
"""Module."""

VALUE = 1
A, B = 1, 2


def greet(name):
    return name


@decorator
class Greeter:
    attribute = 1

    def hello(self):
        pass

    class Inner:
        def deep(self):
            pass


def other():
    def local():
        pass
'''


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_bytes(MODULE)
    (tmp_path / "pkg" / "broken.py").write_bytes(b"def (:\n")
    return tmp_path


INDEXED = frozenset({"pkg/mod.py", "pkg/broken.py"})


def question(**overrides) -> GoldenQuestion:
    return parse_question(valid(**overrides))


def test_symbol_spans_cover_definitions_and_module_variables():
    spans = symbol_spans(MODULE)

    assert spans["greet"] == (7, 8)
    assert spans["Greeter"] == (11, 20)  # starts at the decorator
    assert spans["Greeter.hello"] == (15, 16)
    assert spans["Greeter.Inner.deep"] == (19, 20)
    assert spans["VALUE"] == (3, 3)
    assert spans["A"] == spans["B"] == (4, 4)
    assert "other" in spans
    assert "local" not in spans and "other.local" not in spans
    assert "Greeter.attribute" not in spans


def test_a_correct_question_has_no_problems(repo):
    good = question(
        expected_symbols=["pkg/mod.py::greet", "pkg/mod.py::Greeter.hello"],
        expected_lines=[{"file": "pkg/mod.py", "start": 7, "end": 8}],
    )

    assert verify_question(good, repo, INDEXED) == []


def test_a_file_that_is_not_indexed_is_a_problem(repo):
    (repo / "pkg" / "docs_src.py").write_bytes(MODULE)

    problems = verify_question(
        question(expected_files=["pkg/docs_src.py"], expected_symbols=["pkg/docs_src.py::greet"]),
        repo,
        INDEXED,
    )

    assert problems == ["g01: pkg/docs_src.py is not an indexed file of the repository"]


def test_a_missing_symbol_is_a_problem(repo):
    problems = verify_question(
        question(expected_symbols=["pkg/mod.py::Greeter.missing"]), repo, INDEXED
    )

    assert problems == ["g01: pkg/mod.py defines no 'Greeter.missing'"]


def test_a_file_that_does_not_parse_is_a_problem(repo):
    problems = verify_question(
        question(expected_files=["pkg/broken.py"], expected_symbols=["pkg/broken.py::f"]),
        repo,
        INDEXED,
    )

    assert len(problems) == 1 and "does not parse" in problems[0]


def test_lines_past_the_end_of_the_file_are_a_problem(repo):
    bad = question(expected_lines=[{"file": "pkg/mod.py", "start": 7, "end": 500}])

    problems = verify_question(bad, repo, INDEXED)

    assert len(problems) == 1 and "lines, not 500" in problems[0]


def test_lines_that_miss_the_expected_symbols_are_a_problem(repo):
    bad = question(expected_lines=[{"file": "pkg/mod.py", "start": 3, "end": 3}])

    problems = verify_question(bad, repo, INDEXED)

    assert len(problems) == 1 and "touch none of the expected symbols" in problems[0]


def test_lines_that_overlap_a_symbol_are_accepted(repo):
    ok = question(expected_lines=[{"file": "pkg/mod.py", "start": 1, "end": 7}])

    assert verify_question(ok, repo, INDEXED) == []
