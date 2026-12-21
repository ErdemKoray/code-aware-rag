import warnings
from functools import partial

import pytest

from coderag.chunking import chunker
from coderag.chunking.definition import docstring_of, module_docstring_of
from coderag.chunking.model import ChunkKind
from coderag.parsing.python import parse

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def doc(source: str) -> str | None:
    node = parse(source.encode()).tree.root_node.named_children[0]
    if node.type == "decorated_definition":
        node = node.child_by_field_name("definition")
    return docstring_of(node)


# --- docstring_of ----------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('def f():\n    """Hello."""\n', "Hello."),
        ("def f():\n    'single quotes'\n", "single quotes"),
        ('def f(): "one line"\n', "one line"),
        ('class A:\n    """About A."""\n', "About A."),
        ('async def f():\n    """Async."""\n', "Async."),
        ('def f():\n    "a" "b"\n', "ab"),
        ('def f():\n    "line\\none"\n', "line\none"),
        ('def f():\n    r"""keeps \\d"""\n', "keeps \\d"),
        ('def f():\n    """Caf\u00e9 \u00fcber."""\n', "Caf\u00e9 \u00fcber."),
        (
            'def f():\n    # a comment first\n    """Still the docstring."""\n',
            "Still the docstring.",
        ),
    ],
)
def test_docstring_text(source, expected):
    assert doc(source) == expected


def test_docstring_loses_its_indentation_but_keeps_inner_structure():
    source = 'def f():\n    """Summary.\n\n    Details:\n        indented.\n    """\n'

    assert doc(source) == "Summary.\n\nDetails:\n    indented."


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    pass\n",
        "def f():\n    x = 1\n    'not first'\n",
        'def f():\n    f"{x} is an f-string"\n',
        'def f():\n    b"bytes"\n',
        'def f():\n    """"""\n',
        'def f():\n    "   "\n',
        'def f():\n    """text""".strip()\n',
        'def f():\n    x = """text"""\n',
        "def f(:\n",
    ],
)
def test_no_docstring(source):
    assert doc(source) is None


def test_odd_escape_sequence_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        assert doc('def f():\n    "path \\d"\n') == "path \\d"


# --- module_docstring_of ---------------------------------------------------


def module_doc(source: str):
    return module_docstring_of(parse(source.encode()).tree.root_node)


def test_module_docstring_has_its_first_line():
    assert module_doc('# header\n\n"""About the module."""\nimport os\n') == (
        "About the module.",
        3,
    )


@pytest.mark.parametrize("source", ["import os\n'''late'''\n", "x = 1\n", "", "# only a comment\n"])
def test_module_without_docstring(source):
    assert module_doc(source) is None


# --- on the chunks ---------------------------------------------------------


def by_name(chunks):
    return {(c.kind, c.qualname, c.part): c for c in chunks}


def test_every_kind_of_definition_gets_its_docstring():
    source = (
        b'def func():\n    """Function."""\n\n'
        b'class Plain:\n    """Plain class."""\n    x = 1\n\n'
        b'class WithMethods:\n    """Class with methods."""\n\n'
        b'    def method(self):\n        """Method."""\n\n'
        b"    def bare(self):\n        pass\n"
    )

    found = by_name(chunk_source(source, PATH))

    assert found[ChunkKind.FUNCTION, "func", 1].docstring == "Function."
    assert found[ChunkKind.CLASS, "Plain", 1].docstring == "Plain class."
    assert found[ChunkKind.CLASS_HEADER, "WithMethods", 1].docstring == "Class with methods."
    assert found[ChunkKind.METHOD, "WithMethods.method", 1].docstring == "Method."
    assert found[ChunkKind.METHOD, "WithMethods.bare", 1].docstring is None


def test_class_docstring_does_not_leak_into_its_methods_or_blocks():
    source = (
        b'class A:\n    """About A."""\n\n    def f(self):\n        pass\n\n'
        b"    x = 1\n\n    def g(self):\n        pass\n"
    )

    chunks = chunk_source(source, PATH)

    with_docstring = [c for c in chunks if c.docstring is not None]
    assert [(c.kind, c.qualname) for c in with_docstring] == [(ChunkKind.CLASS_HEADER, "A")]


def test_every_part_of_a_split_unit_carries_the_docstring():
    source = (
        b"def handler(first: int, second: int):\n"
        b'    """What the handler does."""\n' + b"".join(b"    step_%d()\n" % i for i in range(30))
    )

    chunks = chunker.chunk_source(source, PATH, 120)

    assert len(chunks) > 2
    assert {c.docstring for c in chunks} == {"What the handler does."}


def test_module_docstring_goes_to_the_module_chunk_that_holds_it():
    source = b'"""About the module."""\nimport os\n\ndef f():\n    pass\n\nVALUE = 1\n'

    chunks = chunk_source(source, PATH)

    assert [(c.kind, c.docstring) for c in chunks] == [
        (ChunkKind.MODULE, "About the module."),
        (ChunkKind.FUNCTION, None),
        (ChunkKind.MODULE, None),
    ]


def test_every_part_of_a_split_module_chunk_carries_the_module_docstring():
    source = b'"""About the module."""\n' + b"".join(b"import m%d\n" % i for i in range(20))

    chunks = chunker.chunk_source(source, PATH, 60)

    assert len(chunks) > 2
    assert {c.docstring for c in chunks} == {"About the module."}


def test_a_string_after_other_statements_is_no_module_docstring():
    chunks = chunk_source(b"import os\n'''not a docstring'''\n", PATH)

    assert [c.docstring for c in chunks] == [None]
