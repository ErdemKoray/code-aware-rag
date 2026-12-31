"""The labelled calls, endpoints and tables of sprint 30: the sample, the labels, and the comparison
as the rule in eval/README.md says."""

import json
from pathlib import Path

import pytest
from test_graph_api_links import SHOP

from coderag.adapters.registry import link_all
from coderag.eval import links
from coderag.eval.links import (
    CALL,
    CLONES,
    ENDPOINT,
    LIKELY_SQL,
    REVISIONS,
    SAMPLE,
    SETS,
    SQL,
    Found,
    Label,
    Measured,
    compare,
    concept_of,
    file_of,
    found_in,
    load_labels,
    load_sample,
    misplaced,
    parse_label,
    record,
    render,
    sample_of,
    save_labels,
    score,
    score_links,
)
from coderag.graph.api_links import CallReport
from coderag.graph.build import read_repository, repository_revision

FILES = [
    (name, concept)
    for name, concepts in SETS.items()
    for concept in concepts
    if file_of(name, concept).is_file()
]


def label(line: int, kind: str, *says: str | None, **more: object) -> Label:
    said = (*says, *(None,) * (3 - len(says)))
    return Label(concept_of(kind), "a.ts", line, "quoted", kind, said, **more)  # type: ignore[arg-type]


def found(start: int, end: int, kind: str, *says: str | None, **more: object) -> Found:
    said = (*says, *(None,) * (3 - len(says)))
    return Found(concept_of(kind), "a.ts", start, end, kind, said, **more)  # type: ignore[arg-type]


# --- the files of the repository ------------------------------------------------------------------


@pytest.mark.parametrize(("name", "concept"), FILES)
def test_every_label_is_on_its_line_of_the_pinned_clone(name: str, concept: str) -> None:
    labels = load_labels(file_of(name, concept))
    assert labels
    assert {x.concept for x in labels} == {concept}
    assert {x.repo for x in labels} <= set(SETS[name][concept])
    places = [(x.repo, *x.place) for x in labels]
    assert len(set(places)) == len(places)
    sample, checked = load_sample(), 0
    for repo in SETS[name][concept]:
        mine = [x for x in labels if x.repo == repo]
        if concept == SQL:
            drawn = {path for stratum in sample[repo].values() for path in stratum["drawn"]}
            assert {x.file for x in mine} <= drawn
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
    assert set(sample) == {repo for one in SETS.values() for repo in one.get(SQL, ())}
    present = [repo for repo in sample if (CLONES / repo / ".git").exists()]
    if not present:
        pytest.skip("the clones are not here")
    for repo in present:
        assert sample[repo] == sample_of(repo)


@pytest.mark.parametrize(
    ("text", "likely"),
    [
        ('db.fetch("SELECT id\\n FROM users")', True),
        ("db.run(`insert or replace into users values (?)`)", True),
        ('f"UPDATE {table} SET x = 1"', True),
        ("'delete from users'", True),
        ('import { Select } from "@/components/select"', False),
        ("please update the settings", False),
    ],
)
def test_the_pattern_tells_sql_from_an_import(text: str, likely: bool) -> None:
    assert bool(LIKELY_SQL.search(text)) is likely


# --- labels ---------------------------------------------------------------------------------------

CALLED = {"file": "a.ts", "line": 3, "quote": "api.get(", "kind": "call", "host": None}
CALLED |= {"method": "GET", "path": "/users/{}", "others": [], "why": None}
CALLED |= {"endpoints": [{"file": "b.py", "line": 7}]}
SERVED = {"file": "b.py", "line": 7, "quote": "@router.get", "kind": "endpoint"}
SERVED |= {"method": "GET", "path": "/users/{}", "handler": "one"}
USED = {"file": "b.py", "line": 9, "quote": "FROM users", "kind": "sql"}
USED |= {"operation": "read", "table": "users"}


@pytest.mark.parametrize(
    ("good", "change"),
    [
        (CALLED, {"method": "get"}),
        (CALLED, {"path": "users"}),
        (CALLED, {"others": ["GET users"]}),
        (CALLED, {"endpoints": []}),
        (CALLED, {"why": "missing"}),
        (CALLED, {"endpoints": [], "why": "perhaps"}),
        (CALLED, {"endpoints": [{"file": "b.py"}]}),
        (CALLED, {"kind": "wrapper"}),
        (CALLED, {"extra": 1}),
        (SERVED, {"method": None}),
        (SERVED, {"path": "/users?all=1"}),
        (USED, {"operation": "select"}),
        (USED, {"table": ""}),
        (USED, {"kind": "table"}),
    ],
)
def test_a_label_that_is_not_well_formed_is_refused(
    good: dict[str, object], change: dict[str, object]
) -> None:
    parse_label(good, "here")
    with pytest.raises(ValueError):
        parse_label({**good, **change}, "here")


