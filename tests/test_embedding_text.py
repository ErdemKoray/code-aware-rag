from functools import partial

from coderag.chunking import chunker
from coderag.chunking.model import Chunk, ChunkKind
from coderag.embed.text import embedding_text

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def make_chunk(**overrides) -> Chunk:
    fields = {
        "id": "abc",
        "path": PATH,
        "kind": ChunkKind.FUNCTION,
        "qualname": "f",
        "start_line": 3,
        "end_line": 4,
        "text": "def f():\n    pass",
        "context": f"{PATH}\nf",
        "is_test": False,
        "has_error": False,
    }
    return Chunk(**{**fields, **overrides})


# --- the header ----------------------------------------------------------------


def test_a_function_chunk_gets_a_header_and_keeps_its_text_exactly():
    text = embedding_text(make_chunk())

    assert text == "# pkg/mod.py :: f [function] L3-4\ndef f():\n    pass"


def test_a_module_chunk_has_no_name_in_its_header():
    chunk = make_chunk(
        kind=ChunkKind.MODULE,
        qualname=None,
        context=PATH,
        start_line=1,
        end_line=1,
        text="x = 1",
    )

    assert embedding_text(chunk) == "# pkg/mod.py [module] L1-1\nx = 1"


def test_the_part_is_named_only_when_the_unit_was_split():
    assert "(part" not in embedding_text(make_chunk())
    assert embedding_text(make_chunk(part=2, part_count=3)).splitlines()[0] == (
        "# pkg/mod.py :: f [function] L3-4 (part 2/3)"
    )


def test_the_text_is_never_changed_whatever_it_looks_like():
    text = "    indented()\n\n\ttabbed()  # trailing   "
    chunk = make_chunk(start_line=1, end_line=3, text=text)

    assert embedding_text(chunk).endswith("\n" + text)


# --- class context ------------------------------------------------------------------


def test_a_method_names_its_class_on_one_line():
    source = b"class Api(\n    Base,\n    Mixin,\n):\n    def run(self):\n        pass\n"

    (method,) = [c for c in chunk_source(source, PATH) if c.kind is ChunkKind.METHOD]

    assert embedding_text(method).splitlines()[:2] == [
        "# pkg/mod.py :: Api.run [method] L5-6",
        "# in class Api( Base, Mixin, ):",
    ]


def test_a_class_header_lists_its_methods():
    source = b"class Api:\n    x = 1\n\n    def one(self): ...\n\n    async def two(self): ...\n"

    header = chunk_source(source, PATH)[0]

    assert header.kind is ChunkKind.CLASS_HEADER
    assert embedding_text(header).splitlines()[:2] == [
        "# pkg/mod.py :: Api [class_header] L1-2",
        "# methods: def one, async def two",
    ]


def test_a_class_without_methods_has_no_extra_line():
    (chunk,) = chunk_source(b"class Plain:\n    x = 1\n", PATH)

    assert embedding_text(chunk).splitlines()[0] == "# pkg/mod.py :: Plain [class] L1-2"
    assert embedding_text(chunk).splitlines()[1] == "class Plain:"


def test_the_code_between_methods_names_its_class():
    source = b"class A:\n    def f(self): ...\n\n    x = 1\n\n    def g(self): ...\n"

    block = [c for c in chunk_source(source, PATH) if c.kind is ChunkKind.CLASS_BLOCK][0]

    assert embedding_text(block).splitlines()[1] == "# in class A:"


# --- imports ----------------------------------------------------------------------------


def test_the_imports_the_chunk_uses_come_before_its_text():
    source = (
        b"import os\n"
        b"from fastapi import Depends, FastAPI\n"
        b"\n"
        b"def f(a=Depends(g)):\n"
        b"    return os.sep\n"
    )

    function = [c for c in chunk_source(source, PATH) if c.kind is ChunkKind.FUNCTION][0]

    assert embedding_text(function).splitlines() == [
        "# pkg/mod.py :: f [function] L4-5",
        "import os",
        "from fastapi import Depends",
        "def f(a=Depends(g)):",
        "    return os.sep",
    ]


def test_an_import_that_is_a_line_of_the_text_is_not_repeated():
    source = b"import os\nimport json\n\nx = os.sep + json.dumps(1)\n"

    (chunk,) = chunk_source(source, PATH)

    assert chunk.imports == ("import os", "import json")
    # Both imports are lines of the text already: only the header is added.
    assert embedding_text(chunk).splitlines() == [
        "# pkg/mod.py [module] L1-4",
        "import os",
        "import json",
        "",
        "x = os.sep + json.dumps(1)",
    ]


def test_only_the_lines_that_are_in_the_text_are_left_out():
    chunk = make_chunk(
        start_line=1,
        end_line=2,
        text="import os\nx = json.dumps(os.sep)",
        imports=("import os", "import json"),
        kind=ChunkKind.MODULE,
        qualname=None,
        context=PATH,
    )

    assert embedding_text(chunk).splitlines() == [
        "# pkg/mod.py [module] L1-2",
        "import json",
        "import os",
        "x = json.dumps(os.sep)",
    ]


# --- decorators ---------------------------------------------------------------------------


def test_decorators_are_added_to_later_parts_only():
    decorators = ('app.get("/x")', "cached")
    first = make_chunk(decorators=decorators)
    later = make_chunk(decorators=decorators, part=2, part_count=2)

    assert "@" not in embedding_text(first)
    assert embedding_text(later).splitlines() == [
        "# pkg/mod.py :: f [function] L3-4 (part 2/2)",
        '@app.get("/x")',
        "@cached",
        "def f():",
        "    pass",
    ]


def test_a_real_split_handler_repeats_its_decorator_on_the_later_parts():
    source = b"@app.get('/big')\ndef big(first: int, second: int):\n" + b"".join(
        b"    step_%d()\n" % i for i in range(30)
    )

    chunks = chunker.chunk_source(source, PATH, 120)

    assert len(chunks) > 2
    # On the first part the decorator is in the text and so appears once, not twice.
    assert embedding_text(chunks[0]).count("@app.get('/big')") == 1
    for later in chunks[1:]:
        assert embedding_text(later).splitlines()[1] == "@app.get('/big')"


def test_signature_docstring_routes_and_dependencies_are_not_repeated():
    source = (
        b'@app.get("/x")\ndef f(a=Depends(g)):\n    """Docstring that is long."""\n    return 1\n'
    )

    (chunk,) = chunk_source(source, PATH)

    assert chunk.routes and chunk.dependencies and chunk.docstring
    assert embedding_text(chunk).count("Docstring that is long.") == 1
    assert embedding_text(chunk).count('@app.get("/x")') == 1
