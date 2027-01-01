"""The Python adapter against the contract, and what plugs into it (S25)."""

import sqlite3
from collections.abc import Iterator
from dataclasses import replace

import pytest
from adapter_contract import OPTIONS, AdapterContract
from qdrant_client import QdrantClient
from test_adapter_basic import PlainReader

from coderag.adapters import registry
from coderag.adapters.contract import (
    ContractError,
    Extraction,
    FileReading,
    Links,
    Project,
    capabilities,
    check_adapter,
)
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.python.fastapi import FastApiExtractor
from coderag.adapters.python.syntax import PythonFile
from coderag.adapters.records import (
    ApiCall,
    Binding,
    Concept,
    Confidence,
    Endpoint,
    Extracted,
    Fact,
    Location,
    UrlPath,
)
from coderag.adapters.registry import MARKDOWN, PYTHON, adapter_for, link_all, projects_of
from coderag.chunking.calls import callee_name
from coderag.chunking.definition import literal_string
from coderag.embed.fake import FakeEmbedder
from coderag.graph.build import GraphBuilder, SourceFile
from coderag.graph.schema import create
from coderag.index.pipeline import index_chunks, select_chunks
from coderag.index.store import ChunkStore
from coderag.parsing.python import capture, compile_query, line_range

DEPS = '''\
"""What the routes depend on."""

from typing import Annotated

from fastapi import Depends


class Base:
    def close(self): ...


class Session(Base):
    def end(self):
        self.close()


def get_session():
    return Session()


def get_other_session():
    return Session()


SessionDep = Annotated[Session, Depends(get_session)]
OpenDep = Annotated[Session, Depends(nowhere)]
'''

STEPS = "\n".join(f"    total = total + len(str(limit * {n}))" for n in range(20))
MAIN = f"""\
from fastapi import APIRouter, Depends, FastAPI

from .deps import OpenDep, SessionDep, get_session

router = APIRouter(dependencies=[Depends(get_session)])


@router.get("/items/{{item_id}}")
def read_item(item_id: int, session: SessionDep):
    session.end()
    return item_id


@router.api_route("/items", methods=["GET", "POST"])
def items(session: OpenDep, limit: int = 10):
    total = 0
{STEPS}
    return total


try:
    from fast import dumps
except ImportError:

    def dumps(value): ...


app = FastAPI()
app.include_router(router, prefix="/api")


def count_items(session):
    return session.execute("SELECT count(*) FROM items")
"""


class TestPython(AdapterContract):
    make = PythonAdapter
    files = {"app/__init__.py": "", "app/deps.py": DEPS, "app/main.py": MAIN}
    edit = ("app/deps.py", DEPS.replace("Depends(get_session)", "Depends(get_other_session)"))
    derives = True

    def facts(self, concept: type[Fact]) -> list[Fact]:
        return [fact for fact in self.linked().facts if isinstance(fact, concept)]

    def test_a_route_with_two_methods_gives_two_endpoints(self) -> None:
        endpoints = [e for e in self.facts(Endpoint) if e.path.raw == "/items"]

        assert [e.method for e in endpoints] == ["GET", "POST"]
        assert len({e.id for e in endpoints}) == 2
        assert {e.handler.target for e in endpoints} == {"app/main.py::items"}
        assert all(e.request_type is None and e.response_type is None for e in endpoints)

    def test_a_dependency_through_an_alias_of_another_file_names_its_sources(self) -> None:
        [written] = [
            b
            for b in self.facts(Binding)
            if b.owner == "app/deps.py::<module>" and b.provider.name == "get_session"
        ]
        [derived] = [b for b in self.facts(Binding) if b.owner == "app/main.py::read_item"]

        assert derived.derived_from == ("app/deps.py::SessionDep", written.id)
        assert derived.provider.target == "app/deps.py::get_session"
        assert (derived.location.path, derived.location.start_line) == ("app/main.py", 9)

    def test_a_ring_that_leads_nowhere_stays_an_open_name(self) -> None:
        [derived] = [b for b in self.facts(Binding) if b.owner == "app/main.py::items"]

        assert derived.derived_from[0] == "app/deps.py::OpenDep"
        assert (derived.provider.name, derived.provider.resolution) == ("nowhere", "unknown")
        assert derived.provider.target is None

    def test_a_removed_file_leaves_its_importers_with_open_names(self) -> None:
        kept = [reading for reading in self.read_all() if reading.path != "app/deps.py"]
        links = self.linked(kept)

        [wide] = [b for b in links.facts if isinstance(b, Binding)]
        assert wide.provider.name == "get_session" and wide.provider.target is None
        assert all(row.target_path is None for row in links.imports if row.name == "SessionDep")


