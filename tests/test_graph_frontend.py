"""What the adapter of TypeScript adds to the graph (S28), and which of it a context follows."""

import json
import sqlite3
from pathlib import Path

import pytest
from graph_repo import write_repo
from test_adapter_typescript import SAMPLE

from coderag.adapters import registry
from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.graph.build import build_graph, read_repository
from coderag.graph.query import find_symbols
from coderag.graph.related import LINKS, related_symbols, symbol_of_chunk
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)
NEW = ("api_calls", "held_in", "mounts", "name_calls", "named_files", "ui_routes", "ui_units")
CONFIG = {
    "web/package.json": '{"name": "web", "dependencies": {"next": "15"}}',
    "web/tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
    "web/src/app/users/[id]/page.tsx": 'import UserList from "@/pages/UserList";\n'
    "export default function Page() {\n  return <UserList />;\n}\n",
    "server/main.py": "def main():\n    return helper()\n\n\ndef helper():\n    return 1\n",
    "tools/run.go": "package main\n\nfunc main() {\n\thelp()\n}\n\nfunc help() {\n}\n",
}


def write(root: Path) -> Path:
    for path, text in {**SAMPLE, **CONFIG}.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
    return root


def build(root: Path, db: Path) -> sqlite3.Connection:
    build_graph(read_repository(root, *SIZES, "all"), db)
    return open_graph(db)


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    return write(tmp_path_factory.mktemp("shop"))


@pytest.fixture(scope="module")
def graph(root, tmp_path_factory):
    connection = build(root, tmp_path_factory.mktemp("db") / "g.sqlite")
    yield connection
    connection.close()


def one(graph, label):
    (symbol,) = find_symbols(graph, label)
    return symbol


def callees(graph, label, links):
    found = related_symbols(graph, one(graph, label), ("callee",), links)["callee"]
    return [(item.symbol.qualname, item.chunk_id is not None) for item in found]


# --- the tables -----------------------------------------------------------------------------------


def test_the_facts_of_the_front_end_are_in_the_graph(graph):
    calls = graph.execute(
        "SELECT f.path || '::' || s.qualname, a.method, a.path, a.host, b.qualname, a.derived_from"
        " FROM api_calls a JOIN symbols s ON s.id = a.symbol_id JOIN files f ON f.id = s.file_id"
        " LEFT JOIN symbols b ON b.id = a.base_id"
        " WHERE a.final = 1 AND a.template = '/api/users/{}' ORDER BY a.method"
    ).fetchall()
    host = "http://localhost:5000"
    assert [row[:5] for row in calls] == [
        ("web/src/api/users.ts::users.one", "GET", "/api/users/{id}", host, "request"),
        ("web/src/api/users.ts::users.save", "PUT", "/api/users/{id}", host, "request"),
    ]
    ids = {row[0] for row in graph.execute("SELECT id FROM api_calls WHERE open = 'parameter'")}
    assert all(ids & set(json.loads(row[5])) for row in calls)

    assert graph.execute("SELECT target, prefix FROM mounts WHERE target_id > 0").fetchall()
    routes = graph.execute(
        "SELECT r.framework, r.path, r.template, s.qualname FROM ui_routes r"
        " LEFT JOIN symbols s ON s.id = r.component_id ORDER BY r.framework, r.path"
    ).fetchall()
    assert routes == [
        ("next", "/UserList", "/UserList", "UserList"),  # a file under src/pages is a page of Next
        ("next", "/users/{id}", "/users/{}", "Page"),
        ("react-router", "/users", "/users", "UserList"),
        ("react-router", "/users/{id}", "/users/{}", None),  # its component is not in the sample
    ]
    units = dict(graph.execute("SELECT name, role FROM ui_units").fetchall())
    assert units["useUsers"] == "hook" and units["UserList"] == "component"


def test_a_call_that_is_not_resolved_is_in_the_graph_too(graph):
    query = "SELECT open, path FROM api_calls WHERE path IS NULL AND final = 1"
    assert graph.execute(query).fetchall() == [("parameter", None)]


def test_nothing_new_is_said_of_a_repository_of_python(tmp_path):
    root = write_repo(tmp_path / "repo")
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")
    connection = open_graph(tmp_path / "g.sqlite")
    for table in (*NEW, "config_files"):
        assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    connection.close()


# --- which calls are followed ---------------------------------------------------------------------


def test_names_follows_what_was_followed_before_there_was_an_adapter(
    root, graph, tmp_path, monkeypatch
):
    monkeypatch.setattr(registry, "ADAPTERS", registry.CORE)
    layers = ((registry.Layer.ADAPTER, registry.CORE), *registry._LAYERS[1:])
    monkeypatch.setattr(registry, "_LAYERS", layers)
    before = build(root, tmp_path / "before.sqlite")

    def near(connection, chunk, path, name):
        symbol = symbol_of_chunk(connection, chunk, path, name)
        if symbol is None:
            return None
        return {
            relation: [(item.symbol.label, item.chunk_id) for item in found]
            for relation, found in related_symbols(connection, symbol, links="names").items()
        }

    assert before.execute("SELECT COUNT(*) FROM named_files").fetchone() == (0,)
    chunks = before.execute(
        "SELECT s.chunk_id, f.path, s.qualname FROM symbols s JOIN files f ON f.id = s.file_id"
        " WHERE s.chunk_id IS NOT NULL"
    ).fetchall()
    assert len(chunks) > 10
    found = [near(before, *chunk) for chunk in chunks]
    assert found == [near(graph, *chunk) for chunk in chunks]
    assert any(any(one.values()) for one in found if one)
    # a later part of a unit is found by its name, and a function of an object by neither
    assert near(graph, "none", "web/src/api/users.ts", "users.one") is None
    before.close()


def test_the_other_settings_follow_what_the_adapter_resolved(graph):
    page = "web/src/pages/UserList.tsx::UserList"

    assert callees(graph, page, "names") == [("useUsers", True), ("Row", True)]
    assert callees(graph, page, "resolved") == [
        ("useUsers", True),
        ("users.list", True),  # a function of an object: with the chunk it stands in
        ("Row", True),
        ("users.save", True),
    ]
    assert callees(graph, page, "requests") == [
        ("users.list", True),
        ("users.save", True),
        ("useUsers", True),  # a hook that sends nothing itself
        ("Row", True),
    ]


def test_other_languages_do_not_notice_the_setting(graph):
    for label in ("server/main.py::main", "tools/run.go::main"):
        found = [callees(graph, label, links) for links in LINKS]
        assert found[0] and found == [found[0]] * 3


def test_a_graph_from_before_can_still_be_read(root, tmp_path):
    build(root, tmp_path / "g.sqlite").close()
    old = sqlite3.connect(tmp_path / "g.sqlite")
    for table in (*NEW, "config_files"):
        old.execute(f"DROP TABLE {table}")
    old.execute("UPDATE meta SET value = '2' WHERE key = 'schema_version'")
    old.commit()
    old.close()
    connection = open_graph(tmp_path / "g.sqlite")
    for links in LINKS:
        assert callees(connection, "server/main.py::main", links) == [("helper", True)]
    connection.close()


def test_the_setting_reaches_the_context(monkeypatch):
    for links in LINKS:
        monkeypatch.setenv("CONTEXT_LINKS", links)
        assert ContextParams.from_settings(Settings(_env_file=None)).expand.links == links
    with pytest.raises(ValueError, match="unknown links"):
        ExpandParams(links="guessed")  # type: ignore[arg-type]
