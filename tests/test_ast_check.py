from dataclasses import replace
from functools import partial

import pytest

from coderag.chunking import chunker
from coderag.chunking.model import ChunkKind
from coderag.eval.ast_check import CHECKS, check_parse, run_checks

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"

SAMPLE = b'''"""Module doc."""
import json
from fastapi import Depends, FastAPI

try:
    import fast
except ImportError:
    class Fallback:
        pass

app = FastAPI()
SessionDep = Annotated[Session, Depends(get_session)]


def get_session():
    """Make a session."""
    return json.dumps({})


@app.get("/items")
def read(db: SessionDep, other=Depends(get_session)):
    return helper(db)


class Api:
    """The api."""

    prefix = "/api"

    @app.post("/make")
    def make(self, x: int):
        return len(str(x))

    class Inner:
        def deep(self):
            pass
'''


def check(name: str, source: bytes = SAMPLE, chunks=None) -> tuple[int, list[str]]:
    """Run one check on the sample; chunks default to the sample's own."""
    chunks = chunks if chunks is not None else chunk_source(source, PATH)
    return CHECKS[name][1](PATH, source, chunks)


def tampered(**changes):
    """The sample's chunks, each with `changes` applied."""
    return [replace(c, **changes) for c in chunk_source(SAMPLE, PATH)]


# --- honest chunks pass ---------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CHECKS))
def test_the_chunker_agrees_with_ast_on_a_sample_that_uses_everything(name):
    compared, problems = check(name)

    assert problems == []
    assert compared > 0


def test_run_checks_runs_every_check_over_every_file():
    chunks = {
        PATH: chunk_source(SAMPLE, PATH),
        "pkg/other.py": chunk_source(b"x = 1\n", "pkg/other.py"),
    }
    sources = {PATH: SAMPLE, "pkg/other.py": b"x = 1\n"}

    results = run_checks(sources, chunks)

    assert [r.name for r in results] == list(CHECKS)
    assert all(r.mismatches == [] for r in results)
    assert {r.name: r.compared for r in results}["parse"] == 2


# --- and wrong chunks are caught --------------------------------------------------------------


def test_parse_catches_a_file_that_only_one_parser_rejects():
    # tree-sitter accepts a def without a body, Python does not (see notes/tree-sitter.md).
    compared, problems = check_parse(PATH, b"def f():\n", ())

    assert compared == 1
    assert len(problems) == 1 and "ast rejects" in problems[0]


def test_definitions_catch_a_missing_and_an_invented_unit():
    without_make = chunk_source(
        SAMPLE.replace(b"    def make(self, x: int):\n        return len(str(x))\n", b""), PATH
    )
    with_extra = chunk_source(SAMPLE + b"\n\ndef extra():\n    pass\n", PATH)

    _, missing = check("definitions", chunks=without_make)
    _, invented = check("definitions", chunks=with_extra)

    assert any("'Api.make' only in ast" in p for p in missing)
    assert any("'extra' only in the chunks" in p for p in invented)


def test_conditional_definitions_catch_a_wrong_defined_names():
    wrong = tampered(defined_names=("Nope",))

    _, problems = check("conditional_definitions", chunks=wrong)

    assert any("'Fallback' only in ast" in p for p in problems)
    assert any("'Nope' only in defined_names" in p for p in problems)


def test_line_ranges_catch_chunks_that_are_shifted():
    shifted = chunk_source(b"x = 1\n" + SAMPLE, PATH)

    _, problems = check("line_ranges", chunks=shifted)

    assert any("chunks start at" in p for p in problems)


def test_line_ranges_allow_the_comment_lines_above_a_definition():
    source = b"# about f\n# more\n@decorate\ndef f():\n    pass\n"

    assert check("line_ranges", source) == (1, [])


def test_docstrings_catch_a_wrong_docstring_and_a_stray_one():
    wrong = [
        replace(c, docstring="Wrong.") if c.qualname == "get_session" else c
        for c in chunk_source(SAMPLE, PATH)
    ]
    stray = [
        replace(c, docstring="Stray.")
        if c.kind is ChunkKind.CLASS_BLOCK or c.qualname == "Api.make"
        else c
        for c in chunk_source(SAMPLE, PATH)
    ]

    assert check("docstrings", chunks=wrong)[1] == [f"{PATH}:15 get_session"]
    assert any(
        "unexpected docstring" in p or "Api.make" in p for p in check("docstrings", chunks=stray)[1]
    )


def test_imports_catch_a_missing_and_an_invented_import():
    missing = [replace(c, imports=()) for c in chunk_source(SAMPLE, PATH)]
    invented = [replace(c, imports=("import os",)) for c in chunk_source(SAMPLE, PATH)]

    assert any("misses json" in p for p in check("imports", chunks=missing)[1])
    assert any("lists os without a use" in p for p in check("imports", chunks=invented)[1])


def test_calls_follow_ast_in_odd_code():
    source = (
        b"def f(a=default(), *args):\n"
        b"    x = [g(i) for i in h()]\n"
        b"    return (lambda: k())() + f'{m(1)}'\n"
        b"\n"
        b"@route(arg())\n"
        b"def g():\n"
        b"    @inner(1)\n"
        b"    def nested(b=q()):\n"
        b"        return r()\n"
    )

    compared, problems = check("calls", source)

    assert problems == []
    # Body calls: g(i), h(), the lambda call itself, k(), m(1) and r(); not the defaults,
    # the decorators or the nested signature.
    assert compared == 6


def test_routes_catch_a_missing_route_and_a_foreign_one():
    chunks = chunk_source(SAMPLE, PATH)
    none = [replace(c, routes=()) for c in chunks]
    foreign = [
        replace(c, routes=chunks[0].routes + tuple(r for d in chunks for r in d.routes))
        if c.qualname == "get_session"
        else c
        for c in chunks
    ]

    assert any(
        "route not on the chunk" in p or "one side only" in p
        for p in check("routes", chunks=none)[1]
    )
    assert any("foreign route" in p for p in check("routes", chunks=foreign)[1])


def test_dependencies_catch_a_missing_dependency():
    none = [replace(c, dependencies=()) for c in chunk_source(SAMPLE, PATH)]

    _, problems = check("dependencies", chunks=none)

    assert any("one side only" in p for p in problems)
