from functools import partial

import pytest
from tree_sitter import Node

from coderag.chunking import chunker
from coderag.chunking.definition import decorators_of, signature_of
from coderag.chunking.model import ChunkKind
from coderag.parsing.python import parse

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def first_node(source: bytes) -> Node:
    return parse(source).tree.root_node.named_children[0]


def signature(source: str) -> str:
    node = first_node(source.encode())
    if node.type == "decorated_definition":
        node = node.child_by_field_name("definition")
    return signature_of(node, source.encode())


def decorators(source: str) -> tuple[str, ...]:
    return decorators_of(first_node(source.encode()), source.encode())


# --- signature_of ----------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f(a, b):\n    pass\n", "def f(a, b):"),
        ("async def f():\n    pass\n", "async def f():"),
        (
            "def f(a: int, *args, b=1, **kw) -> str:\n    pass\n",
            "def f(a: int, *args, b=1, **kw) -> str:",
        ),
        ("def f(): return 1\n", "def f():"),
        ("def f():  # about f\n    pass\n", "def f():"),
        ("class A:\n    pass\n", "class A:"),
        ("class A(B, metaclass=M):\n    pass\n", "class A(B, metaclass=M):"),
    ],
)
def test_signature_of_simple_definitions(source, expected):
    assert signature(source) == expected


def test_multi_line_signature_is_put_on_one_line():
    source = (
        "def create(\n"
        "    first: int,\n"
        "    # the second one\n"
        "    second: int = 2,\n"
        ") -> None:\n"
        "    return None\n"
    )

    assert signature(source) == "def create(first: int, second: int = 2) -> None:"


def test_class_bases_are_put_on_one_line():
    assert signature("class A(\n    B,\n    C,\n):\n    pass\n") == "class A(B, C):"


def test_padding_inside_brackets_is_dropped_and_the_trailing_comma_goes():
    assert signature("def f( a, b ,  ):\n    pass\n") == "def f(a, b):"
    assert signature("def f(a,):\n    pass\n") == "def f(a):"


def test_trailing_comma_of_a_tuple_is_kept():
    assert signature("def f(a=(\n    1,\n)):\n    pass\n") == "def f(a=(1,)):"


def test_string_literals_are_left_alone():
    source = 'def f(sep=" ( x ) ", other="a  b"):\n    pass\n'

    assert signature(source) == 'def f(sep=" ( x ) ", other="a  b"):'


@pytest.mark.parametrize("doc", ["Doc", "typing_extensions.Doc"])
def test_doc_descriptions_are_shortened(doc):
    source = (
        "def f(\n"
        f'    a: Annotated[int, {doc}("A long\\ndescription.")] = 1,\n'
        f'    b: Annotated[str, {doc}("Another one.")] = "x",\n'
        "):\n"
        "    pass\n"
    )

    expected = f'def f(a: Annotated[int, {doc}(...)] = 1, b: Annotated[str, {doc}(...)] = "x"):'
    assert signature(source) == expected


def test_deprecated_text_is_shortened_too():
    source = (
        "def f(\n"
        "    **extra: Annotated[\n"
        "        Any,\n"
        '        Doc("About extra."),\n'
        '        deprecated("""\n            Use something else.\n        """),\n'
        "    ],\n"
        "):\n"
        "    pass\n"
    )

    assert signature(source) == "def f(**extra: Annotated[Any, Doc(...), deprecated(...)]):"


def test_trailing_comma_of_a_subscript_goes_only_with_two_or_more_items():
    assert signature("def f(a: Annotated[int, X,]):\n    pass\n") == "def f(a: Annotated[int, X]):"
    assert signature("def f(a: Tuple[int,]):\n    pass\n") == "def f(a: Tuple[int,]):"


def test_doc_without_arguments_and_other_calls_are_kept():
    source = "def f(a: Annotated[int, Doc()] = Query(default=1)):\n    pass\n"

    assert signature(source) == "def f(a: Annotated[int, Doc()] = Query(default=1)):"


