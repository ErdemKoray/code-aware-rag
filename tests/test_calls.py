from functools import partial

import pytest

from coderag.chunking import chunker
from coderag.chunking.calls import CallCategory, FileCalls
from coderag.chunking.model import ChunkKind
from coderag.parsing.python import parse

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def file_calls(source: str) -> FileCalls:
    return FileCalls(parse(source.encode()).tree.root_node)


def names(source: str) -> list[str]:
    return [call.name for call in file_calls(source).calls]


def category_of(source: str, name: str) -> CallCategory:
    found = [call.category for call in file_calls(source).calls if call.name == name]
    assert len(found) == 1, (name, names(source))
    return found[0]


# --- how a callee is written -------------------------------------------------


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("foo(1)", ["foo"]),
        ("a.b.c(1)", ["a.b.c"]),
        ("self._build(x)", ["self._build"]),
        ("a.b(1).c(2)", ["a.b().c", "a.b"]),
        ("x[0](1)", ["x[]"]),
        ("x.y[0].z(1)", ["x.y[].z"]),
        ('", ".join(items)', ['"...".join']),
        ("(await client.get('/x')).json()", ["client.get().json", "client.get"]),
        ("(lambda: 1)()", ["<expr>"]),
        ("{'a': 1}.get('a')", ["<expr>.get"]),
        ("super().__init__()", ["super().__init__", "super"]),
        ("f(g(h(1)))", ["f", "g", "h"]),
    ],
)
def test_callee_as_written(code, expected):
    assert names(code + "\n") == expected


def test_a_multi_line_call_is_one_call_on_its_first_line():
    calls = file_calls("result = client.get(\n    '/x',\n    timeout=other(),\n)\n").calls

    assert [(c.line, c.name) for c in calls] == [(1, "client.get"), (3, "other")]


def test_comments_and_strings_make_no_calls():
    assert names("# call()\nx = 'call()'\n'''call()'''\n") == []


def test_calls_inside_f_strings_and_comprehensions_count():
    found = names("x = f'{fmt(a)}'\ny = [g(i) for i in h()]\n")

    assert sorted(found) == ["fmt", "g", "h"]


# --- what is left out ----------------------------------------------------------


def test_signature_and_decorator_calls_are_left_out_of_the_body_of_a_definition():
    source = (
        "@decorate(arg())\n"
        "def f(a=default(), b: Annotated[int, Doc('x')] = 1) -> Ret():\n"
        "    return work()\n"
    )

    assert names(source) == ["work"]


def test_base_classes_are_left_out_but_the_class_body_counts():
    source = "class A(Base(x), metaclass=Meta()):\n    field = make()\n"

    assert names(source) == ["make"]


def test_the_body_of_a_nested_function_counts_but_not_its_signature_or_decorators():
    source = (
        "def outer():\n"
        "    @route('/x')\n"
        "    def inner(a=default()):\n"
        "        return call_it()\n"
        "    return inner\n"
    )

    assert names(source) == ["call_it"]


