from dataclasses import FrozenInstanceError

import pytest

from coderag.adapters.records import Binding, Confidence, Endpoint, Location, Ref, Role, UrlPath
from coderag.chunking.model import (
    Chunk,
    ChunkKind,
    Dependency,
    DependencyKind,
    DependencyVia,
    Route,
    make_chunk_id,
)


def make_chunk(**overrides) -> Chunk:
    fields = {
        "id": "abc",
        "path": "pkg/mod.py",
        "kind": ChunkKind.FUNCTION,
        "qualname": "f",
        "start_line": 3,
        "end_line": 4,
        "text": "def f():\n    pass",
        "context": "pkg/mod.py\nf",
        "is_test": False,
        "has_error": False,
    }
    return Chunk(**{**fields, **overrides})


# --- ChunkKind -------------------------------------------------------------


def test_chunk_kinds_are_the_decided_set():
    assert [kind.value for kind in ChunkKind] == [
        "module",
        "function",
        "class",
        "class_header",
        "method",
        "class_block",
        "doc_section",
        "section",
    ]


# --- Chunk -----------------------------------------------------------------


def test_chunk_defaults_describe_an_unsplit_unit():
    chunk = make_chunk()

    assert (chunk.part, chunk.part_count) == (1, 1)
    assert chunk.defined_names == ()


def test_chunk_is_frozen():
    chunk = make_chunk()

    with pytest.raises(FrozenInstanceError):
        chunk.text = "other"  # type: ignore[misc]


def test_chunk_arguments_are_keyword_only():
    with pytest.raises(TypeError):
        Chunk("abc", "pkg/mod.py")  # type: ignore[misc, call-arg]


def test_size_bytes_counts_utf8_bytes_not_characters():
    chunk = make_chunk(start_line=1, end_line=1, text="x = 'é'")

    assert len(chunk.text) == 7
    assert chunk.size_bytes == 8


@pytest.mark.parametrize(("start", "end"), [(0, 1), (-1, 0), (5, 4)])
def test_invalid_line_range_is_rejected(start, end):
    with pytest.raises(ValueError, match="invalid line range"):
        make_chunk(start_line=start, end_line=end)


@pytest.mark.parametrize("text", ["def f():", "def f():\n    pass\n"])
def test_text_must_match_the_line_range(text):
    with pytest.raises(ValueError, match="exactly the lines"):
        make_chunk(text=text)


@pytest.mark.parametrize(("part", "count"), [(0, 1), (2, 1), (1, 0)])
def test_invalid_part_is_rejected(part, count):
    with pytest.raises(ValueError, match="invalid part"):
        make_chunk(part=part, part_count=count)


def test_a_section_of_documentation_may_lack_a_name():
    assert make_chunk(kind=ChunkKind.DOC_SECTION, qualname=None).qualname is None
    assert make_chunk(kind=ChunkKind.DOC_SECTION, qualname="A > B").includes == ()


def test_module_chunk_has_no_qualname():
    assert make_chunk(kind=ChunkKind.MODULE, qualname=None).qualname is None
    with pytest.raises(ValueError, match="qualname"):
        make_chunk(kind=ChunkKind.MODULE, qualname="f")


@pytest.mark.parametrize(
    "kind",
    [k for k in ChunkKind if k not in (ChunkKind.MODULE, ChunkKind.DOC_SECTION, ChunkKind.SECTION)],
)
def test_other_chunks_need_a_qualname(kind):
    with pytest.raises(ValueError, match="qualname"):
        make_chunk(kind=kind, qualname=None)


# --- metadata fields -------------------------------------------------------


def make_route(**overrides) -> Route:
    fields = {
        "method": "GET",
        "path": "/items",
        "handler": "read_items",
        "receiver": "app",
        "line": 3,
    }
    return Route(**{**fields, **overrides})


def make_dependency(**overrides) -> Dependency:
    fields = {
        "kind": DependencyKind.DEPENDS,
        "target": "get_db",
        "via": DependencyVia.DEFAULT,
        "line": 3,
    }
    return Dependency(**{**fields, **overrides})


def test_metadata_defaults_are_empty():
    chunk = make_chunk()

    assert chunk.signature is None
    assert chunk.docstring is None
    assert (chunk.decorators, chunk.imports, chunk.calls) == ((), (), ())
    assert (chunk.routes, chunk.dependencies) == ((), ())


