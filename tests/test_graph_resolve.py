import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from graph_repo import write_repo

from coderag.adapters.python.link import PythonLinker
from coderag.adapters.python.resolve import Resolver, Target
from coderag.adapters.registry import PYTHON
from coderag.graph.build import GraphBuilder, read_repository
from coderag.graph.schema import create

SIZES = (500_000, 4_000)


@dataclass(frozen=True)
class Built:
    db: sqlite3.Connection
    resolver: Resolver


def make_builder(root: Path, db_path: Path) -> Built:
    files = read_repository(root, *SIZES)
    builder = GraphBuilder(create(db_path), files)
    builder.build()
    linker = PythonLinker([file.reading for file in files], PYTHON.name)
    return Built(builder.db, linker.resolver)


@pytest.fixture(scope="module")
def builder(tmp_path_factory) -> Iterator[Built]:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    built = make_builder(root, tmp_path_factory.mktemp("db") / "graph.sqlite")
    yield built
    built.db.close()


def where(target: Target) -> tuple[str, str | None]:
    """A target as (resolution, "path::qualname" for a symbol or the external name)."""
    if target.symbol is not None:
        return target.resolution, f"{target.symbol.path}::{target.symbol.qualname}"
    return target.resolution, target.external


def resolve(builder: Built, path: str, name: str, scope: str | None = None):
    return where(builder.resolver.resolve(path, scope, name))


# --- the imports table -------------------------------------------------------------------------


def imports_of(builder: Built, path: str) -> list[tuple]:
    return builder.db.execute(
        "SELECT i.name, i.module, i.imported, i.level, i.scope, t.path FROM imports i "
        "JOIN files f ON f.id = i.file_id LEFT JOIN files t ON t.id = i.target_file_id "
        "WHERE f.path = ? ORDER BY i.line, i.name",
        (path,),
    ).fetchall()


def test_every_import_of_a_file_is_a_row_with_the_file_it_brings_in(builder):
    assert imports_of(builder, "app/main.py") == [
        ("os", "os", None, 0, None, None),
        ("h", "pkg.helpers", None, 0, None, "pkg/helpers.py"),
        ("Depends", "fastapi", "Depends", 0, None, None),
        ("FastAPI", "fastapi", "FastAPI", 0, None, None),
        ("make", "pkg", "make", 0, None, "pkg/__init__.py"),
        ("Child", "pkg.core", "Child", 0, None, "pkg/core.py"),
        ("other_deps", "app", "other_deps", 1, None, "app/other_deps.py"),
        ("SessionDep", "app.deps", "SessionDep", 1, None, "app/deps.py"),
        ("get_session", "app.deps", "get_session", 1, None, "app/deps.py"),
    ]


def test_relative_imports_are_stored_as_absolute_modules(builder):
    assert imports_of(builder, "pkg/__init__.py") == [
        ("Base", "pkg.core", "Base", 1, None, "pkg/core.py"),
        ("make", "pkg.core", "make", 1, None, "pkg/core.py"),
        ("helpers", "pkg", "helpers", 1, None, "pkg/helpers.py"),
    ]
    assert imports_of(builder, "pkg/core.py")[1] == (
        "loud",
        "pkg.helpers",
        "shout",
        1,
        None,
        "pkg/helpers.py",
    )


def test_a_file_without_imports_has_no_rows(builder):
    assert imports_of(builder, "pkg/helpers.py") == []
    assert imports_of(builder, "app/__init__.py") == []


def test_an_import_inside_a_function_has_the_function_as_its_scope(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "import top\n\n\ndef f():\n    import inner\n\n\nclass A:\n    def g(self):\n        "
        "import deep\n\n\nif True:\n    import maybe\n",
        encoding="utf-8",
    )

    found = make_builder(root, tmp_path / "g.sqlite")

    assert [(r[0], r[4]) for r in imports_of(found, "m.py")] == [
        ("top", None),
        ("inner", "f"),
        ("deep", "A.g"),
        ("maybe", None),
    ]


def test_star_future_and_climbing_imports(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "from __future__ import annotations\nfrom x import *\nfrom ... import far\n",
        encoding="utf-8",
    )

    found = make_builder(root, tmp_path / "g.sqlite")

    # No row for the star or the future import; the climbing import keeps its written form.
    assert imports_of(found, "m.py") == [("far", "...", "far", 3, None, None)]


# --- aliases as symbols ------------------------------------------------------------------


def test_an_alias_of_dependencies_is_a_symbol_in_each_file_that_defines_it(builder):
    rows = builder.db.execute(
        "SELECT f.path, s.start_line, s.end_line FROM symbols s JOIN files f ON f.id = s.file_id "
        "WHERE s.kind = 'alias' ORDER BY f.path"
    ).fetchall()

    assert rows == [("app/deps.py", 10, 10), ("app/other_deps.py", 10, 10)]


def test_an_annotated_name_without_a_dependency_is_no_alias(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "Plain = Annotated[int, Query()]\nAlso: TypeAlias = Annotated[int, Depends(f)]\n"
        "type Third = Annotated[int, Security(g)]\n",
        encoding="utf-8",
    )

    found = make_builder(root, tmp_path / "g.sqlite")

    kinds = found.db.execute(
        "SELECT qualname FROM symbols WHERE kind = 'alias' ORDER BY id"
    ).fetchall()
    assert kinds == [("Also",), ("Third",)]


