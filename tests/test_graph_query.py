import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from graph_repo import write_repo
from typer.testing import CliRunner

from coderag.cli import app
from coderag.graph.build import build_graph, read_repository
from coderag.graph.query import (
    callees,
    callers,
    callers_by_name,
    describe,
    find_symbols,
    format_callees,
    format_callers,
    format_symbol,
    subclasses,
)
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)
runner = CliRunner()


@pytest.fixture(scope="module")
def db_path(tmp_path_factory) -> Path:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    path = tmp_path_factory.mktemp("db") / "graph.sqlite"
    build_graph(read_repository(root, *SIZES), path, source="fixture")
    return path


@pytest.fixture(scope="module")
def graph(db_path) -> Iterator[sqlite3.Connection]:
    connection = open_graph(db_path)
    yield connection
    connection.close()


def labels(symbols) -> list[str]:
    return [symbol.label for symbol in symbols]


# --- finding symbols -----------------------------------------------------------------


def test_a_bare_name_matches_every_symbol_with_that_name(graph):
    assert labels(find_symbols(graph, "prepare")) == [
        "pkg/core.py::Base.prepare",
        "pkg/core.py::Child.prepare",
    ]
    assert labels(find_symbols(graph, "SessionDep")) == [
        "app/deps.py::SessionDep",
        "app/other_deps.py::SessionDep",
    ]


def test_a_dotted_name_matches_the_qualified_name_or_its_end(graph):
    assert labels(find_symbols(graph, "Child.prepare")) == ["pkg/core.py::Child.prepare"]
    assert labels(find_symbols(graph, "core.py::Child")) == []
    assert labels(find_symbols(graph, "Base.run")) == ["pkg/core.py::Base.run"]


def test_path_and_qualified_name_pick_exactly_one(graph):
    assert labels(find_symbols(graph, "pkg/core.py::Child.prepare")) == [
        "pkg/core.py::Child.prepare"
    ]
    assert labels(find_symbols(graph, "pkg/helpers.py::Child")) == []


def test_module_symbols_are_found_only_by_path(graph):
    assert find_symbols(graph, "<module>") == []
    assert labels(find_symbols(graph, "app/main.py::<module>")) == ["app/main.py::<module>"]


def test_source_files_come_before_test_files(graph):
    found = find_symbols(graph, "test_read") + find_symbols(graph, "read_items")

    assert [symbol.is_test for symbol in found] == [True, False]
    assert labels(find_symbols(graph, "go")) == ["app/main.py::Local.go", "pkg/core.py::Child.go"]


def test_symbol_info_carries_what_the_graph_knows(graph):
    (symbol,) = find_symbols(graph, "read_items")

    assert symbol.kind == "function" and symbol.decorators == ('app.get("/items")',)
    assert symbol.location == "app/main.py:24-26"
    assert symbol.signature and symbol.signature.startswith("def read_items(")


# --- callers and callees -----------------------------------------------------------------


def test_callers_are_the_resolved_calls_to_a_symbol(graph):
    (symbol,) = find_symbols(graph, "Base.prepare")

    found = callers(graph, symbol)

    assert [(edge.symbol.label, edge.text) for edge in found if edge.symbol] == [
        ("pkg/core.py::Base.run", "self.prepare"),
        ("pkg/core.py::Child.prepare", "super().prepare"),
    ]


def test_a_class_is_called_where_it_is_instantiated_and_has_subclasses(graph):
    (child,) = find_symbols(graph, "pkg/core.py::Child")

    assert [edge.symbol.label for edge in callers(graph, child) if edge.symbol] == [
        "pkg/core.py::make"
    ]
    assert labels(subclasses(graph, child)) == ["app/main.py::Local"]


def test_callees_say_what_each_call_became(graph):
    (symbol,) = find_symbols(graph, "Child.prepare")

    found = callees(graph, symbol)

    assert [(e.text, e.resolution, e.external) for e in found] == [
        ("super().prepare", "symbol", None),
        ("super", "builtin", None),
        ("json.dumps", "stdlib", "json.dumps"),
    ]
    assert found[0].symbol and found[0].symbol.label == "pkg/core.py::Base.prepare"


