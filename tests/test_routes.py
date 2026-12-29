from functools import partial

import pytest

from coderag.adapters.python.fastapi import find_routes
from coderag.adapters.python.syntax import parse_file
from coderag.chunking import chunker
from coderag.chunking.model import ChunkKind, Route, route_of

chunk_source = partial(chunker.chunk_source, max_chunk_bytes=4_000)
PATH = "pkg/mod.py"


def routes(source: str) -> list[Route]:
    """All routes of a file, in source order."""
    return [route_of(found.fact) for found in find_routes(parse_file(source.encode(), PATH))]


def summary(found: list[Route]) -> list[tuple[str, str, str]]:
    return [(r.method, r.path, r.handler) for r in found]


# --- which decorators are routes ---------------------------------------------


@pytest.mark.parametrize(
    "verb", ["get", "put", "post", "delete", "options", "head", "patch", "trace"]
)
def test_http_method_decorators(verb):
    source = f'@app.{verb}("/items")\ndef read(): ...\n'

    assert summary(routes(source)) == [(verb.upper(), "/items", "read")]


def test_websocket_decorator():
    assert summary(routes('@app.websocket("/ws")\nasync def chat(ws): ...\n')) == [
        ("WEBSOCKET", "/ws", "chat")
    ]


def test_route_records_receiver_and_decorator_line():
    source = "x = 1\n\n@router.post('/users/', response_model=User)\nasync def create(): ...\n"

    (route,) = routes(source)

    assert route == Route(
        method="POST", path="/users/", handler="create", receiver="router", line=3
    )


@pytest.mark.parametrize(
    ("receiver", "expected"),
    [
        ("app", "app"),
        ("self.router", "self.router"),
        ("app.webhooks", "app.webhooks"),
        ("get_app()", "get_app()"),
    ],
)
def test_receiver_is_written_as_in_the_source(receiver, expected):
    (route,) = routes(f'@{receiver}.get("/")\ndef f(): ...\n')

    assert route.receiver == expected


@pytest.mark.parametrize(
    "decorator",
    [
        "@pytest.fixture",
        "@pytest.mark.parametrize('a', [1])",
        "@app.middleware('http')",
        "@app.exception_handler(ValueError)",
        "@app.on_event('startup')",
        "@get('/x')",  # no receiver
        "@app.get",  # not called
        "@app.route('/x')",  # Starlette's, not FastAPI's
        "@app.get()",  # no path
        "@app.get(PATH)",  # a variable
        "@app.get(f'/items/{index}')",  # an f-string
        "@app.get(b'/items')",  # bytes
        "@app.get(path=PATH)",
    ],
)
def test_other_decorators_are_no_routes(decorator):
    assert routes(f"{decorator}\ndef f(): ...\n") == []


def test_a_decorated_class_is_no_route():
    assert routes('@app.get("/x")\nclass A: ...\n') == []


# --- path --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argument", "expected"),
    [
        ('"/items"', "/items"),
        ("'/items'", "/items"),
        ('""', ""),
        ('"/a" "/b"', "/a/b"),
        ('path="/items"', "/items"),
        ('"/items/{item_id}", status_code=201', "/items/{item_id}"),
        ('response_model=X, path="/late"', "/late"),
    ],
)
def test_path_forms(argument, expected):
    (route,) = routes(f"@app.get({argument})\ndef f(): ...\n")

    assert route.path == expected


# --- api_route ---------------------------------------------------------------


def test_api_route_makes_a_route_per_method():
    source = '@app.api_route("/x", methods=["get", "POST"])\ndef f(): ...\n'

    assert summary(routes(source)) == [("GET", "/x", "f"), ("POST", "/x", "f")]


@pytest.mark.parametrize("methods", ['("GET",)', '{"GET"}'])
def test_api_route_methods_may_be_a_tuple_or_a_set(methods):
    assert summary(routes(f'@app.api_route("/x", methods={methods})\ndef f(): ...\n')) == [
        ("GET", "/x", "f")
    ]


def test_api_route_without_methods_is_get_as_in_fastapi():
    assert summary(routes('@app.api_route("/x")\ndef f(): ...\n')) == [("GET", "/x", "f")]


def test_api_route_uses_only_the_methods_it_can_read():
    source = '@app.api_route("/x", methods=["GET", method])\ndef f(): ...\n'

    assert summary(routes(source)) == [("GET", "/x", "f")]


@pytest.mark.parametrize("methods", ["[method]", "METHODS", "[]"])
def test_api_route_with_unreadable_methods_has_no_route(methods):
    assert routes(f'@app.api_route("/x", methods={methods})\ndef f(): ...\n') == []