def test_signature_of_a_decorated_definition_leaves_the_decorators_out():
    assert signature("@app.get('/')\ndef f():\n    pass\n") == "def f():"


# --- decorators_of ---------------------------------------------------------


def test_decorators_are_listed_without_the_at_sign_in_source_order():
    source = '@first\n@app.get("/items", response_model=Item)\n@third(1)\ndef f():\n    pass\n'

    assert decorators(source) == ("first", 'app.get("/items", response_model=Item)', "third(1)")


def test_multi_line_decorator_is_put_on_one_line():
    source = '@router.get(\n    "/items",\n    response_model=Item,\n)\ndef f():\n    pass\n'

    assert decorators(source) == ('router.get("/items", response_model=Item)',)


def test_decorators_of_an_undecorated_definition_are_empty():
    assert decorators("def f():\n    pass\n") == ()


# --- on the chunks ---------------------------------------------------------


def by_name(chunks):
    return {(c.kind, c.qualname, c.part): c for c in chunks}


def test_every_kind_of_definition_gets_signature_and_decorators():
    source = (
        b"@decorated\n"
        b"def func(a): pass\n"
        b"\n"
        b"@dataclass\n"
        b"class Plain:\n"
        b"    x = 1\n"
        b"\n"
        b"class WithMethods(Base):\n"
        b"    attr = 1\n"
        b"\n"
        b"    @property\n"
        b"    def method(self) -> int:\n"
        b"        return 1\n"
    )

    found = by_name(chunk_source(source, PATH))

    function = found[ChunkKind.FUNCTION, "func", 1]
    assert (function.signature, function.decorators) == ("def func(a):", ("decorated",))
    plain = found[ChunkKind.CLASS, "Plain", 1]
    assert (plain.signature, plain.decorators) == ("class Plain:", ("dataclass",))
    header = found[ChunkKind.CLASS_HEADER, "WithMethods", 1]
    assert (header.signature, header.decorators) == ("class WithMethods(Base):", ())
    method = found[ChunkKind.METHOD, "WithMethods.method", 1]
    assert (method.signature, method.decorators) == ("def method(self) -> int:", ("property",))


def test_module_and_class_block_chunks_have_no_signature():
    source = (
        b"import os\n\nclass A:\n    def f(self):\n        pass\n\n    x = 1\n\n"
        b"    def g(self):\n        pass\n\nVALUE = 1\n"
    )

    chunks = chunk_source(source, PATH)

    blocks = [c for c in chunks if c.kind in (ChunkKind.MODULE, ChunkKind.CLASS_BLOCK)]
    assert len(blocks) == 3
    assert all(c.signature is None and c.decorators == () for c in blocks)


def test_inner_class_and_its_methods_get_their_own_signatures():
    source = b"class Outer:\n    class Inner:\n        def f(self):\n            pass\n"

    found = by_name(chunk_source(source, PATH))

    assert found[ChunkKind.CLASS_HEADER, "Outer.Inner", 1].signature == "class Inner:"
    assert found[ChunkKind.METHOD, "Outer.Inner.f", 1].signature == "def f(self):"


def test_every_part_of_a_split_unit_carries_signature_and_decorators():
    source = b"@app.get('/items')\ndef handler(first: int, second: int):\n" + b"".join(
        b"    step_%d()\n" % i for i in range(30)
    )

    chunks = chunker.chunk_source(source, PATH, 120)

    assert len(chunks) > 2
    assert {c.signature for c in chunks} == {"def handler(first: int, second: int):"}
    assert {c.decorators for c in chunks} == {("app.get('/items')",)}


@pytest.mark.parametrize(
    "source",
    [b"def (:\n    pass\n", b"class\n", b"@\ndef f(\n", b"def f(a,\n"],
)
def test_broken_definitions_do_not_break_chunking(source):
    chunks = chunk_source(source, PATH)

    for chunk in chunks:
        assert chunk.signature is None or chunk.signature != ""
        assert "\n" not in (chunk.signature or "")