def test_callers_by_name_are_candidates_with_no_resolved_target(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text(
        "class Connection:\n    def close(self):\n        pass\n\n\n"
        "def finish(connection):\n    connection.close()\n    Connection().close()\n",
        encoding="utf-8",
    )
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")
    connection = open_graph(tmp_path / "g.sqlite")
    (close,) = find_symbols(connection, "Connection.close")

    assert callers(connection, close) == []
    assert [
        (e.symbol.label, e.text, e.resolution)
        for e in callers_by_name(connection, close)
        if e.symbol
    ] == [
        ("a.py::finish", "Connection().close", "chained"),
        ("a.py::finish", "connection.close", "instance"),
    ]


# --- the written answers -----------------------------------------------------------------


def test_symbol_shows_location_signature_bases_and_subclasses(graph):
    text = format_symbol(graph, "pkg/core.py::Child")

    assert text is not None
    assert text.splitlines() == [
        "1 match for 'pkg/core.py::Child'",
        "",
        "pkg/core.py::Child  [class]  pkg/core.py:18-25",
        "  signature: class Child(Base):",
        "  bases:",
        "    Base  -> pkg/core.py::Base  pkg/core.py:8-15",
        "  subclasses (1):",
        "    app/main.py::Local  app/main.py:18-21",
        "  calls 0 callees; called from 1 places (resolved; see `rag callees` and `rag callers`)",
    ]


def test_symbol_shows_routes_and_dependencies_of_an_endpoint(graph):
    text = format_symbol(graph, "read_items") or ""

    assert '  decorators: @app.get("/items")' in text
    assert "    GET /items  line 24  (endpoint)" in text
    assert (
        "    Depends get_session  [default]  line 25  -> app/deps.py::get_session  app/deps.py:6-7"
        in text
    )
    assert "    Depends missing  [default]  line 25  -> not resolved (unknown)" in text
    assert (
        "    Depends get_session  [alias]  line 25  -> app/deps.py::get_session  app/deps.py:6-7"
        in text
    )


def test_describe_gives_what_the_symbol_text_says_as_data(graph):
    (child,) = find_symbols(graph, "pkg/core.py::Child")
    (endpoint,) = find_symbols(graph, "read_items")

    details = describe(graph, child)
    api = describe(graph, endpoint)

    assert details.symbol == child and details.callee_count == 0 and details.caller_count == 1
    (base,) = details.bases
    assert (base.base, base.link.target, base.link.location) == (
        "Base",
        "pkg/core.py::Base",
        "pkg/core.py:8-15",
    )
    assert [s.label for s in details.subclasses] == ["app/main.py::Local"]
    (route, *_) = api.routes
    assert (route.method, route.path, route.line, route.own) == ("GET", "/items", 24, True)
    missing = next(d for d in api.dependencies if d.target == "missing")
    assert missing.link.target is None and missing.link.resolution == "unknown"
    assert missing.link.text == "-> not resolved (unknown)"
    resolved = next(d for d in api.dependencies if d.target == "get_session")
    assert resolved.link.location == "app/deps.py:6-7" and resolved.kind == "Depends"


def test_a_long_signature_is_cut_when_shown(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    parameters = ", ".join(f"parameter_{n}: int = {n}" for n in range(30))
    (root / "m.py").write_text(f"def long({parameters}):\n    pass\n", encoding="utf-8")
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")
    connection = open_graph(tmp_path / "g.sqlite")

    line = next(
        row for row in (format_symbol(connection, "long") or "").splitlines() if "signature" in row
    )

    assert len(line) == len("  signature: ") + 160 and line.endswith("...")


def test_symbol_marks_a_route_declared_inside_a_test_as_not_the_endpoint(graph):
    text = format_symbol(graph, "test_nested") or ""

    assert "GET /nested  line 16  (declared in it, handler nested)" in text
    assert "Depends dep  [default]  line 17  -> not resolved (local)" in text


def test_an_alias_says_what_it_stands_for_so_equal_names_can_be_told_apart(graph):
    text = format_symbol(graph, "SessionDep") or ""

    assert "2 matches" in text
    assert "    Depends get_session  line 10  -> app/deps.py::get_session  app/deps.py:6-7" in text
    assert (
        "    Depends get_other  line 10  -> app/other_deps.py::get_other  app/other_deps.py:6-7"
        in text
    )


def test_callers_text_separates_resolved_calls_from_candidates(graph):
    text = format_callers(graph, "Base.prepare") or ""

    assert text.splitlines()[:3] == [
        "pkg/core.py::Base.prepare  [method]  pkg/core.py:14-15",
        "  called from 2 places (resolved):",
        "    pkg/core.py::Base.run  [method]  pkg/core.py:11-12  as `self.prepare`",
    ]
    assert "  by name only, 0 (target not resolved: they may or may not be this symbol):" in text


def test_callees_text_is_grouped_by_where_the_calls_lead(graph):
    text = format_callees(graph, "Local.go") or ""

    assert text.splitlines() == [
        "app/main.py::Local.go  [method]  app/main.py:19-21",
        "  calls 3 callees:",
        "  in the repository (2):",
        "    `super().go` -> pkg/core.py::Child.go  pkg/core.py:23-25",
        "    `make` -> pkg/core.py::make  pkg/core.py:28-29",
        "  builtins (1):",
        "    `super`",
    ]


def test_unresolved_callees_show_their_reason(graph):
    text = format_callees(graph, "read_other") or ""

    assert "  not resolved (1):" in text
    assert "    `session.close`  (instance)" in text


def test_a_limit_shortens_a_long_list(graph):
    # shout is called by loud (Base.prepare) and by whisper: two lines, one is cut.
    cut = format_callers(graph, "shout", limit=1) or ""
    whole = format_callers(graph, "shout", limit=0) or ""

    assert "    ... 1 more (--limit 0 shows all)" in cut
    assert cut.count("as `") == 1
    assert "more" not in whole and whole.count("as `") == 2
    many = format_callees(graph, "app/main.py::Local.go", limit=1) or ""
    assert "    ... 1 more (--limit 0 shows all)" in many


def test_nothing_matches_gives_none(graph):
    assert format_symbol(graph, "no_such_thing") is None
    assert format_callers(graph, "no_such_thing") is None
    assert format_callees(graph, "no_such_thing") is None


# --- the commands -----------------------------------------------------------------


def test_graph_build_writes_the_database_and_reports_the_rows(tmp_path):
    root = write_repo(tmp_path / "repo")
    target = tmp_path / "out" / "graph.sqlite"

    result = runner.invoke(app, ["graph-build", "--db", str(target)], env={"REPO_PATH": str(root)})

    assert result.exit_code == 0
    assert target.is_file()
    lines = result.output.splitlines()
    assert lines[0].startswith("Graph written to ") and lines[0].endswith("graph.sqlite")
    assert "  files: 8" in lines and "  inherits: 2" in lines and "  routes: 3" in lines
    assert lines[-1].startswith("Build time: ")


def test_graph_build_fails_for_a_missing_directory(tmp_path):
    result = runner.invoke(app, ["graph-build"], env={"REPO_PATH": str(tmp_path / "nope")})

    assert result.exit_code == 2 and "is not a directory" in result.output


def test_the_graph_database_comes_from_the_setting_by_default(tmp_path, monkeypatch):
    root = write_repo(tmp_path / "repo")
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "configured.sqlite"))

    built = runner.invoke(app, ["graph-build"], env={"REPO_PATH": str(root)})
    asked = runner.invoke(app, ["symbol", "Base"])

    assert built.exit_code == 0 and (tmp_path / "configured.sqlite").is_file()
    assert asked.exit_code == 0 and "pkg/core.py::Base" in asked.output


