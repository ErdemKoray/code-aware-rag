"""The calls of a front end and the endpoints that answer them, in the graph and in the coverage
report (S30)."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from graph_repo import write_repo
from test_linking import QuillAdapter
from test_scope_all import embedder, run  # noqa: F401  (the fixture)
from typer.testing import CliRunner

from coderag import cli, linking
from coderag.adapters import registry
from coderag.adapters.contract import ReadOptions
from coderag.api.app import create_app
from coderag.config import Settings
from coderag.generate.fake import FakeGenerator
from coderag.graph.api_links import linked_calls, report_calls
from coderag.graph.build import SourceFile, build_graph, graph_in_memory, read_repository
from coderag.graph.schema import open_graph
from coderag.graph.sync import graph_difference, sync_graph
from coderag.service.engine import Engine

SIZES = (500_000, 4_000)
NEW = ("api_call_candidates", "proxies", "api_links", "api_link_endpoints")
SHOP = {
    "server/main.py": """from fastapi import APIRouter, FastAPI

router = APIRouter(prefix="/users")


@router.get("")
def every_user():
    return []


@router.get("/{user_id}")
def one_user(user_id: int):
    return user_id


app = FastAPI()
app.include_router(router, prefix="/api")
""",
    "web/package.json": '{"name": "web"}',
    "web/vite.config.ts": 'export default { server: { proxy: { "/api": "http://back:8000" } } };\n',
    "web/src/api.ts": """async function request(path: string, method = "GET") {
  return fetch(path, { method });
}

