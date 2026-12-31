"""The labelled facts of C# repositories (S29): the sample, the labels, and the comparison as the
rule in eval/README.md says."""

import json

import pytest

from coderag.eval import aspnet
from coderag.eval.aspnet import (
    CLONES,
    CONCEPTS,
    REVISIONS,
    SAMPLE,
    SETS,
    Found,
    Label,
    bare,
    compare,
    concept_of,
    draw,
    drawn_files,
    file_of,
    load_labels,
    load_sample,
    misplaced,
    normal_path,
    parse_label,
    render,
    sample_of,
    save_labels,
    score,
    weighted,
)
from coderag.graph.build import repository_revision

FILES = [
    (name, concept) for name in SETS for concept in CONCEPTS if file_of(name, concept).is_file()
]


def label(line: int, kind: str, *says: str | None) -> Label:
    return Label(concept_of(kind), "A.cs", line, "quoted", kind, says)


def found(start: int, end: int, kind: str, *says: str | None, **more: object) -> Found:
    return Found(concept_of(kind), "A.cs", start, end, kind, says, **more)  # type: ignore[arg-type]


# --- the files of the repository ------------------------------------------------------------------


@pytest.mark.parametrize(("name", "concept"), FILES)
def test_every_label_is_on_its_line_of_the_pinned_clone(name: str, concept: str) -> None:
    labels = load_labels(file_of(name, concept))
    assert labels
    assert {x.concept for x in labels} == {concept}
    assert {x.repo for x in labels} <= set(SETS[name])
    places = [(x.repo, *x.place) for x in labels]
    assert len(set(places)) == len(places)
    sample = load_sample()
    checked = 0
    for repo in SETS[name]:
        mine = [x for x in labels if x.repo == repo]
        if concept == "access":
            assert {x.file for x in mine} <= set(drawn_files(sample, repo))
        clone = CLONES / repo
        if not (clone / ".git").exists():
            continue
        assert repository_revision(clone) == f"{repo}@{REVISIONS[repo]}"
        assert not [(x.file, x.line, why) for x in mine if (why := misplaced(x, clone))]
        checked += 1
    if not checked:
        pytest.skip("the clones are not here")


def test_the_sample_is_the_one_the_rule_gives() -> None:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert set(sample) == set(REVISIONS)
    present = [repo for repo in sample if (CLONES / repo / ".git").exists()]
    if not present:
        pytest.skip("the clones are not here")
    for repo in present:
        assert sample[repo] == sample_of(repo)


# --- the sample -----------------------------------------------------------------------------------


def test_the_strata_are_told_apart_by_the_pattern_and_drawn_by_hash() -> None:
    texts = {f"L{n}.cs": "await _context.Users.ToListAsync();" for n in range(5)}
    texts |= {f"R{n}.cs": "class Dto { }" for n in range(5)}
    texts["Set.cs"] = "public DbSet<User> Users { get; set; }"
    texts["Ctx.cs"] = "class ShopDbContext : DbContext { }"
    one = draw("repo", texts, 3)
    assert one["likely"]["files"] == 7
    assert one["rest"]["files"] == 5
    assert len(one["likely"]["drawn"]) == len(one["rest"]["drawn"]) == 3
    assert draw("repo", dict(reversed(texts.items())), 3) == one
    assert draw("other", texts, 3) != one


# --- labels --------------------------------------------------------------------------------------

GOOD = {"file": "A.cs", "line": 3, "quote": "MapGet(", "kind": "endpoint"}
GOOD |= {"method": "GET", "path": "/users/{}", "handler": None}


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "route"},
        {"method": "get"},
        {"method": None},
        {"path": "users"},
        {"path": "/users?page=1"},
        {"kind": "conventional"},
        {"line": "3"},
        {"extra": 1},
        {"handler": ""},
    ],
)
def test_a_label_that_is_not_well_formed_is_refused(change: dict[str, object]) -> None:
    parse_label(GOOD, "here")
    with pytest.raises(ValueError):
        parse_label({**GOOD, **change}, "here")


