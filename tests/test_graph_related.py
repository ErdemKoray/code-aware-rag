import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from graph_repo import write_repo

from coderag.graph.build import build_graph, read_repository
from coderag.graph.query import find_symbols
from coderag.graph.related import RELATIONS, related_symbols, symbol_of_chunk
from coderag.graph.schema import open_graph

SIZES = (500_000, 4_000)


@pytest.fixture(scope="module")
def graph(tmp_path_factory) -> Iterator[sqlite3.Connection]:
    root = write_repo(tmp_path_factory.mktemp("repo"))
    path: Path = tmp_path_factory.mktemp("db") / "graph.sqlite"
    build_graph(read_repository(root, *SIZES), path, source="fixture")
    connection = open_graph(path)
    yield connection
    connection.close()


def one(graph: sqlite3.Connection, query: str):
    (symbol,) = find_symbols(graph, query)
    return symbol


def labels(found, relation: str) -> list[str]:
    return [item.symbol.label for item in found[relation]]


def test_a_method_has_its_class_as_a_related_symbol(graph):
    found = related_symbols(graph, one(graph, "Base.run"))

    assert labels(found, "class") == ["pkg/core.py::Base"]
    assert found["class"][0].chunk_id  # the class has a chunk to show


def test_a_function_and_a_class_have_no_class(graph):
    assert related_symbols(graph, one(graph, "make"))["class"] == []
    assert related_symbols(graph, one(graph, "pkg/core.py::Base"))["class"] == []


def test_the_dependencies_of_an_endpoint_are_the_functions_it_asks_for(graph):
    found = related_symbols(graph, one(graph, "read_items"))

    assert labels(found, "dependency") == ["app/deps.py::get_session"]  # `missing` has no target


def test_callees_are_the_resolved_calls_in_the_order_they_are_made(graph):
    found = related_symbols(graph, one(graph, "read_items"))

    assert labels(found, "callee") == ["app/main.py::local_helper"]
    assert labels(related_symbols(graph, one(graph, "local_helper")), "callee") == [
        "pkg/helpers.py::whisper"
    ]


def test_callers_come_source_files_first_then_tests(graph):
    found = related_symbols(graph, one(graph, "read_items"))

    assert labels(found, "caller") == ["tests/test_main.py::test_read"]
    callers = labels(related_symbols(graph, one(graph, "shout")), "caller")
    assert callers == ["pkg/core.py::Base.prepare", "pkg/helpers.py::whisper"]


def test_a_symbol_is_named_once_under_the_first_relation_that_has_it(graph):
    # `Child.go` calls `self.run` (Base.run, resolved) and Local.go calls super().go()
    found = related_symbols(graph, one(graph, "app/main.py::Local.go"))
    every = [item.symbol.id for relation in RELATIONS for item in found[relation]]

    assert len(every) == len(set(every))
    assert one(graph, "app/main.py::Local.go").id not in every


def test_the_relations_asked_for_are_the_only_ones_answered(graph):
    found = related_symbols(graph, one(graph, "read_items"), relations=("caller",))

    assert list(found) == ["caller"]


def test_a_chunk_finds_its_symbol_by_id_or_else_by_name(graph):
    symbol = one(graph, "Base.run")
    chunk_id = graph.execute("SELECT chunk_id FROM symbols WHERE id = ?", (symbol.id,)).fetchone()[
        0
    ]

    by_id = symbol_of_chunk(graph, chunk_id, "elsewhere.py", None)
    by_name = symbol_of_chunk(graph, "no-such-chunk", "pkg/core.py", "Base.run")

    assert by_id is not None and by_id.id == symbol.id
    assert by_name is not None and by_name.id == symbol.id
    assert symbol_of_chunk(graph, "no-such-chunk", "pkg/core.py", None) is None
    assert symbol_of_chunk(graph, "no-such-chunk", "pkg/core.py", "Nothing") is None


def test_the_answer_is_the_same_every_time(graph):
    symbol = one(graph, "shout")

    assert related_symbols(graph, symbol) == related_symbols(graph, symbol)
