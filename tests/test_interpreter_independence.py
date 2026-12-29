"""The graph and the report must not depend on the Python version that runs the tool (D15).

CI runs these on every supported version. The first failure that led here: `annotationlib` is
standard library on 3.14 only, so the report of the same repository differed between 3.12 and 3.14.
"""

import builtins
import sqlite3
import sys
from pathlib import Path

import pytest

from coderag.adapters.python.modules import is_stdlib
from coderag.adapters.python.stdlib_names import STDLIB_MODULES
from coderag.chunking.builtin_names import BUILTIN_NAMES
from coderag.graph.build import build_graph, read_repository
from coderag.graph.report import measure_graph

SOURCE = """\
import sys


def read(obj):
    if sys.version_info >= (3, 14):
        from annotationlib import Format, get_annotations

        return get_annotations(obj, format=Format.FORWARDREF)
    import cgi

    return cgi.parse_header(obj)


def stop():
    raise PythonFinalizationError("late")
"""


@pytest.fixture
def graph(tmp_path: Path) -> sqlite3.Connection:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tool.py").write_text(SOURCE, encoding="utf-8")
    db_path = tmp_path / "graph.sqlite"
    build_graph(read_repository(root, 500_000, 4_000), db_path)
    connection = sqlite3.connect(db_path)
    yield connection
    connection.close()


def test_the_running_interpreter_knows_no_stdlib_module_the_data_lacks():
    # Public names only: private ones (`_interpreters`) change often and nobody imports them.
    missing = {n for n in sys.stdlib_module_names if not n.startswith("_")} - STDLIB_MODULES
    assert not missing, f"add to stdlib_names.py: {sorted(missing)}"


def test_the_running_interpreter_knows_no_builtin_the_data_lacks():
    missing = {n for n in dir(builtins) if n != "_"} - BUILTIN_NAMES
    assert not missing, f"add to builtin_names.py: {sorted(missing)}"


def test_modules_of_only_some_supported_versions_are_standard_library():
    assert is_stdlib("annotationlib") and is_stdlib("compression.zstd")  # 3.14 and later
    assert is_stdlib("cgi") and is_stdlib("lib2to3.pgen2")  # up to 3.12
    assert is_stdlib("json") and is_stdlib("os.path")
    assert not is_stdlib("fastapi") and not is_stdlib("annotationlibs")


def test_is_stdlib_does_not_ask_the_interpreter(monkeypatch):
    monkeypatch.setattr(sys, "stdlib_module_names", frozenset())
    assert is_stdlib("annotationlib") and is_stdlib("cgi") and is_stdlib("json")


def test_the_graph_classifies_imports_and_calls_the_same_on_every_version(graph, monkeypatch):
    monkeypatch.setattr(sys, "stdlib_module_names", frozenset())
    calls = dict(graph.execute("SELECT callee, resolution FROM calls"))
    assert calls["get_annotations"] == "stdlib"
    assert calls["cgi.parse_header"] == "stdlib"
    assert calls["PythonFinalizationError"] == "builtin"
    assert measure_graph(graph).imports == {"the standard library": 4}
