from functools import partial

import pytest

from coderag.adapters.python.fastapi import find_dependencies
from coderag.adapters.python.syntax import parse_file
from coderag.chunking import chunker
from coderag.chunking.model import (
    ChunkKind,
    Dependency,
    DependencyKind,
    DependencyVia,
    dependency_of,
)

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"
DEPENDS = DependencyKind.DEPENDS
SECURITY = DependencyKind.SECURITY
DEFAULT = DependencyVia.DEFAULT
ANNOTATED = DependencyVia.ANNOTATED
LISTED = DependencyVia.DEPENDENCIES
ALIAS = DependencyVia.ALIAS


def dependencies(source: str) -> list[Dependency]:
    """All dependencies of a file, in source order."""
    file = parse_file(source.encode(), PATH)
    return [dependency_of(found.fact) for found in find_dependencies(file)]


def summary(source: str) -> list[tuple[str, str | None, str, int]]:
    return [(d.kind.value, d.target, d.via.value, d.line) for d in dependencies(source)]


# --- the four places ---------------------------------------------------------


def test_parameter_default():
    assert summary("def f(db=Depends(get_db)):\n    pass\n") == [
        ("Depends", "get_db", "default", 1)
    ]


def test_typed_parameter_default_and_keyword_only():
    source = "def f(a: Session = Depends(get_db), *, b: User = Security(auth)):\n    pass\n"

    assert summary(source) == [
        ("Depends", "get_db", "default", 1),
        ("Security", "auth", "default", 1),
    ]


def test_annotated_parameter():
    source = "def f(db: Annotated[Session, Depends(get_db)]):\n    pass\n"

    assert summary(source) == [("Depends", "get_db", "annotated", 1)]


def test_annotated_with_several_dependencies():
    source = "def f(x: Annotated[int, Depends(a), Security(b, scopes=['s'])]):\n    pass\n"

    assert summary(source) == [("Depends", "a", "annotated", 1), ("Security", "b", "annotated", 1)]


@pytest.mark.parametrize(
    "code",
    [
        "@app.get('/x', dependencies=[Depends(a), Security(b)])\ndef f(): ...\n",
        "app = FastAPI(dependencies=[Depends(a), Security(b)])\n",
        "router = APIRouter(dependencies=[Depends(a), Security(b)])\n",
        "app.include_router(router, dependencies=[Depends(a), Security(b)])\n",
    ],
)
def test_dependencies_argument(code):
    found = dependencies(code)

    assert [(d.kind, d.target, d.via) for d in found] == [
        (DEPENDS, "a", LISTED),
        (SECURITY, "b", LISTED),
    ]


# --- the target --------------------------------------------------------------


@pytest.mark.parametrize(
    ("call", "target"),
    [
        ("Depends(get_db)", "get_db"),
        ("Depends(deps.get_db)", "deps.get_db"),
        ("fastapi.Depends(get_db)", "get_db"),
        ("params.Security(get_db)", "get_db"),
        ("Depends(dependency=get_db)", "get_db"),
        ("Depends(get_db, use_cache=False)", "get_db"),
        ("Depends(Settings())", "Settings()"),
        ("Depends(partial(f, 'x',\n    1))", "partial(f, 'x', 1)"),
        ("Depends(dependencies[0])", "dependencies[0]"),
        ("Depends(lambda: 1)", "lambda: 1"),
    ],
)
def test_target_is_written_as_in_the_source_on_one_line(call, target):
    (found,) = dependencies(f"def f(a={call}):\n    pass\n")

    assert found.target == target


def test_a_very_long_target_is_cut():
    (found,) = dependencies(f"def f(a=Depends({'x' * 300})):\n    pass\n")

    assert found.target is not None and len(found.target) == 100
    assert found.target.endswith("...")


def test_a_bare_depends_stands_for_the_annotated_class():
    assert [d.target for d in dependencies("def f(a: Settings = Depends()):\n    pass\n")] == [
        "Settings"
    ]
    assert [
        d.target for d in dependencies("def f(a: Annotated[Settings, Depends()]):\n    pass\n")
    ] == ["Settings"]
    assert [d.target for d in dependencies("def f(a=Depends()):\n    pass\n")] == [None]
    assert [d.target for d in dependencies("app = FastAPI(dependencies=[Depends()])\n")] == [None]


# --- aliases -------------------------------------------------------------------


def test_a_parameter_annotated_with_an_alias_depends_on_what_it_stands_for():
    source = (
        "SessionDep = Annotated[Session, Depends(get_session)]\n"
        "\n"
        "def f(session: SessionDep, other: int):\n"
        "    pass\n"
    )

    assert summary(source) == [
        ("Depends", "get_session", "annotated", 1),
        ("Depends", "get_session", "alias", 3),
    ]


@pytest.mark.parametrize(
    "definition",
    [
        "Dep: TypeAlias = Annotated[Session, Depends(get_session)]",
        "type Dep = Annotated[Session, Depends(get_session)]",
    ],
)
def test_alias_definition_forms(definition):
    found = summary(f"{definition}\n\ndef f(s: Dep): ...\n")

    assert found == [
        ("Depends", "get_session", "annotated", 1),
        ("Depends", "get_session", "alias", 3),
    ]


def test_alias_inside_another_annotation_and_in_a_method():
    source = (
        "Dep = Annotated[Session, Depends(get_session)]\n"
        "\n"
        "class A:\n"
        "    def f(self, s: Optional[Dep] = None, t: list[Dep] = []): ...\n"
    )

    assert [d.line for d in dependencies(source) if d.via is ALIAS] == [4, 4]