# --- where they are ------------------------------------------------------------


def test_stacked_route_decorators_and_other_decorators():
    source = "@app.get('/a')\n@cached\n@app.get('/b')\n@app.post('/b')\ndef f(): ...\n"

    assert [(r.method, r.path, r.line) for r in routes(source)] == [
        ("GET", "/a", 1),
        ("GET", "/b", 3),
        ("POST", "/b", 4),
    ]


def test_routes_inside_functions_classes_and_conditions_are_found():
    source = (
        "def test_x():\n"
        "    app = FastAPI()\n"
        "\n"
        "    @app.get('/inner')\n"
        "    def inner(): ...\n"
        "\n"
        "class A:\n"
        "    @router.get('/method')\n"
        "    def handler(self): ...\n"
        "\n"
        "if flag:\n"
        "    @app.get('/conditional')\n"
        "    def maybe(): ...\n"
    )

    assert summary(routes(source)) == [
        ("GET", "/inner", "inner"),
        ("GET", "/method", "handler"),
        ("GET", "/conditional", "maybe"),
    ]


# --- on the chunks ---------------------------------------------------------------


def test_a_handler_chunk_carries_its_own_routes():
    source = (
        b"from fastapi import FastAPI\n"
        b"\n"
        b"app = FastAPI()\n"
        b"\n"
        b'@app.get("/items")\n'
        b"def read_items(): ...\n"
        b"\n"
        b"def helper(): ...\n"
    )

    chunks = chunk_source(source, PATH)

    assert [(c.kind, [r.path for r in c.routes]) for c in chunks] == [
        (ChunkKind.MODULE, []),
        (ChunkKind.FUNCTION, ["/items"]),
        (ChunkKind.FUNCTION, []),
    ]


def test_a_method_handler_carries_its_route_and_the_class_header_none():
    source = b'class Api:\n    prefix = 1\n\n    @router.post("/make")\n    def make(self): ...\n'

    chunks = chunk_source(source, PATH)

    assert {(c.kind, c.routes[0].handler if c.routes else None) for c in chunks} == {
        (ChunkKind.CLASS_HEADER, None),
        (ChunkKind.METHOD, "make"),
    }


def test_every_part_of_a_split_handler_carries_its_own_routes():
    source = b'@app.get("/big")\ndef big(first: int, second: int):\n' + b"".join(
        b"    step_%d()\n" % i for i in range(30)
    )

    chunks = chunker.chunk_source(source, PATH, 120)

    assert len(chunks) > 2
    assert {tuple(r.path for r in c.routes) for c in chunks} == {("/big",)}
    # The decorator is on line 1; later parts carry the route from outside their lines.
    assert [c.routes[0].line for c in chunks] == [1] * len(chunks)
    assert chunks[-1].start_line > 1


def test_a_route_declared_inside_a_split_unit_goes_to_the_part_that_holds_it():
    source = (
        b"def test_app():\n"
        b"    app = FastAPI()\n"
        b'    first = call("aaaaaaaaaaaaaaaaaaaa")\n'
        b'    second = call("bbbbbbbbbbbbbbbbbbbb")\n'
        b"\n"
        b'    @app.get("/inner")\n'
        b"    def inner(): ...\n"
        b"\n"
        b'    third = call("cccccccccccccccccccc")\n'
        b'    fourth = call("dddddddddddddddddddd")\n'
    )

    chunks = chunker.chunk_source(source, PATH, 100)

    holding = [c for c in chunks if c.routes]
    assert len(chunks) > 2
    assert len(holding) == 1
    assert holding[0].start_line <= 6 <= holding[0].end_line
    assert holding[0].routes[0].handler == "inner"


def test_the_route_of_a_nested_function_is_not_the_outer_functions_own():
    source = b'def outer():\n    @app.get("/inner")\n    def inner(): ...\n    return inner\n'

    (chunk,) = chunk_source(source, PATH)

    assert [(r.handler, r.line) for r in chunk.routes] == [("inner", 2)]


def test_a_route_inside_a_module_level_if_is_on_the_module_chunk():
    source = b'if flag:\n    @app.get("/maybe")\n    def maybe(): ...\n'

    (chunk,) = chunk_source(source, PATH)

    assert (chunk.kind, [r.path for r in chunk.routes]) == (ChunkKind.MODULE, ["/maybe"])


def test_broken_files_work():
    assert chunk_source(b'@app.get("/x"\ndef f(:\n', PATH)