def make_facts() -> tuple[Binding, Endpoint, Binding]:
    place = {
        "location": Location("pkg/mod.py", 3, 3),
        "framework": "fastapi",
        "confidence": Confidence.MEDIUM,
    }
    require = {**place, "role": Role.REQUIRE, "provider": Ref("get_db")}
    return (
        Binding(**require, mechanism="fastapi.Depends", via="default"),
        Endpoint(
            **place,
            method="GET",
            path=UrlPath.of("/items"),
            handler=Ref("read_items"),
            group=Ref("app"),
        ),
        Binding(**require, mechanism="spring.Autowired", via="field"),
    )


def test_metadata_is_stored_and_the_chunk_stays_hashable():
    chunk = make_chunk(
        signature="def f():",
        docstring="Do it.",
        decorators=('app.get("/")',),
        imports=("from fastapi import Depends",),
        calls=("print",),
        facts=make_facts(),
    )

    # The FastAPI view of the facts; what another framework declares is no FastAPI dependency.
    assert chunk.routes == (make_route(),)
    assert chunk.dependencies == (make_dependency(),)
    assert hash(chunk) == hash(chunk)


@pytest.mark.parametrize("field", ["signature", "docstring"])
def test_empty_signature_or_docstring_is_rejected(field):
    with pytest.raises(ValueError, match="not empty"):
        make_chunk(**{field: ""})


@pytest.mark.parametrize("kind", [ChunkKind.MODULE, ChunkKind.CLASS_BLOCK])
def test_only_definitions_have_a_signature_or_decorators(kind):
    qualname = None if kind is ChunkKind.MODULE else "A"
    with pytest.raises(ValueError, match="only definitions"):
        make_chunk(kind=kind, qualname=qualname, signature="def f():")
    with pytest.raises(ValueError, match="only definitions"):
        make_chunk(kind=kind, qualname=qualname, decorators=("dec",))


def test_module_chunk_may_carry_a_docstring():
    chunk = make_chunk(kind=ChunkKind.MODULE, qualname=None, docstring="About this module.")

    assert chunk.docstring == "About this module."


def test_route_is_frozen_and_validated():
    route = make_route()
    with pytest.raises(FrozenInstanceError):
        route.path = "/other"  # type: ignore[misc]
    with pytest.raises(ValueError, match="upper case"):
        make_route(method="get")
    with pytest.raises(ValueError, match="handler"):
        make_route(handler="")
    with pytest.raises(ValueError, match="invalid line"):
        make_route(line=0)


def test_dependency_is_frozen_and_validated():
    dependency = make_dependency(target=None)
    assert dependency.target is None
    with pytest.raises(FrozenInstanceError):
        dependency.target = "x"  # type: ignore[misc]
    with pytest.raises(ValueError, match="target"):
        make_dependency(target="")
    with pytest.raises(ValueError, match="invalid line"):
        make_dependency(line=0)


def test_dependency_enums_have_the_decided_values():
    assert [k.value for k in DependencyKind] == ["Depends", "Security"]
    assert [v.value for v in DependencyVia] == ["default", "annotated", "dependencies", "alias"]


# --- make_chunk_id ---------------------------------------------------------

BASE = ("pkg/mod.py", "f", ChunkKind.FUNCTION, "def f(): ...")


def test_chunk_id_is_deterministic_hex():
    first = make_chunk_id(*BASE)

    assert first == make_chunk_id(*BASE)
    assert len(first) == 16
    assert int(first, 16) >= 0


@pytest.mark.parametrize(
    "changed",
    [
        ("pkg/other.py", "f", ChunkKind.FUNCTION, "def f(): ..."),
        ("pkg/mod.py", "g", ChunkKind.FUNCTION, "def f(): ..."),
        ("pkg/mod.py", "f", ChunkKind.METHOD, "def f(): ..."),
        ("pkg/mod.py", "f", ChunkKind.FUNCTION, "def f(): pass"),
    ],
)
def test_chunk_id_depends_on_every_component(changed):
    assert make_chunk_id(*changed) != make_chunk_id(*BASE)


def test_chunk_id_parts_do_not_run_into_each_other():
    left = make_chunk_id("ab", "c", ChunkKind.FUNCTION, "x")
    right = make_chunk_id("a", "bc", ChunkKind.FUNCTION, "x")

    assert left != right


def test_chunk_id_numbers_identical_chunks():
    first = make_chunk_id(*BASE)

    assert make_chunk_id(*BASE, occurrence=1) == first
    assert make_chunk_id(*BASE, occurrence=2) == f"{first}-2"
    assert make_chunk_id(*BASE, occurrence=3) == f"{first}-3"


def test_chunk_id_rejects_occurrence_below_one():
    with pytest.raises(ValueError, match="occurrence"):
        make_chunk_id(*BASE, occurrence=0)