def test_a_bare_depends_in_an_alias_keeps_the_annotated_class():
    source = "Dep = Annotated[Settings, Depends()]\n\ndef f(s: Dep): ...\n"

    assert [(d.target, d.via) for d in dependencies(source)] == [
        ("Settings", ANNOTATED),
        ("Settings", ALIAS),
    ]


def test_the_nearest_definition_above_the_use_is_the_alias():
    source = (
        "def one():\n"
        "    Dep = Annotated[int, Depends(first)]\n"
        "    def f(a: Dep): ...\n"
        "\n"
        "def two():\n"
        "    Dep = Annotated[int, Depends(second)]\n"
        "    def f(a: Dep): ...\n"
    )

    assert [(d.target, d.line) for d in dependencies(source) if d.via is ALIAS] == [
        ("first", 3),
        ("second", 7),
    ]


def test_an_alias_that_is_only_part_of_a_value_is_no_alias():
    source = "Dep = list[Annotated[int, Depends(a)]]\n\ndef f(x: Dep): ...\n"

    assert [d.via for d in dependencies(source)] == [ANNOTATED]


def test_aliases_of_other_files_are_not_followed():
    assert dependencies("from deps import SessionDep\n\ndef f(s: SessionDep): ...\n") == []


# --- what is not a dependency -----------------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        "x = Depends(f)\n",  # a plain assignment
        "def Depends(dependency=None):\n    return params.Depends(dependency=dependency)\n",
        "call(Depends(f))\n",
        "'''Use Depends(f) here'''\n",
        "x = 'Depends(f)'\n",
        "# Depends(f)\n",
        "def f(a=Depend(g)): ...\n",
        "def f(a=obj.depends(g)): ...\n",
        "def f(a=make()): ...\n",
        "def f(a: Annotated[int, Query()]): ...\n",
    ],
)
def test_other_calls_are_not_dependencies(code):
    assert dependencies(code) == []


# --- on the chunks ---------------------------------------------------------------------


def test_a_handler_carries_the_dependencies_of_its_decorators_and_signature():
    source = (
        b"@app.get('/x', dependencies=[Depends(audit)])\n"
        b"def read(db: Session = Depends(get_db), u: Annotated[User, Depends(current)] = None):\n"
        b"    return helper(Depends)\n"
    )

    (chunk,) = chunk_source(source, PATH)

    assert [(d.target, d.via) for d in chunk.dependencies] == [
        ("audit", LISTED),
        ("get_db", DEFAULT),
        ("current", ANNOTATED),
    ]


def test_every_part_of_a_split_handler_carries_the_dependencies_of_its_signature():
    source = (
        b"@app.get('/x', dependencies=[Depends(audit)])\n"
        b"def read(db=Depends(get_db)):\n" + b"".join(b"    step_%d()\n" % i for i in range(30))
    )

    chunks = chunker.chunk_source(source, PATH, 120)

    assert len(chunks) > 2
    assert {tuple(d.target for d in c.dependencies) for c in chunks} == {("audit", "get_db")}
    assert [d.line for d in chunks[-1].dependencies] == [1, 2]
    assert chunks[-1].start_line > 2


def test_a_dependency_in_the_body_goes_to_the_part_that_holds_it():
    source = (
        b"def test_app():\n"
        b'    first = call("aaaaaaaaaaaaaaaaaaaa")\n'
        b'    second = call("bbbbbbbbbbbbbbbbbbbb")\n'
        b"\n"
        b"    app = FastAPI(dependencies=[Depends(guard)])\n"
        b"\n"
        b'    third = call("cccccccccccccccccccc")\n'
        b'    fourth = call("dddddddddddddddddddd")\n'
    )

    chunks = chunker.chunk_source(source, PATH, 100)

    holding = [c for c in chunks if c.dependencies]
    assert len(chunks) > 2
    assert len(holding) == 1
    assert holding[0].start_line <= 5 <= holding[0].end_line
    assert [d.target for d in holding[0].dependencies] == ["guard"]


def test_the_signature_of_a_nested_function_is_content_of_the_chunk_that_holds_its_line():
    source = (
        b"def outer():\n"
        b"    def inner(db=Depends(get_db)): ...\n"
        b"    return inner\n"
        b"\n"
        b"def other(): ...\n"
    )

    chunks = chunk_source(source, PATH)

    assert [(c.qualname, [d.target for d in c.dependencies]) for c in chunks] == [
        ("outer", ["get_db"]),
        ("other", []),
    ]


def test_module_level_dependencies_are_on_the_module_chunk():
    source = b"app = FastAPI(dependencies=[Depends(guard)])\n\ndef f(): ...\n"

    chunks = chunk_source(source, PATH)

    assert [(c.kind, [d.target for d in c.dependencies]) for c in chunks] == [
        (ChunkKind.MODULE, ["guard"]),
        (ChunkKind.FUNCTION, []),
    ]


def test_methods_carry_their_signature_dependencies_and_the_class_header_none():
    source = b"class Api:\n    attr = 1\n\n    def make(self, db=Depends(get_db)): ...\n"

    chunks = chunk_source(source, PATH)

    assert [(c.kind, [d.target for d in c.dependencies]) for c in chunks] == [
        (ChunkKind.CLASS_HEADER, []),
        (ChunkKind.METHOD, ["get_db"]),
    ]


def test_a_file_that_never_mentions_them_and_a_broken_file_work():
    assert [c.dependencies for c in chunk_source(b"x = 1\n", PATH)] == [()]
    assert chunk_source(b"def f(a=Depends(:\n  x\n", PATH)