def test_labels_are_kept_as_they_are(tmp_path) -> None:
    labels = [
        parse_label(CALLED, "here", "shop"),
        parse_label({**CALLED, "path": None, "endpoints": [], "why": "unknown"}, "here", "shop"),
        parse_label(SERVED, "here", "shop"),
        parse_label(USED, "here", "shop"),
    ]
    save_labels(labels, tmp_path / "x.jsonl")
    assert load_labels(tmp_path / "x.jsonl") == labels


# --- comparing answers ----------------------------------------------------------------------------


def test_a_call_with_a_right_candidate_is_wrong_and_told_apart() -> None:
    labels = [label(3, "call", "GET", "/api/users"), label(9, "call", "POST", "/api/users")]
    records = [
        found(3, 3, "call", "GET", "/users", others=(("GET", "/api/Users/", None),)),
        found(8, 10, "call", "POST", "/API/users"),
    ]
    one = score(labels, records)
    assert (one.right, one.named, one.wanted, one.among) == (1, 2, 2, 1)


def test_a_table_is_compared_without_quotes_and_case() -> None:
    labels = [label(4, "sql", "read", "users"), label(5, "sql", "write", "orders")]
    records = [found(3, 6, "sql", "read", '"Users"'), found(3, 6, "sql", "read", "orders")]
    one = score(labels, records)
    assert (one.right, one.named, one.wanted) == (1, 2, 2)


def test_a_wrapper_and_a_route_nobody_includes_name_no_answer() -> None:
    labels = [label(3, "wrapper"), label(5, "call", "GET", "/a")]
    one = score(labels, [found(3, 3, "call", "GET", None, open="parameter")])
    assert (one.named, one.wanted, one.dropped) == (0, 1, 1)
    assert dict(one.unanswered) == {"wrapper: without an answer": 1}
    unserved = score([label(3, "unserved", "GET", "/a")], [found(3, 3, "unserved", "GET", "/a")])
    assert (unserved.named, unserved.wanted) == (0, 0)


# --- comparing links ------------------------------------------------------------------------------


def called(line: int, *endpoints: tuple[str, int], why: str | None = None) -> Label:
    return label(line, "call", "GET", f"/{line}", endpoints=endpoints, why=why)


def linked(line: int, *links: tuple[str, int, int], **more: object) -> Found:
    return found(line, line, "call", "GET", f"/{line}", status="matched", links=links, **more)


def test_wrong_links_are_counted_among_the_given_and_found_ones_among_the_labelled() -> None:
    labels = [
        called(1, ("b.py", 10)),
        called(2, ("b.py", 20)),
        called(3, ("b.py", 30)),
        called(4, why="external"),
        called(5, ("b.py", 50)),
    ]
    records = [
        linked(1, ("b.py", 9, 12)),  # right: the line of the label is in the lines of the endpoint
        linked(2, ("b.py", 30, 31)),  # wrong
        found(3, 3, "call", "GET", "/3", status="ambiguous", candidates=(("b.py", 30, 30),)),
        linked(4, ("b.py", 40, 40)),  # wrong: another server answers
        found(5, 5, "call", "GET", None, reason="open"),
        linked(6, ("b.py", 60, 60)),  # no such call
    ]
    one = score_links(labels, records)
    assert (one.given, one.wrong) == (4, 3)
    assert (one.labelled, one.found) == (4, 1)
    assert (one.addressed, one.found_addressed) == (3, 1)
    assert (one.ambiguous, one.among) == (1, 1)
    assert one.said["external", "matched"] == 1
    assert one.said["endpoint", "unmatched: open"] == 1
    assert [kind for kind, _, _ in one.errors] == [
        "wrong link",
        "not found",
        "wrong link",
        "not found",
        "link of a call that is not labelled",
    ]


def test_a_call_with_two_addresses_has_two_links() -> None:
    labels = [called(1, ("b.py", 10), ("b.py", 20))]
    one = score_links(labels, [linked(1, ("b.py", 10, 10))])
    assert (one.given, one.wrong, one.labelled, one.found) == (1, 0, 2, 1)
    assert one.recall == 0.5
    assert [kind for kind, _, _ in one.errors] == ["not found"]


def test_nothing_is_no_rate() -> None:
    one = score_links([], [])
    assert one.wrong_rate is None
    assert one.recall is None
    assert CALL in SETS["test"]


# --- from a repository to a report ----------------------------------------------------------------

SERVER = (
    SHOP["server/main.py"]
    + """

lost = APIRouter()


@lost.get("/lost")
def nobody_includes_it():
    db.execute("DELETE FROM users")
"""
)


