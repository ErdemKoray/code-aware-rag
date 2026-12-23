"""The edges of the symbol graph: calls, inheritance, routes and dependencies."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from graph_repo import write_repo

from coderag.graph.build import build_graph, read_repository
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)
SYMBOL = (
    "COALESCE((SELECT f.path || '::' || s.qualname FROM symbols s JOIN files f ON f.id = s.file_id "
    "WHERE s.id = {column}), NULL)"
)


def build(root: Path, db_path: Path, max_chunk_bytes: int = SIZES[1]) -> sqlite3.Connection:
    build_graph(read_repository(root, SIZES[0], max_chunk_bytes), db_path)
    return open_graph(db_path)


def repo_with(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "repo"
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    return root


def edges(graph: sqlite3.Connection, table: str) -> list[tuple]:
    queries = {
        "calls": (
            f"SELECT {SYMBOL.format(column='caller_id')}, callee, resolution, "
            f"{SYMBOL.format(column='target_id')}, external FROM calls"
        ),
        "inherits": (
            f"SELECT {SYMBOL.format(column='class_id')}, position, base, resolution, "
            f"{SYMBOL.format(column='target_id')}, external FROM inherits"
        ),
        "routes": (
            f"SELECT {SYMBOL.format(column='symbol_id')}, method, path, handler, line, own "
            "FROM routes"
        ),
        "depends": (
            f"SELECT {SYMBOL.format(column='owner_id')}, kind, via, target, line, resolution, "
            f"{SYMBOL.format(column='target_id')}, external FROM depends"
        ),
    }
    return sorted(graph.execute(queries[table]).fetchall(), key=repr)


@pytest.fixture(scope="module")
def graph(tmp_path_factory) -> Iterator[sqlite3.Connection]:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    connection = build(root, tmp_path_factory.mktemp("db") / "graph.sqlite")
    yield connection
    connection.close()


# --- the fixture repository, exactly -----------------------------------------------------------


def test_inheritance(graph):
    assert edges(graph, "inherits") == sorted(
        [
            ("app/main.py::Local", 0, "Child", "symbol", "pkg/core.py::Child", None),
            ("pkg/core.py::Child", 0, "Base", "symbol", "pkg/core.py::Base", None),
        ],
        key=repr,
    )


def test_calls(graph):
    assert edges(graph, "calls") == sorted(
        [
            # module-level code belongs to <module>, an endpoint's body to the endpoint
            ("app/deps.py::<module>", "Depends", "external", None, "fastapi.Depends"),
            ("app/other_deps.py::<module>", "Depends", "external", None, "fastapi.Depends"),
            ("app/main.py::<module>", "FastAPI", "external", None, "fastapi.FastAPI"),
            ("app/deps.py::get_session", "object", "builtin", None, None),
            ("app/other_deps.py::get_other", "object", "builtin", None, None),
            # imports: an aliased module, the standard library, a re-export
            ("app/main.py::local_helper", "h.whisper", "symbol", "pkg/helpers.py::whisper", None),
            ("app/main.py::local_helper", "os.getcwd", "stdlib", None, "os.getcwd"),
            ("app/main.py::Local.go", "make", "symbol", "pkg/core.py::make", None),
            # super() and self through the base classes, across files
            ("app/main.py::Local.go", "super().go", "symbol", "pkg/core.py::Child.go", None),
            ("app/main.py::Local.go", "super", "builtin", None, None),
            (
                "pkg/core.py::Child.prepare",
                "super().prepare",
                "symbol",
                "pkg/core.py::Base.prepare",
                None,
            ),
            ("pkg/core.py::Child.prepare", "super", "builtin", None, None),
            ("pkg/core.py::Child.prepare", "json.dumps", "stdlib", None, "json.dumps"),
            ("pkg/core.py::Child.go", "self.run", "symbol", "pkg/core.py::Base.run", None),
            ("pkg/core.py::Child.go", "len", "builtin", None, None),
            ("pkg/core.py::Base.run", "self.prepare", "symbol", "pkg/core.py::Base.prepare", None),
            ("pkg/core.py::Base.prepare", "loud", "symbol", "pkg/helpers.py::shout", None),
            ("pkg/core.py::make", "Child", "symbol", "pkg/core.py::Child", None),
            ("pkg/helpers.py::whisper", "shout", "symbol", "pkg/helpers.py::shout", None),
            (
                "app/main.py::read_items",
                "local_helper",
                "symbol",
                "app/main.py::local_helper",
                None,
            ),
            # what needs types stays unresolved, with the reason
            ("pkg/helpers.py::shout", "text.upper", "instance", None, None),
            ("app/main.py::read_other", "session.close", "instance", None, None),
            (
                "tests/test_main.py::test_read",
                "read_items",
                "symbol",
                "app/main.py::read_items",
                None,
            ),
            ("tests/test_main.py::test_nested", "FastAPI", "external", None, "fastapi.FastAPI"),
        ],
        key=repr,
    )


def test_routes(graph):
    assert edges(graph, "routes") == sorted(
        [
            ("app/main.py::read_items", "GET", "/items", "read_items", 24, 1),
            ("app/main.py::read_other", "GET", "/other", "read_other", 29, 1),
            # declared inside a test: the owner is the test, the handler is not its own
            ("tests/test_main.py::test_nested", "GET", "/nested", "nested", 16, 0),
        ],
        key=repr,
    )


def test_dependencies(graph):
    assert edges(graph, "depends") == sorted(
        [
            # an alias definition: the dependency sits in the module code of its file
            (
                "app/deps.py::<module>",
                "Depends",
                "annotated",
                "get_session",
                10,
                "symbol",
                "app/deps.py::get_session",
                None,
            ),
            (
                "app/other_deps.py::<module>",
                "Depends",
                "annotated",
                "get_other",
                10,
                "symbol",
                "app/other_deps.py::get_other",
                None,
            ),
            (
                "app/main.py::read_items",
                "Depends",
                "default",
                "get_session",
                25,
                "symbol",
                "app/deps.py::get_session",
                None,
            ),
            ("app/main.py::read_items", "Depends", "default", "missing", 25, "unknown", None, None),
            # the same alias name in two files leads to two different dependencies
            (
                "app/main.py::read_items",
                "Depends",
                "alias",
                "get_session",
                25,
                "symbol",
                "app/deps.py::get_session",
                None,
            ),
            (
                "app/main.py::read_other",
                "Depends",
                "alias",
                "get_other",
                30,
                "symbol",
                "app/other_deps.py::get_other",
                None,
            ),
            (
                "tests/test_main.py::test_nested",
                "Depends",
                "default",
                "dep",
                17,
                "local",
                None,
                None,
            ),
        ],
        key=repr,
    )


def test_every_target_that_is_a_symbol_exists_and_nothing_else_has_one(graph):
    for table in ("calls", "inherits", "depends"):
        rows = graph.execute(f"SELECT resolution, target_id, external FROM {table}").fetchall()
        for resolution, target_id, external in rows:
            assert (target_id is not None) == (resolution == "symbol")
            assert (external is not None) == (resolution in ("stdlib", "external"))


def test_building_twice_gives_the_same_graph(tmp_path):
    root = write_repo(tmp_path / "repo")
    dumps = []
    for number in (1, 2):
        connection = build(root, tmp_path / f"g{number}.sqlite")
        dumps.append(
            {
                table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
                for table in (
                    "files",
                    "symbols",
                    "imports",
                    "calls",
                    "inherits",
                    "routes",
                    "depends",
                )
            }
        )
        connection.close()

    assert dumps[0] == dumps[1]


# --- inheritance in detail ---------------------------------------------------------------


def test_bases_may_be_external_dotted_subscripted_or_no_name_at_all(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "m.py": (
                "import abc\nfrom typing import Generic, TypeVar\n"
                "from pydantic import BaseModel\n\n"
                "T = TypeVar('T')\n\n\n"
                "class Local:\n    pass\n\n\n"
                "class A(BaseModel, abc.ABC, Generic[T], Local, make_base()):\n    pass\n\n\n"
                "class Outer:\n    class Inner(Local):\n        def f(self):\n            pass\n"
            )
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    assert edges(graph, "inherits") == sorted(
        [
            ("m.py::A", 0, "BaseModel", "external", None, "pydantic.BaseModel"),
            ("m.py::A", 1, "abc.ABC", "stdlib", None, "abc.ABC"),
            ("m.py::A", 2, "Generic[T]", "stdlib", None, "typing.Generic"),
            ("m.py::A", 3, "Local", "symbol", "m.py::Local", None),
            ("m.py::A", 4, "make_base()", "expression", None, None),
            ("m.py::Outer.Inner", 0, "Local", "symbol", "m.py::Local", None),
        ],
        key=repr,
    )


def test_a_member_only_an_external_base_can_supply_is_external(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "m.py": (
                "from pydantic import BaseModel\n\n\n"
                "class Model(BaseModel):\n"
                "    def check(self):\n"
                "        self.model_dump()\n"
                "        self.nothing_here.x()\n"
                "        return super().model_validate({})\n\n\n"
                "class Plain:\n"
                "    def check(self):\n"
                "        self.missing()\n"
                "        super().missing()\n"
            )
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    found = {(c, r, e) for c, _, r, _, e in edges(graph, "calls") if c.endswith("check")}
    assert found == {
        ("m.py::Model.check", "external", "pydantic.BaseModel.model_dump"),
        ("m.py::Model.check", "self", None),
        ("m.py::Model.check", "external", "pydantic.BaseModel.model_validate"),
        ("m.py::Model.check", "builtin", None),
        ("m.py::Plain.check", "self", None),
        ("m.py::Plain.check", "super", None),
        ("m.py::Plain.check", "builtin", None),
    }


def test_inheritance_cycles_do_not_loop(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "m.py": (
                "class A(B):\n    pass\n\n\nclass B(A):\n    def use(self):\n        self.nope()\n"
            )
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    assert ("m.py::B.use", "self.nope", "self", None, None) in edges(graph, "calls")


def test_class_level_and_module_level_code_have_their_own_callers(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "m.py": (
                "def field():\n    pass\n\n\n"
                "value = field()\n\n\n"
                "class A:\n    attribute = field()\n\n    def method(self):\n        pass\n"
            )
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    assert edges(graph, "calls") == sorted(
        [
            ("m.py::<module>", "field", "symbol", "m.py::field", None),
            ("m.py::A", "field", "symbol", "m.py::field", None),
        ],
        key=repr,
    )


# --- dependencies in detail --------------------------------------------------------------


def test_dependency_targets_are_resolved_or_say_why_not(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "deps.py": "class Settings:\n    pass\n\n\ndef get_db():\n    pass\n",
            "main.py": (
                "from functools import partial\n"
                "from fastapi import Depends, Security\n"
                "import deps\n"
                "from deps import Settings, get_db\n\n"
                "scheme = Settings()\n\n\n"
                "def endpoint(\n"
                "    a=Depends(get_db),\n"
                "    b=Depends(deps.get_db),\n"
                "    c: Settings = Depends(),\n"
                "    d=Depends(),\n"
                "    e=Depends(partial(get_db)),\n"
                "    f=Security(get_db),\n"
                "    g=Depends(partial),\n"
                "    h=Depends(self_made),\n"
                "    i=Security(scheme),\n"
                "    j=Depends(scheme.method),\n"
                "):\n"
                "    def self_made():\n        pass\n"
            ),
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    found = {(k, t, r, s, x) for _, k, _, t, _, r, s, x in edges(graph, "depends")}
    assert found == {
        ("Depends", "get_db", "symbol", "deps.py::get_db", None),
        ("Depends", "deps.get_db", "symbol", "deps.py::get_db", None),
        ("Depends", "Settings", "symbol", "deps.py::Settings", None),
        ("Depends", None, "none", None, None),
        ("Depends", "partial(get_db)", "expression", None, None),
        ("Security", "get_db", "symbol", "deps.py::get_db", None),
        ("Depends", "partial", "stdlib", None, "functools.partial"),
        ("Depends", "self_made", "local", None, None),
        # an instance made at module level (oauth2_scheme = OAuth2PasswordBearer(...))
        ("Security", "scheme", "variable", None, None),
        ("Depends", "scheme.method", "variable", None, None),
    }


def test_the_parts_of_a_split_endpoint_give_one_row_per_dependency(tmp_path):
    body = "".join(f"    step_{i}()\n" for i in range(40))
    root = repo_with(
        tmp_path,
        {
            "m.py": (
                "from fastapi import Depends\n\n\n"
                "def get_db():\n    pass\n\n\n"
                '@app.get("/big")\n'
                "def big(db=Depends(get_db)):\n" + body
            )
        },
    )

    graph = build(root, tmp_path / "g.sqlite", max_chunk_bytes=120)

    assert graph.execute("SELECT COUNT(*) FROM symbols WHERE name = 'big'").fetchone() == (1,)
    assert len(edges(graph, "depends")) == 1
    assert len(edges(graph, "routes")) == 1


def test_an_alias_used_through_a_chain_of_imports_is_still_found_by_import(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "a.py": (
                "from typing import Annotated\nfrom fastapi import Depends\n\n\n"
                "def get_a():\n    pass\n\n\n"
                "SessionDep = Annotated[object, Depends(get_a)]\n"
            ),
            "b.py": (
                "from typing import Annotated\nfrom fastapi import Depends\n\n\n"
                "def get_b():\n    pass\n\n\n"
                "SessionDep = Annotated[object, Depends(get_b)]\n"
            ),
            "reexport.py": "from a import SessionDep\n",
            "use.py": (
                "from reexport import SessionDep\n\n\n"
                "def endpoint(session: SessionDep, other: list[SessionDep]):\n    pass\n"
            ),
            "plain.py": "def endpoint(session: SessionDep):\n    pass\n",
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    aliased = [row for row in edges(graph, "depends") if row[2] == "alias"]
    assert [(o, t, r, s) for o, _, _, t, _, r, s, _ in aliased] == [
        ("use.py::endpoint", "get_a", "symbol", "a.py::get_a")
    ]
    # Both parameters (the plain one and the one inside list[...]) are on line 4.
    assert {row[4] for row in aliased} == {4}


def test_a_syntax_error_does_not_stop_the_graph(tmp_path):
    root = repo_with(
        tmp_path,
        {
            "ok.py": "def f():\n    return g()\n\n\ndef g():\n    pass\n",
            "bad.py": "def f(:\n  pass\n",
        },
    )

    graph = build(root, tmp_path / "g.sqlite")

    assert ("ok.py::f", "g", "symbol", "ok.py::g", None) in edges(graph, "calls")
    assert graph.execute("SELECT has_error FROM files WHERE path = 'bad.py'").fetchone() == (1,)