# --- categories ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "name", "category"),
    [
        ("len(x)\n", "len", CallCategory.BUILTIN),
        ("dict.fromkeys(x)\n", "dict.fromkeys", CallCategory.BUILTIN),
        ("import json\njson.dumps(x)\n", "json.dumps", CallCategory.IMPORTED),
        ("from a import f\nf(x)\n", "f", CallCategory.IMPORTED),
        ("from a import B\nB.build(x)\n", "B.build", CallCategory.IMPORTED),
        ("def f():\n    import os\n    os.getcwd()\n", "os.getcwd", CallCategory.IMPORTED),
        ("def helper(): ...\nhelper(1)\n", "helper", CallCategory.MODULE_DEFINITION),
        ("class M: ...\nM.build()\n", "M.build", CallCategory.MODULE_DEFINITION),
        (
            "class A:\n    def f(self): ...\n    def g(self):\n        self.f()\n",
            "self.f",
            CallCategory.SELF_METHOD,
        ),
        (
            "class A:\n    @classmethod\n    def f(cls): ...\n    @classmethod\n"
            "    def g(cls):\n        cls.f()\n",
            "cls.f",
            CallCategory.SELF_METHOD,
        ),
        (
            "class A:\n    def g(self):\n        self.missing()\n",
            "self.missing",
            CallCategory.SELF_OTHER,
        ),
        (
            "class A:\n    def f(self): ...\n    def g(self):\n        self.client.f()\n",
            "self.client.f",
            CallCategory.SELF_OTHER,
        ),
        ("class B:\n    def g(self):\n        super().g()\n", "super().g", CallCategory.SUPER),
        ("def f(response):\n    response.json()\n", "response.json", CallCategory.INSTANCE),
        ("def f(callback):\n    callback()\n", "callback", CallCategory.LOCAL),
        ("def f():\n    def inner(): ...\n    inner()\n", "inner", CallCategory.LOCAL),
        ("def f():\n    client = make()\n    client.get()\n", "client.get", CallCategory.INSTANCE),
        ("handler = None\nhandler(1)\n", "handler", CallCategory.VARIABLE),
        ("client = make()\nclient.get('x')\n", "client.get", CallCategory.INSTANCE),
        ("a.b(1).c(2)\n", "a.b().c", CallCategory.CHAINED),
        ("x[0](1)\n", "x[]", CallCategory.OTHER),
        ('", ".join(x)\n', '"...".join', CallCategory.OTHER),
        ("mystery(1)\n", "mystery", CallCategory.UNKNOWN),
        ("mystery.run(1)\n", "mystery.run", CallCategory.UNKNOWN),
    ],
)
def test_call_categories(source, name, category):
    assert category_of(source, name) is category


def test_a_parameter_shadows_an_import_and_a_module_definition():
    source = "import json\n\ndef f(json):\n    json.dumps(1)\n"

    assert category_of(source, "json.dumps") is CallCategory.INSTANCE


def test_only_four_categories_count_as_resolved():
    resolved = {c for c in CallCategory if c.is_resolved}

    assert resolved == {
        CallCategory.BUILTIN,
        CallCategory.IMPORTED,
        CallCategory.MODULE_DEFINITION,
        CallCategory.SELF_METHOD,
    }


# --- on the chunks ---------------------------------------------------------------


def test_each_chunk_lists_the_calls_of_its_own_lines_once_in_order():
    source = (
        b"app = make_app()\n"
        b"setup()\n"
        b"\n"
        b"def one():\n"
        b"    first()\n"
        b"    second()\n"
        b"    first()\n"
        b"\n"
        b"class A:\n"
        b"    attr = field()\n"
        b"\n"
        b"    def method(self):\n"
        b"        return self.helper(len(self.items))\n"
    )

    chunks = chunk_source(source, PATH)

    assert [(c.kind, c.calls) for c in chunks] == [
        (ChunkKind.MODULE, ("make_app", "setup")),
        (ChunkKind.FUNCTION, ("first", "second")),
        (ChunkKind.CLASS_HEADER, ("field",)),
        (ChunkKind.METHOD, ("self.helper", "len")),
    ]


def test_the_parts_of_a_split_unit_list_their_own_calls():
    source = b"def f():\n    first()\n    second()\n    third()\n    first()\n"

    # 57 bytes in all: two parts, most evenly lines 1-3 (33 bytes) and 4-5 (23 bytes).
    chunks = chunker.chunk_source(source, PATH, 45)

    assert [(c.start_line, c.calls) for c in chunks] == [
        (1, ("first", "second")),
        (4, ("third", "first")),
    ]


def test_decorator_and_signature_calls_are_not_on_the_chunk():
    source = b"@app.get('/x')\ndef f(a=Depends(dep)):\n    return work()\n"

    (chunk,) = chunk_source(source, PATH)

    assert chunk.calls == ("work",)


def test_broken_and_empty_files_work():
    assert [c.calls for c in chunk_source(b"x = 1\n", PATH)] == [()]
    assert chunk_source(b"def f(:\n    g(\n", PATH)