@pytest.fixture
def records(tmp_path) -> list[Found]:
    for path, text in {**SHOP, "server/main.py": SERVER}.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
    files = read_repository(tmp_path, 500_000, 4_000, "all")
    facts = link_all([file.reading for file in files]).facts
    return found_in(facts, (file.path for file in files if file.is_test))


def test_the_records_of_a_repository(records) -> None:
    calls = {one.start: one for one in records if one.concept == CALL}
    assert set(calls) == {2, *range(5, 11)}  # not the call of the test
    user = calls[6]
    assert user.says == ("GET", "/api/users/{}", None) and user.status == "matched"
    assert user.links == (("server/main.py", 11, 11),)
    assert calls[10].others == (("GET", "/api/people", None),)
    assert (calls[2].open, calls[8].reason) == ("parameter", "missing")
    served = {
        one.says[2]: (one.kind, one.says[1], one.open) for one in records if one.concept == ENDPOINT
    }
    assert served == {
        "every_user": ("endpoint", "/api/users", None),
        "one_user": ("endpoint", "/api/users/{}", None),
        "nobody_includes_it": ("unserved", "/lost", "prefix"),  # its whole path is not known
    }
    assert [(one.says, one.kind) for one in records if one.concept == SQL] == [
        (("delete", "users", None), "sql")
    ]


def test_the_report_and_its_numbers(records) -> None:
    def labelled(file: str, line: int, kind: str, *says: str | None, **more: object) -> Label:
        said = (*says, *(None,) * (3 - len(says)))
        return Label(concept_of(kind), file, line, "quoted", kind, said, "shop-pulse", **more)  # type: ignore[arg-type]

    web, server = "web/src/api.ts", "server/main.py"
    labels = [
        labelled(web, 5, "call", "GET", "/api/users", endpoints=((server, 6),)),
        labelled(web, 6, "call", "GET", "/api/users/{}", endpoints=((server, 6),)),  # another one
        labelled(web, 9, "call", "GET", "/repos/a/b", why="external"),
        labelled(server, 6, "endpoint", "GET", "/api/users", "every_user"),
        labelled(server, 11, "endpoint", "GET", "/api/users/{}", "one_user"),
        labelled(server, 25, "sql", "delete", "users"),
    ]
    scores, said = compare("test", "shop-pulse", labels, records, drawn=[server])
    assert said is not None and (said.given, said.wrong, said.labelled, said.found) == (3, 2, 2, 1)
    assert scores[ENDPOINT].precision == scores[ENDPOINT].recall == 1
    assert (
        scores[SQL].right == 1
        and compare("test", "shop-pulse", labels, records, [])[0][SQL].right == 0
    )

    calls = {"shop-pulse": CallReport(6, 3, 0, 3, {"external": 1, "missing": 2}, 1, 1)}
    made = Measured(
        {c: {"shop-pulse": one} for c, one in scores.items()}, {"shop-pulse": said}, calls
    )
    sample = {"shop-pulse": {"likely": {"files": 1, "drawn": [server]}}}
    text = render("test", made, sample, "abc1234")
    assert "Reached: 66.7% wrong, 50.0% found" in text
    assert (
        "`web/src/api.ts:6` | wrong link | server/main.py:6 | matched (server/main.py:11)" in text
    )
    assert "| shop-pulse | 6 | 3/6 (50%) | 0 | 1 | 2 | 1 |" in text
    assert "Weighted by the size of the strata: precision 100.0%, recall 100.0%." in text
    kept = json.loads(json.dumps(record(made, "abc1234")))
    assert kept["links"]["shop-pulse"]["said"]["external -> unmatched: external"] == 1
    assert len(kept["links"]["shop-pulse"]["errors"]) == 2


def test_the_test_set_is_measured_once(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(links, "REPORTS", tmp_path)
    monkeypatch.setattr(links, "measure", lambda name: Measured())
    changed = ["M src/x.py"]
    monkeypatch.setattr(links, "_git", lambda *words: changed[0] if words[0] == "status" else "abc")
    assert links.main(["test"]) == 1 and "commit the extractors first" in capsys.readouterr().err
    changed[0] = ""
    assert links.main(["test"]) == 0
    assert "as of `abc`" in (tmp_path / "test.md").read_text(encoding="utf-8")
    assert json.loads((tmp_path / "test.json").read_text(encoding="utf-8"))["revision"] == "abc"
    assert links.main(["test"]) == 1 and "measured once" in capsys.readouterr().err

    assert links.main(["development"]) == 0  # printed only
    assert [file.name for file in tmp_path.iterdir()] == ["test.json", "test.md"]
    assert links.main(["golden", "--write"]) == 0 and Path(tmp_path / "golden.md").is_file()
