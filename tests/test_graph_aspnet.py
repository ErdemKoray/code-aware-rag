"""What the adapter of C# adds to the graph (S29), and which of it a context follows."""

import json
import sqlite3

import pytest
from graph_repo import write_repo
from test_adapter_csharp import FILES

from coderag.adapters import registry
from coderag.graph.build import build_graph, read_repository
from coderag.graph.query import find_symbols
from coderag.graph.related import LINKS, related_symbols, symbol_of_chunk
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)
NEW = ("call_candidates", "endpoints", "bindings", "data_access", "fact_candidates")
PROJECT = {"Shop.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"></Project>\n'}


def build(root, db):
    build_graph(read_repository(root, *SIZES, "all"), db)
    return open_graph(db)


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shop")
    for path, text in {**FILES, **PROJECT}.items():
        (folder / path).write_text(text, encoding="utf-8", newline="\n")
    return folder


@pytest.fixture(scope="module")
def graph(root, tmp_path_factory):
    connection = build(root, tmp_path_factory.mktemp("db") / "g.sqlite")
    yield connection
    connection.close()


def near(graph, label, links, relation="callee"):
    (symbol,) = find_symbols(graph, label)
    found = related_symbols(graph, symbol, (relation,), links)[relation]
    return [item.symbol.qualname for item in found if item.chunk_id is not None]


def test_the_facts_of_the_back_end_are_in_the_graph(graph):
    endpoints = graph.execute(
        "SELECT e.method, e.template, e.handler, s.qualname, e.prefix_complete FROM endpoints e"
        " LEFT JOIN symbols s ON s.id = e.handler_id ORDER BY e.template, e.method"
    ).fetchall()
    assert endpoints == [
        ("GET", "/api/Users", "List", "UsersController.List", 1),
        ("POST", "/api/Users/{}", "Create", "UsersController.Create", 1),
        ("DELETE", "/api/orders/{}", "lambda", None, 1),
        ("GET", "/api/orders/{}", "GetOrder", "OrderEndpoints.GetOrder", 1),
        ("GET", "/health", "lambda", None, 1),
    ]
    bindings = graph.execute(
        "SELECT key, provider, provider_id IS NOT NULL, lifetime, open FROM bindings"
        " ORDER BY start_line"
    ).fetchall()
    assert bindings == [
        ("ShopContext", "ShopContext", 1, "scoped", None),
        ("IRepository<>", "Repository<>", 1, "scoped", None),
        ("IUserService", "UserService", 1, "scoped", None),
        ("IClock", None, 0, "singleton", "factory"),
    ]
    called = graph.execute(
        "SELECT s.qualname, d.operation, e.qualname, d.derived_from FROM data_access d"
        " JOIN symbols s ON s.id = d.symbol_id JOIN symbols e ON e.id = d.entity_id"
        " WHERE d.via = 'call' ORDER BY d.start_line"
    ).fetchall()
    assert [row[:3] for row in called] == [
        ("UserService.CreateAsync", "write", "User"),
        ("UserService.AllAsync", "read", "User"),
    ]
    assert all(json.loads(row[3]) for row in called)
    candidates = graph.execute(
        "SELECT DISTINCT e.qualname FROM fact_candidates c JOIN symbols e ON e.id = c.target_id"
    ).fetchall()
    assert candidates == [("User",)]
    assert graph.execute("SELECT COUNT(*) FROM routes").fetchone() == (5,)
    assert graph.execute("SELECT path FROM config_files").fetchall() == [("Shop.csproj",)]


def test_the_classes_behind_an_interface_follow_it(graph):
    create = "Api.cs::UsersController.Create"
    assert near(graph, create, "resolved") == [
        "IUserService.CreateAsync",
        "UserService.CreateAsync",
    ]
    service = "Services.cs::UserService.CreateAsync"
    assert near(graph, service, "resolved", "caller") == ["UsersController.Create"]
    assert near(graph, service, "names", "caller") == []


def test_names_follows_what_was_followed_before_there_was_an_adapter(
    root, graph, tmp_path, monkeypatch
):
    monkeypatch.setattr(registry, "ADAPTERS", registry.CORE)
    layers = ((registry.Layer.ADAPTER, registry.CORE), *registry._LAYERS[1:])
    monkeypatch.setattr(registry, "_LAYERS", layers)
    before = build(root, tmp_path / "before.sqlite")

    def around(connection, chunk, path, name):
        symbol = symbol_of_chunk(connection, chunk, path, name)
        assert symbol is not None
        return {
            relation: [(item.symbol.label, item.chunk_id) for item in found]
            for relation, found in related_symbols(connection, symbol, links="names").items()
        }

    chunks = before.execute(
        "SELECT s.chunk_id, f.path, s.qualname FROM symbols s JOIN files f ON f.id = s.file_id"
        " WHERE s.chunk_id IS NOT NULL"
    ).fetchall()
    found = [around(before, *chunk) for chunk in chunks]
    assert len(chunks) > 10 and any(any(one.values()) for one in found)
    assert found == [around(graph, *chunk) for chunk in chunks]
    before.close()


def test_a_repository_of_python_has_only_the_whole_paths_of_its_routes_there(tmp_path):
    root = write_repo(tmp_path / "repo")
    build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")
    connection = open_graph(tmp_path / "g.sqlite")
    for table in NEW:
        rows = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        assert bool(rows) == (table == "endpoints"), table
    written = connection.execute("SELECT method, path FROM routes").fetchall()
    whole = connection.execute("SELECT method, path, prefix_complete FROM endpoints").fetchall()
    connection.close()
    assert sorted(whole) == sorted((*route, 1) for route in written)


def test_a_graph_of_version_3_can_still_be_read(root, tmp_path):
    build(root, tmp_path / "g.sqlite").close()
    old = sqlite3.connect(tmp_path / "g.sqlite")
    for table in NEW:
        old.execute(f"DROP TABLE {table}")
    old.execute("UPDATE meta SET value = '3' WHERE key = 'schema_version'")
    old.commit()
    old.close()
    connection = open_graph(tmp_path / "g.sqlite")
    for links in LINKS:
        assert isinstance(near(connection, "Api.cs::UsersController.Create", links), list)
    connection.close()