# --- a second framework in the same file ----------------------------------------------------------

_CALLS = compile_query("(call) @call")


class HttpxExtractor:
    """The least an extractor can be: `httpx.get("/users")` is a request."""

    name = "httpx"
    version = 1
    capabilities = frozenset({Concept.API_CALL})

    def extract(self, file: PythonFile) -> Extraction:
        found = []
        for call in capture(_CALLS, file.root).get("call", ()):
            client, _, method = callee_name(call.child_by_field_name("function")).partition(".")
            arguments = call.child_by_field_name("arguments").named_children
            if client == "httpx" and arguments:
                url = literal_string(arguments[0])
                fact = ApiCall(
                    location=Location(file.path, *line_range(call)),
                    framework=self.name,
                    confidence=Confidence.MEDIUM,
                    method=method.upper(),
                    path=None if url is None else UrlPath.of(url),
                    client="httpx",
                )
                found.append(Extracted(fact))
        return Extraction(tuple(found))

    def link(self, linker) -> tuple[Fact, ...]:
        return ()


PROXY = """\
import httpx
from fastapi import FastAPI

app = FastAPI()


@app.get("/users/{user_id}")
def read_user(user_id: int, url: str):
    httpx.post(url)
    return httpx.get("/people/{person_id}").json()
"""


def both() -> PythonAdapter:
    return PythonAdapter([FastApiExtractor(), HttpxExtractor()])


class TestPythonWithTwoExtractors(AdapterContract):
    make = both
    files = {**TestPython.files, "app/proxy.py": PROXY}
    edit = TestPython.edit
    derives = True


def without_facts(reading: FileReading) -> FileReading:
    chunks = tuple(replace(chunk, facts=()) for chunk in reading.chunks)
    return replace(reading, chunks=chunks, facts=())


def test_another_extractor_adds_its_facts_and_changes_nothing_else():
    alone = PythonAdapter().read(PROXY.encode(), "proxy.py", OPTIONS)
    reading = both().read(PROXY.encode(), "proxy.py", OPTIONS)

    assert [chunk.id for chunk in reading.chunks] == [chunk.id for chunk in alone.chunks]
    assert (reading.symbols, reading.references) == (alone.symbols, alone.references)
    assert [f for f in reading.facts if f.framework == "fastapi"] == list(alone.facts)
    calls = [f for f in reading.facts if f.framework == "httpx"]
    assert [(c.method, c.path and c.path.template) for c in calls] == [
        ("POST", None),
        ("GET", "/people/{}"),
    ]
    assert {c.owner for c in calls} == {"proxy.py::read_user"}


def test_the_language_adapter_knows_no_framework():
    adapter = PythonAdapter([])
    reading = adapter.read(PROXY.encode(), "proxy.py", OPTIONS)

    assert capabilities(adapter) == frozenset()
    assert without_facts(both().read(PROXY.encode(), "proxy.py", OPTIONS)).chunks == reading.chunks
    assert reading.facts == () and adapter.link(Project([reading])).facts == ()


def test_the_graph_keeps_only_what_it_has_tables_for(tmp_path):
    reading = both().read(PROXY.encode(), "proxy.py", OPTIONS)
    connection = create(tmp_path / "graph.sqlite")
    GraphBuilder(connection, [SourceFile("proxy.py", PROXY.encode(), False, reading)]).build()

    assert connection.execute("SELECT method, path FROM routes").fetchall() == [
        ("GET", "/users/{user_id}")
    ]
    connection.close()


