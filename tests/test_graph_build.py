import hashlib
import json
import sqlite3
from collections.abc import Iterator

import pytest
from graph_repo import FILES, write_repo

from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)


@pytest.fixture(scope="module")
def graph(tmp_path_factory) -> Iterator[sqlite3.Connection]:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    db_path = tmp_path_factory.mktemp("db") / "graph.sqlite"
    build_graph(read_repository(root, *SIZES), db_path, source="fixture")
    connection = open_graph(db_path)
    yield connection
    connection.close()


def rows(graph: sqlite3.Connection, sql: str) -> list[tuple]:
    return graph.execute(sql).fetchall()


# --- files ---------------------------------------------------------------------------------------


def test_every_file_is_a_row_with_its_module_and_a_hash(graph):
    files = rows(graph, "SELECT path, module, is_test, size_bytes, sha256 FROM files ORDER BY path")

    assert [f[:3] for f in files] == [
        ("app/__init__.py", "app", 0),
        ("app/deps.py", "app.deps", 0),
        ("app/main.py", "app.main", 0),
        ("app/other_deps.py", "app.other_deps", 0),
        ("pkg/__init__.py", "pkg", 0),
        ("pkg/core.py", "pkg.core", 0),
        ("pkg/helpers.py", "pkg.helpers", 0),
        ("tests/test_main.py", "tests.test_main", 1),
    ]
    text = FILES["pkg/helpers.py"].encode()
    helpers = next(f for f in files if f[0] == "pkg/helpers.py")
    assert helpers[3:] == (len(text), hashlib.sha256(text).hexdigest())


def test_line_count_and_error_flag(graph):
    row = rows(graph, "SELECT line_count, has_error FROM files WHERE path = 'pkg/helpers.py'")

    assert row == [(FILES["pkg/helpers.py"].count("\n") + 1, 0)]


def test_meta_says_what_the_graph_was_built_from(graph):
    assert dict(rows(graph, "SELECT key, value FROM meta"))["source"] == "fixture"


# --- symbols ---------------------------------------------------------------------------------


def symbols_of(graph, path: str) -> list[tuple]:
    return rows(
        graph,
        "SELECT qualname, kind, start_line, end_line FROM symbols "
        f"JOIN files ON files.id = symbols.file_id WHERE path = '{path}' ORDER BY symbols.id",
    )


def test_a_file_has_a_module_symbol_and_one_symbol_per_definition(graph):
    assert symbols_of(graph, "pkg/core.py") == [
        ("<module>", "module", 1, 30),
        ("Base", "class", 8, 15),
        ("Base.run", "method", 11, 12),
        ("Base.prepare", "method", 14, 15),
        ("Child", "class", 18, 25),
        ("Child.prepare", "method", 19, 21),
        ("Child.go", "method", 23, 25),
        ("make", "function", 28, 29),
    ]


def test_class_lines_cover_the_whole_class(graph):
    spans = {q: (s, e) for q, _, s, e in symbols_of(graph, "pkg/core.py")}
    lines = FILES["pkg/core.py"].split("\n")

    first, last = spans["Child"]
    assert lines[first - 1] == "class Child(Base):"
    assert lines[last - 1] == "        return len([])"
    first, last = spans["Child.prepare"]
    assert (lines[first - 1], lines[last - 1]) == (
        "    def prepare(self):",
        "        return json.dumps({})",
    )
    first, last = spans["make"]
    assert (lines[first - 1], lines[last - 1]) == ("def make():", "    return Child()")


def test_a_decorated_function_starts_at_its_decorator(graph):
    spans = {q: (s, e) for q, _, s, e in symbols_of(graph, "app/main.py")}
    lines = FILES["app/main.py"].split("\n")

    first, last = spans["read_items"]
    assert lines[first - 1] == '@app.get("/items")'
    assert lines[last - 1] == "    return local_helper()"


def test_an_empty_file_has_only_its_module_symbol(graph):
    assert symbols_of(graph, "app/__init__.py") == [("<module>", "module", 1, 1)]


def test_signature_docstring_decorators_and_chunk_are_kept(graph):
    row = rows(
        graph,
        "SELECT signature, docstring, decorators, chunk_id FROM symbols WHERE qualname = 'Base'",
    )[0]

    assert row[0] == "class Base:" and row[1] == "The base."
    assert json.loads(row[2]) == [] and row[3]
    module = rows(
        graph, "SELECT docstring FROM symbols WHERE kind = 'module' AND docstring IS NOT NULL"
    )
    assert module == [("Core classes.",)]
    decorators = rows(graph, "SELECT decorators FROM symbols WHERE qualname = 'read_items'")
    assert json.loads(decorators[0][0]) == ['app.get("/items")']


def test_names_are_the_last_part_of_the_qualified_name(graph):
    assert rows(graph, "SELECT name FROM symbols WHERE qualname = 'Child.prepare'") == [
        ("prepare",)
    ]


def test_definitions_inside_a_condition_are_conditional_symbols(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "try:\n    import fast\nexcept ImportError:\n    class Fallback:\n        pass\n\n"
        "class Real:\n    if True:\n        def maybe(self):\n            pass\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "g.sqlite"
    build_graph(read_repository(root, *SIZES), db_path)

    found = (
        open_graph(db_path)
        .execute("SELECT qualname, kind, start_line, end_line FROM symbols ORDER BY id")
        .fetchall()
    )

    assert ("Fallback", "conditional", 4, 5) in found
    assert ("Real.maybe", "conditional", 9, 10) in found
    assert [q for q, k, *_ in found if k == "class"] == ["Real"]


def test_build_returns_the_rows_per_table(tmp_path):
    root = write_repo(tmp_path / "repo")

    counts = build_graph(read_repository(root, *SIZES), tmp_path / "g.sqlite")

    assert counts["files"] == 8
    assert counts["symbols"] == len(rows_of_symbols(tmp_path / "g.sqlite"))


def rows_of_symbols(db_path):
    return open_graph(db_path).execute("SELECT id FROM symbols").fetchall()


def test_a_file_with_syntax_errors_is_flagged_and_still_gets_symbols(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "broken.py").write_text("def f(:\n    pass\n\ndef g():\n    pass\n", encoding="utf-8")
    db_path = tmp_path / "g.sqlite"

    build_graph(read_repository(root, *SIZES), db_path)

    graph = open_graph(db_path)
    assert graph.execute("SELECT has_error FROM files").fetchone() == (1,)
    assert ("g",) in graph.execute("SELECT qualname FROM symbols").fetchall()