export const users = () => request("/api/users");
export const user = (id: string) => request(`/api/users/${id}`);
export const save = () => request("/api/users", "POST");
export const gone = () => request("/api/gone");
export const stars = () => fetch("https://api.github.com/repos/a/b");
export const either = (all: boolean) => fetch(all ? "/api/users" : "/api/people");
""",
    "web/src/api.test.ts": 'it("works", () => fetch("/api/users"));\n',
}
SAID = [
    # line, method, path, what is said, the endpoints
    (2, "GET", None, "unmatched", "open", []),
    (5, "GET", "/api/users", "matched", None, [("GET", "/api/users", 6)]),
    (6, "GET", "/api/users/{id}", "matched", None, [("GET", "/api/users/{user_id}", 11)]),
    (7, "POST", "/api/users", "unmatched", "method", []),
    (8, "GET", "/api/gone", "unmatched", "missing", []),
    (9, "GET", "/repos/a/b", "unmatched", "external", []),
    (10, "GET", "/api/users", "matched", None, [("GET", "/api/users", 6)]),
]
NUMBERS = {
    "calls": 6,
    "matched": 3,
    "ambiguous": 0,
    "unmatched": 3,
    "reasons": {"external": 1, "method": 1, "missing": 1},
    "wrappers": 1,
    "in_tests": 1,
}


@pytest.fixture
def root(tmp_path) -> Path:
    for path, text in SHOP.items():
        file = tmp_path / "shop" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
    return tmp_path / "shop"


def files_of(root: Path) -> list[SourceFile]:
    return read_repository(root, *SIZES, "all")


def test_every_call_has_its_endpoint_or_a_reason(root, tmp_path):
    counts = build_graph(files_of(root), tmp_path / "g.sqlite")
    with closing(open_graph(tmp_path / "g.sqlite")) as graph:
        calls = linked_calls(graph)
        proxies = graph.execute("SELECT framework, prefix, target, host FROM proxies").fetchall()
        others = graph.execute("SELECT position, path FROM api_call_candidates").fetchall()

    assert calls is not None and counts["api_links"] == len(calls) == len(SAID) + 1
    assert [
        (
            c.line,
            c.method,
            c.url,
            c.status,
            c.reason,
            [(e.method, e.url, e.line) for e in c.endpoints],
        )
        for c in calls
        if not c.is_test
    ] == SAID
    assert {(c.path, c.is_test) for c in calls} == {
        ("web/src/api.ts", False),
        ("web/src/api.test.ts", True),
    }
    assert {e.path for c in calls for e in c.endpoints} == {"server/main.py"}
    assert {c.symbol for c in calls if c.line == 6} == {"user"}
    assert {c.through for c in calls if c.endpoints} == {linking.Through.PROXY}
    assert proxies == [("vite", "/api", "/api", "http://back:8000")]
    assert others == [(0, "/api/people")]  # the other case of the condition


def test_wrappers_and_tests_are_counted_apart(root):
    with closing(graph_in_memory(files_of(root))) as graph:
        calls = linked_calls(graph)
    assert calls is not None
    report = report_calls(calls)
    assert {name: getattr(report, name) for name in NUMBERS} == NUMBERS


def test_a_repository_that_calls_no_api_has_empty_tables(tmp_path):
    files = read_repository(write_repo(tmp_path / "repo"), *SIZES)
    with closing(graph_in_memory(files)) as graph:
        for table in NEW:
            assert graph.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
        assert linked_calls(graph) == []


def test_a_graph_of_version_4_can_be_read_and_says_nothing_of_calls(root, tmp_path):
    build_graph(files_of(root), tmp_path / "g.sqlite")
    with closing(sqlite3.connect(tmp_path / "g.sqlite")) as old:
        for table in reversed(NEW):
            old.execute(f"DROP TABLE {table}")
        old.execute("UPDATE meta SET value = '4' WHERE key = 'schema_version'")
        old.commit()
    with closing(open_graph(tmp_path / "g.sqlite")) as graph:
        assert linked_calls(graph) is None


def test_another_version_of_the_linker_builds_the_graph_again(root, tmp_path, monkeypatch):
    db, files = tmp_path / "g.sqlite", files_of(root)
    sync_graph(files, db)
    assert graph_difference(files, db).status == "unchanged"

    monkeypatch.setattr(linking, "VERSION", linking.VERSION + 1)
    found = graph_difference(files, db)

    assert found.status == "rebuilt" and found.links_outdated and not found.files_outdated
    assert "linked by another version" in cli._graph_line(found, dry=True)
    assert sync_graph(files, db).status == "rebuilt"
    assert sync_graph(files, db).status == "unchanged"


def test_an_adapter_of_an_invented_language_needs_no_change_here_either(monkeypatch):
    quill = QuillAdapter()
    monkeypatch.setattr(registry, "ADAPTERS", (*registry.ADAPTERS, quill))
    texts = {
        "site/page.quill": "wants GET /api/users/<x>\nwants GET /api/gone",
        "site/settings.quill": "forwards /api to /",
        "server/users.quill": "answers GET /users/<id>",
    }
    files = [
        SourceFile(path, text.encode(), False, quill.read(text.encode(), path, ReadOptions(4_000)))
        for path, text in texts.items()
    ]
    with closing(graph_in_memory(files)) as graph:
        calls = linked_calls(graph)
    assert calls is not None
    assert [(c.url, c.status, c.through, [e.url for e in c.endpoints]) for c in calls] == [
        ("/api/users/{x}", "matched", "proxy", ["/users/{id}"]),
        ("/api/gone", "unmatched", None, []),
    ]


# --- the coverage report --------------------------------------------------------------------------


@pytest.fixture
def shop(embedder, root) -> str:  # noqa: F811
    run("repo", "add", "web-shop", str(root), "--scope", "all")
    run("index", "--repo", "web-shop")
    return "web-shop"


def test_the_command_shows_the_calls(shop):
    table = run("repo", "coverage", shop).splitlines()
    assert [
        line.split() for line in table if line.startswith(("calls to", "matched", "unmat"))
    ] == [
        ["calls", "to", "an", "API", "6"],
        ["matched", "3"],
        ["unmatched:external", "1"],
        ["unmatched:method", "1"],
        ["unmatched:missing", "1"],
    ]
    assert "1 whose path is a parameter" in table[-2] + table[-1]
    assert json.loads(run("repo", "coverage", shop, "--json"))["calls"] == NUMBERS

    lines = run("repo", "coverage", shop, "--calls").splitlines()
    assert len(lines) == len(SAID) + 1
    called, answered = lines[3].split(" -> ")
    assert called.endswith("web/src/api.ts:6  GET /api/users/{id}")
    assert answered == "GET /api/users/{user_id} server/main.py:11 (proxy)"
    assert "GET https://api.github.com/repos/a/b" in lines[6]
    assert lines[1].startswith("unmatched:open") and lines[1].endswith("(parameter)")
    (only,) = run("repo", "coverage", shop, "--calls", "--reason", "missing").splitlines()
    assert "/api/gone" in only
    matched = json.loads(run("repo", "coverage", shop, "--calls", "--reason", "matched", "--json"))
    assert len(matched) == 4 and {call["status"] for call in matched} == {"matched"}


def test_a_scan_links_the_calls_of_the_source_as_it_is(embedder, root):  # noqa: F811
    run("repo", "add", "web-shop", str(root), "--scope", "all")
    (root / "web/src/api.ts").write_text('fetch("/api/users");\n', encoding="utf-8")

    (call, _) = run("repo", "coverage", "web-shop", "--scan", "--calls").splitlines()[::-1]

    assert call.startswith("matched") and "web/src/api.ts:1" in call
    assert embedder.sent == []
    result = CliRunner().invoke(cli.app, ["repo", "coverage", "web-shop", "--calls"])
    assert result.exit_code == 1  # nothing is recorded before the first index run


def test_the_api_shows_the_calls(shop, embedder):  # noqa: F811
    engine = Engine(Settings(_env_file=None), lambda _: embedder, lambda *_: FakeGenerator())
    with TestClient(create_app(engine)) as client:
        assert client.get(f"/repos/{shop}/coverage").json()["calls"] == NUMBERS
        calls = client.get(f"/repos/{shop}/coverage/calls").json()["calls"]
        assert len(calls) == len(SAID) + 1
        ambiguous = client.get(f"/repos/{shop}/coverage/calls", params={"status": "ambiguous"})
        assert ambiguous.json() == {"id": shop, "calls": []}
        (missing,) = client.get(
            f"/repos/{shop}/coverage/calls", params={"reason": "missing"}
        ).json()["calls"]
        assert (missing["path"], missing["line"], missing["url"]) == (
            "web/src/api.ts",
            8,
            "/api/gone",
        )
        bad = client.get(f"/repos/{shop}/coverage/calls", params={"reason": "other"})
        assert bad.status_code == 422
        assert client.get("/repos/none/coverage/calls").status_code == 404

        engine.settings_of(shop).graph_db_path.unlink()
        assert client.get(f"/repos/{shop}/coverage").json()["calls"] is None
        assert client.get(f"/repos/{shop}/coverage/calls").json()["code"] == "no_graph"
    engine.close()