# --- which adapter reads a file -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "adapter"),
    [
        ("app/main.py", PYTHON),
        ("docs/index.md", MARKDOWN),
        ("README.MD", MARKDOWN),
        ("main.zig", None),
        ("stubs/x.pyi", None),
        (".env", None),
    ],
)
def test_a_file_is_read_by_the_adapter_of_its_language(path, adapter):
    assert adapter_for(path) is adapter


class FromTheFuture(PlainReader):
    contract = "2.0"


class NewerMinor(PlainReader):
    contract = "1.7"


def test_an_adapter_of_another_major_version_is_refused():
    with pytest.raises(ContractError, match="plain-lines is written for version 2.0"):
        check_adapter(FromTheFuture())
    check_adapter(NewerMinor())


def test_two_extractors_of_one_name_are_refused():
    with pytest.raises(ContractError, match="used twice"):
        check_adapter(PythonAdapter([HttpxExtractor(), HttpxExtractor()]))


def test_every_adapter_links_its_own_files():
    readings = [
        PYTHON.read(DEPS.encode(), "app/deps.py", OPTIONS),
        MARKDOWN.read(b"# Title\n", "README.md", OPTIONS),
        PlainReader().read(b"const x = 1;\n", "main.zig", OPTIONS),
    ]
    units = projects_of(readings)

    assert [(adapter.name, len(unit.readings)) for adapter, unit in units] == [
        ("python-ast", 1),
        ("markdown-sections", 1),
    ]
    assert all((unit.root, unit.manifest) == ("", None) for _, unit in units)
    assert link_all(readings) == PYTHON.link(Project(readings[:1]))
    assert link_all(readings[1:]) == link_all([]) == Links()


def test_an_adapter_may_divide_its_files_and_is_handed_the_configuration(monkeypatch):
    class Divided(PlainReader):
        def configures(self, path: str) -> bool:
            return path.endswith("package.json")

        def units(self, own, configs):
            return [Project([one], one.path.partition("/")[0], configs=configs) for one in own]

    reader = Divided()
    monkeypatch.setattr(registry, "ADAPTERS", (*registry.CORE, reader))
    readings = [
        reader.read(b"x\n", "web/a.zig", OPTIONS),
        reader.read(b"x\n", "api/b.zig", OPTIONS),
        registry.config_reading("web/package.json", b"\xef\xbb\xbf{}"),
    ]

    units = [project for _, project in projects_of(readings)]

    assert registry.is_config("web/package.json") and not registry.is_config("web/a.zig")
    assert [(unit.root, len(unit.readings)) for unit in units] == [("web", 1), ("api", 1)]
    assert all(unit.configs == {"web/package.json": "{}"} for unit in units)
    assert link_all(readings) == Links()


def test_the_scope_adapters_reads_the_languages_it_always_did(monkeypatch):
    monkeypatch.setattr(registry, "ADAPTERS", (*registry.CORE, PlainReader()))
    assert adapter_for("a.py") is PYTHON and adapter_for("a.md") is MARKDOWN
    assert adapter_for("main.zig") is None


# --- a reading with nothing but chunks ------------------------------------------------------------


@pytest.fixture
def client(tmp_path) -> Iterator[QdrantClient]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


@pytest.fixture
def connection(tmp_path) -> Iterator[sqlite3.Connection]:
    connection = create(tmp_path / "graph.sqlite")
    yield connection
    connection.close()


def test_a_language_without_an_adapter_can_still_be_indexed(client, connection):
    source = "\n".join(f"pub fn f{n}() void {{\n    g({n});\n}}\n" for n in range(40)).encode()
    reading = PlainReader().read(source, "src/main.zig", OPTIONS)
    files = [SourceFile("src/main.zig", source, False, reading)]
    store = ChunkStore(client, "chunks", 8, "fake-embedder")
    store.ensure()

    result = index_chunks(select_chunks(files), FakeEmbedder(dim=8, model="fake-embedder"), store)
    GraphBuilder(connection, files).build()

    assert result.stored == len(reading.chunks) > 1
    assert connection.execute("SELECT path FROM files").fetchall() == [("src/main.zig",)]
    assert connection.execute("SELECT count(*) FROM symbols").fetchone() == (0,)
