import sqlite3

import pytest

from coderag.adapters.python.modules import ModuleMap, absolute_module, is_stdlib, module_name
from coderag.graph.schema import (
    RESOLUTIONS,
    SCHEMA_VERSION,
    SchemaVersionError,
    create,
    open_graph,
)

# --- the schema -------------------------------------------------------------------------------


def tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {name for (name,) in rows}


def test_create_makes_every_table(tmp_path):
    connection = create(tmp_path / "graph.sqlite", source="abc123")

    assert tables(connection) == {
        "meta",
        "files",
        "readers",
        "config_files",
        "held_in",
        "named_files",
        "name_calls",
        "api_calls",
        "mounts",
        "ui_units",
        "ui_routes",
        "call_candidates",
        "endpoints",
        "bindings",
        "data_access",
        "fact_candidates",
        "api_call_candidates",
        "proxies",
        "api_links",
        "api_link_endpoints",
        "symbols",
        "imports",
        "calls",
        "inherits",
        "routes",
        "depends",
    }
    meta = dict(connection.execute("SELECT key, value FROM meta"))
    assert meta == {"schema_version": str(SCHEMA_VERSION), "source": "abc123"}


def test_create_replaces_a_database_that_is_there_and_makes_missing_folders(tmp_path):
    path = tmp_path / "nested" / "graph.sqlite"
    first = create(path)
    first.execute("INSERT INTO files VALUES (1, 'a.py', 'a', 0, 1, 1, 'x', 0)")
    first.commit()
    first.close()

    second = create(path)

    assert second.execute("SELECT COUNT(*) FROM files").fetchone() == (0,)


@pytest.fixture
def connection(tmp_path):
    connection = create(tmp_path / "graph.sqlite")
    connection.execute("INSERT INTO files VALUES (1, 'a.py', 'a', 0, 10, 1, 'x', 0)")
    connection.execute(
        "INSERT INTO symbols (id, file_id, qualname, name, kind, start_line, end_line) "
        "VALUES (1, 1, 'f', 'f', 'function', 1, 2)"
    )
    return connection


def test_foreign_keys_are_enforced(connection):
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO calls (caller_id, callee, resolution) VALUES (99, 'g', 'unknown')"
        )


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO calls (caller_id, callee, resolution) VALUES (1, 'g', 'guess')",
        "INSERT INTO symbols (file_id, qualname, name, kind, start_line, end_line) "
        "VALUES (1, 'v', 'v', 'variable', 1, 1)",
        "INSERT INTO files VALUES (2, 'b.py', 'b', 2, 1, 1, 'x', 0)",
        "INSERT INTO depends (owner_id, kind, via, line, resolution) "
        "VALUES (1, 'Depends', 'somehow', 1, 'symbol')",
        "INSERT INTO depends (owner_id, kind, via, line, resolution) "
        "VALUES (1, 'Maybe', 'default', 1, 'symbol')",
    ],
)
def test_values_outside_the_vocabulary_are_rejected(connection, statement):
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(statement)


def test_a_call_is_stored_once_per_caller_and_callee(connection):
    insert = "INSERT INTO calls (caller_id, callee, resolution) VALUES (1, 'g', 'unknown')"
    connection.execute(insert)

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert)


def test_every_resolution_is_accepted(connection):
    for number, resolution in enumerate(RESOLUTIONS):
        connection.execute(
            "INSERT INTO calls (caller_id, callee, resolution) VALUES (1, ?, ?)",
            (f"callee{number}", resolution),
        )

    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone() == (len(RESOLUTIONS),)


# --- opening -------------------------------------------------------------------------------------


def test_open_reads_but_does_not_write(tmp_path):
    path = tmp_path / "graph.sqlite"
    create(path).close()

    connection = open_graph(path)

    assert connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    with pytest.raises(sqlite3.OperationalError):
        connection.execute("INSERT INTO meta VALUES ('x', 'y')")


def test_open_refuses_a_missing_file_a_foreign_file_and_another_version(tmp_path):
    with pytest.raises(FileNotFoundError):
        open_graph(tmp_path / "nope.sqlite")

    foreign = tmp_path / "foreign.sqlite"
    other = sqlite3.connect(foreign)
    other.execute("CREATE TABLE something (x)")
    other.commit()
    other.close()
    with pytest.raises(SchemaVersionError, match="not a symbol graph"):
        open_graph(foreign)

    old = tmp_path / "old.sqlite"
    connection = create(old)
    connection.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    connection.commit()
    connection.close()
    with pytest.raises(SchemaVersionError, match="schema version 0"):
        open_graph(old)


def test_open_reads_a_graph_of_the_version_before(tmp_path):
    path = tmp_path / "graph.sqlite"
    connection = create(path)
    connection.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    connection.commit()
    connection.close()
    open_graph(path).close()


# --- module names ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("fastapi/routing.py", "fastapi.routing"),
        ("fastapi/__init__.py", "fastapi"),
        ("fastapi/security/oauth2.py", "fastapi.security.oauth2"),
        ("tests/test_x.py", "tests.test_x"),
        ("main.py", "main"),
        ("__init__.py", ""),
    ],
)
def test_module_name(path, module):
    assert module_name(path) == module


@pytest.mark.parametrize(
    ("path", "module", "level", "expected"),
    [
        ("fastapi/routing.py", "fastapi.params", 0, "fastapi.params"),
        ("fastapi/routing.py", "params", 1, "fastapi.params"),
        ("fastapi/routing.py", "", 1, "fastapi"),
        ("fastapi/security/oauth2.py", "utils", 1, "fastapi.security.utils"),
        ("fastapi/security/oauth2.py", "params", 2, "fastapi.params"),
        ("fastapi/security/__init__.py", "oauth2", 1, "fastapi.security.oauth2"),
        ("fastapi/__init__.py", "routing", 1, "fastapi.routing"),
        ("fastapi/routing.py", "x", 3, None),
        ("main.py", "other", 1, "other"),
        ("main.py", "", 1, ""),
        ("main.py", "x", 2, None),
    ],
)
def test_absolute_module(path, module, level, expected):
    assert absolute_module(path, module, level) == expected


def test_is_stdlib():
    assert is_stdlib("json") and is_stdlib("os.path") and is_stdlib("collections.abc")
    assert not is_stdlib("pydantic") and not is_stdlib("fastapi.routing")


def test_module_map_finds_the_longest_module_prefix():
    modules = ModuleMap(
        ["fastapi/__init__.py", "fastapi/routing.py", "fastapi/security/__init__.py"]
    )

    assert "fastapi.routing" in modules and "fastapi.nope" not in modules
    assert modules.path_of("fastapi") == "fastapi/__init__.py"
    assert modules.path_of("fastapi.security") == "fastapi/security/__init__.py"
    assert modules.longest(["fastapi", "routing", "APIRouter"]) == 2
    assert modules.longest(["fastapi", "security", "oauth2", "X"]) == 2
    assert modules.longest(["pydantic", "BaseModel"]) == 0