@pytest.mark.parametrize(
    ("kind", "says"),
    [
        ("registration", {"key": "A", "provider": "B", "lifetime": "forever"}),
        ("scan", {"key": "A", "provider": None, "lifetime": None}),
        ("access", {"operation": None, "entity": "A", "collection": None}),
        ("save", {"operation": None, "entity": "A", "collection": None}),
        ("declare", {"operation": "read", "entity": "A", "collection": None}),
    ],
)
def test_what_a_kind_cannot_say_is_refused(kind: str, says: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        parse_label({"file": "A.cs", "line": 3, "quote": "quoted", "kind": kind, **says}, "here")


def test_labels_are_kept_as_they_are(tmp_path) -> None:
    labels = [label(3, "endpoint", "GET", "/ü", None), label(4, "endpoint", "PUT", "/a", "Put")]
    save_labels(labels, tmp_path / "x.jsonl")
    assert load_labels(tmp_path / "x.jsonl") == labels


# --- comparing -----------------------------------------------------------------------------------


def test_names_and_paths_are_compared_without_what_does_not_matter() -> None:
    assert bare("Shop.Data.IRepository<Shop.User?>") == "IRepository<User>"
    assert bare("global::Shop.IRepo< , >") == "IRepo<,>"
    assert bare(None) is None
    assert normal_path("/Api/Users/") == "/api/users"
    assert normal_path("/") == "/"


def test_right_wrong_open_dropped_and_not_labelled() -> None:
    labels = [
        label(1, "endpoint", "GET", "/a", "A"),
        label(2, "endpoint", "GET", "/b", "B"),
        label(3, "endpoint", "GET", "/c", "C"),
        label(4, "endpoint", "GET", "/d", "D"),
        label(5, "conventional", "GET", None, "E"),
    ]
    given = [
        found(1, 1, "endpoint", "GET", "/A", "Other"),
        found(2, 2, "endpoint", "GET", "/x", "B", others=(("GET", "/b", "B"),)),
        found(3, 3, "endpoint", "GET", None, "C", open="computed"),
        found(5, 5, "conventional", "GET", None, "E", open="conventional"),
        found(9, 9, "endpoint", "GET", "/z", "Z"),
    ]
    one = score(labels, given)
    assert (one.right, one.named, one.wanted) == (1, 3, 4)
    assert (one.left_open, one.dropped, one.among) == (1, 1, 1)
    assert (one.paired, one.first_right, one.second_right, one.apart_right) == (2, 2, 1, 1)
    assert one.unanswered == {"conventional: without an answer": 1}
    assert one.reasons == {"computed": 1, "conventional": 1}
    assert sorted(kind for kind, _, _ in one.errors) == [
        "among the candidates",
        "dropped",
        "left open",
        "not labelled",
    ]


def test_records_on_the_same_lines_go_to_the_label_that_says_the_same() -> None:
    labels = [label(2, "endpoint", "GET", "/b", None), label(2, "endpoint", "GET", "/a", None)]
    given = [found(2, 2, "endpoint", "GET", "/a", None), found(1, 3, "endpoint", "GET", "/b", None)]
    assert score(labels, given).right == 2


def test_uses_on_one_line_that_say_the_same_are_one() -> None:
    labels = [label(2, "access", "read", "User", "Users")]
    given = [found(1, 2, "access", "read", "User", "Users")] * 2
    given.append(found(2, 2, "access", "read", "Shop.User", None))
    one = score(labels, given)
    assert (one.right, one.named) == (1, 1)


def test_an_entity_that_is_a_type_parameter_is_right_when_it_is_empty() -> None:
    labels = [label(2, "access", "read", None, None)]
    empty = found(2, 2, "access", "read", None, None, open="type_parameter")
    assert score(labels, [empty]).right == 1
    assert score(labels, [found(2, 2, "access", "read", "User", None)]).right == 0


def test_declarations_are_compared_by_their_entity() -> None:
    labels = [label(2, "declare", None, "User", "Users")]
    assert score(labels, [found(2, 2, "declare", None, "User", "Users")]).right == 1


def test_data_access_counts_in_the_drawn_files_only() -> None:
    use = found(2, 2, "access", "read", "User", "Users")
    assert compare([], [use], [])["access"].named == 0
    assert compare([], [use], ["A.cs"])["access"].named == 1
    route = found(2, 2, "endpoint", "GET", "/", None)
    assert compare([], [route], [])["endpoint"].named == 1


def test_the_weighted_numbers_count_a_file_for_its_stratum() -> None:
    sample = {
        "repo": {
            "likely": {"files": 1, "drawn": ["A.cs"]},
            "rest": {"files": 3, "drawn": ["B.cs"]},
        }
    }
    one = score(
        [label(1, "access", "read", "User", None)], [found(1, 1, "access", "read", "User", None)]
    )
    one.files["B.cs"] = [0, 1, 0]
    assert weighted({"repo": one}, sample) == (1 / 4, 1.0)


def test_the_report_names_the_errors() -> None:
    sample = {
        "repo": {"likely": {"files": 1, "drawn": ["A.cs"]}, "rest": {"files": 0, "drawn": []}}
    }
    labels = [label(1, "access", "read", "User", "Users"), label(4, "save", None, None, None)]
    given = [found(1, 1, "access", "write", "User", "Users")]
    one = compare(labels, given, ["A.cs"])
    text = render("test", {group: {"repo": s} for group, s in one.items()}, sample)
    assert "0/1 (0%)" in text
    assert "`read · User · Users`" in text
    assert "`save`: 0 of 1 labelled places were found" in text
    json.dumps(aspnet.record({group: {"repo": s} for group, s in one.items()}))
