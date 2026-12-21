from functools import partial

import pytest

from coderag.chunking import chunker
from coderag.chunking.imports import FileImports
from coderag.chunking.model import ChunkKind
from coderag.parsing.python import parse

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def used(source: str, first: int = 1, last: int | None = None) -> tuple[str, ...]:
    """Import lines used on the given lines (default: the whole file)."""
    root = parse(source.encode()).tree.root_node
    return FileImports(root).used_in(first, last or source.count("\n") + 1)


# --- which names count as used ---------------------------------------------


def test_a_used_name_lists_its_import_and_an_unused_one_does_not():
    source = "from fastapi import Depends, FastAPI\nimport os\n\napp = FastAPI()\n"

    assert used(source) == ("from fastapi import FastAPI",)


def test_the_root_of_an_attribute_chain_is_the_use():
    source = "import os\nimport json\n\nx = os.path.join('a', 'b')\n"

    assert used(source) == ("import os",)


@pytest.mark.parametrize(
    "code",
    [
        "x = obj.FastAPI",  # an attribute name
        "f(FastAPI=1)",  # a keyword name
        "def FastAPI(): pass",  # a definition
        "class FastAPI: pass",
        "def f(FastAPI): pass",  # parameters
        "def f(FastAPI=1): pass",
        "def f(FastAPI: int): pass",
        "def f(*FastAPI): pass",
        "def f(**FastAPI): pass",
        "g = lambda FastAPI: 1",
        "FastAPI = 1",  # targets
        "FastAPI, other = 1, 2",
        "for FastAPI in items: pass",
        "with open(p) as FastAPI: pass",
        "x = [1 for FastAPI in items]",
    ],
)
def test_spelling_a_name_without_reading_it_is_no_use(code):
    assert used(f"from fastapi import FastAPI\n\n{code}\n") == ()


@pytest.mark.parametrize(
    "code",
    [
        "app = FastAPI()",
        "x = f(FastAPI)",
        "x = f(a=FastAPI)",
        "def f(a: FastAPI): pass",
        "def f(a=FastAPI): pass",
        "def f() -> FastAPI: pass",
        "x: FastAPI = None",
        "@FastAPI\ndef f(): pass",
        "class A(FastAPI): pass",
        "x = f'{FastAPI}'",
        "x = FastAPI.attr",
        "x = [FastAPI for _ in y]",
    ],
)
def test_reading_a_name_is_a_use(code):
    assert used(f"from fastapi import FastAPI\n\n{code}\n") == ("from fastapi import FastAPI",)


def test_comments_and_ordinary_strings_are_no_use():
    source = "from fastapi import FastAPI\n\n# FastAPI\nx = \"FastAPI\"\n'''FastAPI'''\n"

    assert used(source) == ()


# --- forward references ----------------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        'x: "Foo" = None',
        'def f(a: "Foo"): pass',
        'def f() -> "Foo": pass',
        'x: list["Foo"] = []',
        'x: dict[str, "Foo"] = {}',
        'x: "Foo | None" = None',
        'x: int | "Foo" = 0',
        'x: Annotated["Foo", 1] = 0',
        'x: "mod.Foo" = None',
    ],
)
def test_a_string_annotation_is_a_use(code):
    source = f"from a import Foo, mod\n\n{code}\n"

    assert used(source)[0].startswith("from a import")


@pytest.mark.parametrize(
    "code",
    [
        'x: Literal["Foo"] = "Foo"',
        'x: Annotated[int, "Foo"] = 0',
        'x: Annotated[int, Doc("Foo")] = 0',
        'x: int | Literal["Foo"] = 0',
        'x = f("Foo")',
        'x = ["Foo"]',
        'def f(a: int = "Foo"): pass',
    ],
)
def test_other_strings_are_no_use(code):
    assert used(f"from a import Foo\n\n{code}\n") == ()


def test_only_the_root_of_a_dotted_name_in_a_string_counts():
    assert used('from a import Foo\n\nx: "mod.Foo" = None\n') == ()


# --- how the lines are written -----------------------------------------------


def test_import_forms():
    source = (
        "import os\n"
        "import a.b.c\n"
        "import d.e as f\n"
        "import g as h\n"
        "from i import j as k\n"
        "from . import l\n"
        "from ..m import n\n"
        "\n"
        "use(os, a, f, h, k, l, n)\n"
    )

    assert used(source) == (
        "import os",
        "import a.b.c",
        "import d.e as f",
        "import g as h",
        "from i import j as k",
        "from . import l",
        "from ..m import n",
    )


def test_names_of_one_module_share_a_line_in_source_order():
    source = (
        "from x import (\n    b,\n    a,\n    unused,\n)\n"
        "import os\n"
        "from x import c\n\n"
        "use(c, a, b, os)\n"
    )

    assert used(source) == ("from x import b, a, c", "import os")


def test_star_and_future_imports_are_never_listed():
    source = "from __future__ import annotations\nfrom x import *\n\nannotations = y\n"

    assert used(source) == ()


def test_fallback_imports_are_all_listed():
    source = (
        "try:\n    from fast import Loader\nexcept ImportError:\n    from slow import Loader\n\n"
        "x = Loader()\n"
    )

    assert used(source) == ("from fast import Loader", "from slow import Loader")


def test_type_checking_and_conditional_imports_count():
    source = (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from m import Model\n"
        "if flag:\n    import extra\n\n"
        "def f(a: Model): return extra\n"
    )

    assert used(source, 7) == ("from m import Model", "import extra")


def test_imports_inside_functions_and_classes_are_not_listed():
    source = "def f():\n    import os\n    return os\n\nclass A:\n    import json\n    x = json\n"

    assert used(source) == ()


# --- on the chunks -----------------------------------------------------------


def test_each_chunk_lists_what_its_own_lines_use():
    source = (
        b"import os\n"
        b"from fastapi import Depends, FastAPI\n"
        b"\n"
        b"app = FastAPI()\n"
        b"\n"
        b"def one():\n"
        b"    return os.getcwd()\n"
        b"\n"
        b"def two(dep=Depends(one)):\n"
        b"    pass\n"
    )

    chunks = chunk_source(source, PATH)

    assert [(c.kind, c.imports) for c in chunks] == [
        (ChunkKind.MODULE, ("from fastapi import FastAPI",)),
        (ChunkKind.FUNCTION, ("import os",)),
        (ChunkKind.FUNCTION, ("from fastapi import Depends",)),
    ]


def test_the_parts_of_a_split_unit_list_their_own_imports():
    source = (
        b"import os\nimport json\nimport sys\n\n"
        b"def f():\n"
        b"    os.getcwd()\n"
        b"    json.dumps({})\n"
        b"    sys.exit()\n"
    )

    # The def line and "os" fit in 25 bytes (24); "json" and "sys" together (33) do not.
    chunks = chunker.chunk_source(source, PATH, 25)

    function_parts = [c for c in chunks if c.kind is ChunkKind.FUNCTION]
    assert [c.imports for c in function_parts] == [
        ("import os",),
        ("import json",),
        ("import sys",),
    ]


def test_methods_use_the_imports_of_the_file():
    source = b"import os\n\nclass A:\n    def f(self):\n        return os.sep\n"

    chunks = chunk_source(source, PATH)

    assert {(c.kind, c.imports) for c in chunks if c.kind is ChunkKind.METHOD} == {
        (ChunkKind.METHOD, ("import os",))
    }


def test_a_file_without_imports_and_a_broken_file_work():
    assert [c.imports for c in chunk_source(b"x = 1\n", PATH)] == [()]
    assert chunk_source(b"from x import (\ndef f(:\n  y = Foo\n", PATH)