@pytest.mark.parametrize("command", ["symbol", "callers", "callees"])
def test_the_query_commands_print_the_answer(db_path, command):
    result = runner.invoke(app, [command, "Child.prepare", "--db", str(db_path)])

    assert result.exit_code == 0
    assert result.output.startswith("pkg/core.py::Child.prepare") or "1 match" in result.output


@pytest.mark.parametrize("command", ["symbol", "callers", "callees"])
def test_a_name_without_a_symbol_exits_with_one(db_path, command):
    result = runner.invoke(app, [command, "no_such_thing", "--db", str(db_path)])

    assert result.exit_code == 1
    assert "No symbol matches 'no_such_thing'." in result.output


@pytest.mark.parametrize("command", ["symbol", "callers", "callees"])
def test_a_missing_graph_tells_how_to_build_it(tmp_path, command):
    result = runner.invoke(app, [command, "x", "--db", str(tmp_path / "none.sqlite")])

    assert result.exit_code == 2
    assert "no graph at" in result.output and "rag graph-build" in result.output


def test_a_database_of_another_version_is_refused(tmp_path):
    other = tmp_path / "old.sqlite"
    connection = sqlite3.connect(other)
    connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute("INSERT INTO meta VALUES ('schema_version', '0')")
    connection.commit()
    connection.close()

    result = runner.invoke(app, ["symbol", "x", "--db", str(other)])

    assert result.exit_code == 2 and "schema version 0" in result.output


def test_limit_is_an_option_of_the_query_commands(db_path):
    result = runner.invoke(app, ["callees", "Local.go", "--db", str(db_path), "--limit", "1"])

    assert result.exit_code == 0 and "1 more" in result.output