# --- resolving names ---------------------------------------------------------------------


def test_a_definition_of_the_same_file(builder):
    assert resolve(builder, "pkg/helpers.py", "shout") == ("symbol", "pkg/helpers.py::shout")
    assert resolve(builder, "app/main.py", "local_helper") == (
        "symbol",
        "app/main.py::local_helper",
    )
    assert resolve(builder, "pkg/core.py", "Base.run") == ("symbol", "pkg/core.py::Base.run")


def test_a_name_imported_from_a_module_of_the_repository(builder):
    assert resolve(builder, "app/main.py", "Child") == ("symbol", "pkg/core.py::Child")
    assert resolve(builder, "app/main.py", "get_session") == ("symbol", "app/deps.py::get_session")


def test_a_re_export_is_followed_to_its_definition(builder):
    # app.main: from pkg import make; pkg/__init__: from .core import make
    assert resolve(builder, "app/main.py", "make") == ("symbol", "pkg/core.py::make")


def test_a_module_imported_with_an_alias_and_its_members(builder):
    assert resolve(builder, "app/main.py", "h.whisper") == ("symbol", "pkg/helpers.py::whisper")


def test_a_submodule_imported_from_its_package(builder):
    assert resolve(builder, "pkg/__init__.py", "helpers.shout") == (
        "symbol",
        "pkg/helpers.py::shout",
    )
    assert resolve(builder, "app/main.py", "other_deps.get_other") == (
        "symbol",
        "app/other_deps.py::get_other",
    )


def test_the_same_alias_name_in_two_files_is_told_apart_by_the_import(builder):
    assert resolve(builder, "app/main.py", "SessionDep") == ("symbol", "app/deps.py::SessionDep")
    assert resolve(builder, "app/main.py", "other_deps.SessionDep") == (
        "symbol",
        "app/other_deps.py::SessionDep",
    )


def test_the_standard_library_other_libraries_and_builtins(builder):
    assert resolve(builder, "app/main.py", "os.getcwd") == ("stdlib", "os.getcwd")
    assert resolve(builder, "app/main.py", "Depends") == ("external", "fastapi.Depends")
    assert resolve(builder, "app/main.py", "FastAPI") == ("external", "fastapi.FastAPI")
    assert resolve(builder, "app/main.py", "len") == ("builtin", None)


def test_names_that_lead_nowhere(builder):
    assert resolve(builder, "app/main.py", "missing") == ("unknown", None)
    # Defined in pkg.core, but not a member of the class: not found.
    assert resolve(builder, "app/main.py", "Child.nothing") == ("import", None)
    # A module used as a value.
    assert resolve(builder, "app/main.py", "other_deps") == ("import", None)


def test_there_is_no_lookup_by_bare_name_across_the_repository(builder):
    # `shout` exists in pkg/helpers.py, but app/main.py does not import it.
    assert resolve(builder, "app/main.py", "shout") == ("unknown", None)
    # Both app.deps and app.other_deps define SessionDep, pkg.core defines neither.
    assert resolve(builder, "pkg/core.py", "SessionDep") == ("unknown", None)


def test_an_import_inside_a_function_is_visible_only_there(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "def f():\n    import json\n\n\ndef g():\n    pass\n", encoding="utf-8"
    )
    found = make_builder(root, tmp_path / "g.sqlite")

    assert resolve(found, "m.py", "json.dumps", "f") == ("stdlib", "json.dumps")
    assert resolve(found, "m.py", "json.dumps", "g") == ("unknown", None)
    assert resolve(found, "m.py", "json.dumps", None) == ("unknown", None)


def test_a_cycle_of_re_exports_ends(tmp_path):
    root = tmp_path / "repo"
    (root / "p").mkdir(parents=True)
    (root / "p" / "__init__.py").write_text("", encoding="utf-8")
    (root / "p" / "a.py").write_text("from .b import thing\n", encoding="utf-8")
    (root / "p" / "b.py").write_text("from .a import thing\n", encoding="utf-8")
    (root / "main.py").write_text("from p.a import thing\n", encoding="utf-8")
    found = make_builder(root, tmp_path / "g.sqlite")

    assert resolve(found, "main.py", "thing") == ("import", None)


def test_only_what_the_repository_does_not_have_is_external(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "m.py").write_text(
        "import collections.abc\nimport pydantic.fields as pf\nfrom a.b import c\n",
        encoding="utf-8",
    )
    found = make_builder(root, tmp_path / "g.sqlite")

    assert resolve(found, "m.py", "collections.abc.Mapping") == (
        "stdlib",
        "collections.abc.Mapping",
    )
    assert resolve(found, "m.py", "pf.FieldInfo") == ("external", "pydantic.fields.FieldInfo")
    assert resolve(found, "m.py", "c.run") == ("external", "a.b.c.run")


def test_the_imports_table_has_the_rows_of_every_file(builder):
    counts = dict(
        builder.db.execute(
            "SELECT f.path, COUNT(*) FROM imports i JOIN files f ON f.id = i.file_id "
            "GROUP BY f.path"
        ).fetchall()
    )

    assert counts == {
        "app/deps.py": 2,
        "app/main.py": 9,
        "app/other_deps.py": 2,
        "pkg/__init__.py": 3,
        "pkg/core.py": 2,
        "tests/test_main.py": 3,
    }
