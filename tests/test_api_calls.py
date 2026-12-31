"""The labelled API calls (S28): well formed, true to the pinned clones, and compared as the rule
in eval/README.md says."""

import json
from pathlib import Path

import pytest

from coderag.eval import api_calls
from coderag.eval.api_calls import (
    CLONES,
    REVISIONS,
    SETS,
    Found,
    Label,
    load_labels,
    misplaced,
    normal,
    parse_label,
    render,
    save_labels,
    score,
)
from coderag.graph.build import repository_revision


def label(line: int, method: str | None, path: str | None, kind: str = "call") -> Label:
    return Label(file="a.ts", line=line, quote="fetch(", kind=kind, method=method, path=path)


def found(start: int, end: int, method: str | None, path: str | None) -> Found:
    return Found("a.ts", start, end, method, path, "fetch")


@pytest.mark.parametrize("name", [name for name, path in SETS.items() if path.is_file()])
def test_every_label_is_on_its_line_of_the_pinned_clone(name: str) -> None:
    labels = load_labels(SETS[name])
    assert labels
    keys = [(x.repo, x.file, x.line, x.says) for x in labels]
    assert len(set(keys)) == len(keys)
    checked = 0
    for repo in sorted({x.repo for x in labels}):
        clone = CLONES / repo
        if not (clone / ".git").exists():
            continue
        assert repository_revision(clone) == f"{repo}@{REVISIONS[repo]}"
        wrong = [(x, why) for x in labels if x.repo == repo and (why := misplaced(x, clone))]
        assert not wrong
        checked += 1
    if not checked:
        pytest.skip("the clones are not here")


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "route"},
        {"method": "get"},
        {"path": "users"},
        {"path": "/users?page=1"},
        {"kind": "wrapper"},
        {"line": "3"},
        {"extra": 1},
    ],
)
def test_a_label_that_is_not_well_formed_is_refused(change: dict) -> None:
    good = {
        "file": "a.ts",
        "line": 3,
        "quote": "fetch('/users')",
        "kind": "call",
        "method": "GET",
        "path": "/users",
        "host": None,
    }
    assert parse_label(good, "here").path == "/users"
    with pytest.raises(ValueError):
        parse_label({**good, **change}, "here")


def test_labels_are_kept_as_they_are(tmp_path: Path) -> None:
    labels = [label(3, "GET", "/users/{}"), label(9, None, None, "wrapper")]
    save_labels(labels, tmp_path / "x.jsonl")
    assert load_labels(tmp_path / "x.jsonl") == labels


def test_a_call_is_right_when_method_and_path_are() -> None:
    labels = [
        label(1, "GET", "/a"),
        label(2, "POST", "/b"),
        label(3, "GET", "/c/{}"),
        label(4, "GET", "/d"),
        label(5, "GET", "/e"),
        label(6, "GET", None),
        label(7, None, None, "wrapper"),
    ]
    given = [
        found(1, 1, "GET", "/a"),
        found(2, 2, "GET", "/b"),
        found(3, 3, "GET", "/x"),
        found(4, 4, "GET", None),
        found(6, 6, "GET", None),
        found(9, 9, "GET", "/z"),
    ]
    made = score(labels, given)
    assert (made.right, made.named, made.wanted) == (1, 4, 5)
    assert (made.precision, made.recall) == (0.25, 0.2)
    assert (made.path_right, made.method_right, made.both_named) == (2, 2, 3)
    assert (made.left_open, made.dropped) == (1, 1)
    assert made.pathless == {"call: without a path": 1, "wrapper: nothing": 1}
    assert [kind for kind, _, _ in made.errors] == [
        "wrong method",
        "wrong path",
        "left open",
        "dropped",
        "not labelled",
    ]


def test_each_call_and_each_label_is_used_once() -> None:
    two = [label(5, "GET", "/a"), label(5, "GET", "/b")]
    one = score(two, [found(4, 8, "GET", "/b")])
    assert (one.right, one.dropped) == (1, 1)
    # A call around another: each label gets the one that says the same.
    made = score(
        [label(4, "GET", "/a"), label(5, "GET", "/b")],
        [
            found(4, 8, "GET", "/a"),
            found(5, 5, "GET", "/b"),
        ],
    )
    assert (made.right, made.named) == (2, 2)


def test_a_path_is_compared_without_query_and_last_slash() -> None:
    assert normal("/a/{}{}/?x=1") == "/a/{}"
    assert normal("/") == "/" and normal(None) is None


def test_the_report_names_every_error() -> None:
    scores = {"shop": score([label(1, "GET", "/a")], [found(9, 9, "GET", "/z")])}
    text = render("test", scores)
    assert "0/1 (0%)" in text
    assert "`a.ts:1`" in text and "`a.ts:9`" in text and "dropped 1, not labelled 1" in text


def test_the_command_writes_numbers_and_text(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(api_calls, "measure", lambda name: {"shop": score([], [])})
    out, record = tmp_path / "x.md", tmp_path / "deep" / "x.json"
    assert api_calls.main(["test", "-o", str(out), "--json", str(record)]) == 0
    assert out.read_text(encoding="utf-8").startswith("## The test set")
    assert '"right": 0' in record.read_text(encoding="utf-8")


def test_the_record_holds_every_error_and_the_labels_without_a_path(tmp_path, monkeypatch) -> None:
    labels = [label(1, "GET", "/a"), label(5, None, None, "wrapper")]
    made = {"shop": score(labels, [found(5, 5, "GET", None), found(9, 9, "GET", "/z")])}
    monkeypatch.setattr(api_calls, "measure", lambda name: made)
    record = tmp_path / "x.json"
    assert api_calls.main(["development", "-o", str(tmp_path / "x.md"), "--json", str(record)]) == 0
    said = json.loads(record.read_text(encoding="utf-8"))["shop"]
    assert said["pathless"] == {"wrapper: without a path": 1}
    assert [error["kind"] for error in said["errors"]] == ["dropped", "not labelled"]
