"""A repository of many languages, from the source folder to a context (S26): what is made of it,
where it goes, and above all that no secret in it leaves the machine or is kept."""

import json
import logging
from pathlib import Path

import pytest
from fake_secrets import FILES as SECRET_FILES
from fake_secrets import SECRETS, P
from fastapi.testclient import TestClient
from polyglot import CALLS, DEFINITIONS, ON_OBJECTS, ROOT
from service_helpers import DIM, MODEL
from typer.testing import CliRunner

from coderag import cli, redact, triage
from coderag.adapters import registry as readers
from coderag.adapters.registry import MARKDOWN, PYTHON, TYPESCRIPT, Layer, reader_for
from coderag.api.app import create_app
from coderag.config import Settings
from coderag.coverage import FileCoverage, Tier, cover
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.graph.schema import open_graph
from coderag.repos import Registry, index_warning, open_repo
from coderag.service.engine import Engine
from coderag.triage import Reason

# A YAML file that does not parse, with a secret over several lines: its end cannot be told.
UNSAFE = f"{{{{- if .Values.on }}}}\npassword: |\n  {P}unsafe\n  {P}lines\n{{{{- end }}}}\n  a: [\n"
EVERY_SECRET = (*SECRETS, f"{P}unsafe", f"{P}lines", "hunter2")


class Recording(FakeEmbedder):
    """Keeps what would have been sent to the embedding service."""

    def __init__(self) -> None:
        super().__init__(dim=DIM, model=MODEL)
        self.sent: list[str] = []

    def embed_documents(self, texts):
        self.sent += texts
        return super().embed_documents(texts)

    def embed_query(self, text):
        self.sent.append(text)
        return super().embed_query(text)


def run(*args: str) -> str:
    result = CliRunner().invoke(cli.app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def embedder(monkeypatch, tmp_path) -> Recording:
    for name in ("REPO_PATH", "QDRANT_COLLECTION", "DEFAULT_REPO", "QDRANT_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {
        "EMBEDDING_DIM": DIM, "VOYAGE_MODEL": MODEL, "API_ALLOWED_HOSTS": "testserver",
    }.items():  # fmt: skip
        monkeypatch.setenv(name, str(value))
    made = Recording()
    monkeypatch.setattr(cli, "make_embedder", lambda *args, **kwargs: made)
    return made


@pytest.fixture
def source(tmp_path) -> Path:
    root = tmp_path / "shop"
    files = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in ROOT.rglob("*") if p.is_file()}
    files |= {f"secret/{path}": text.encode() for path, text in SECRET_FILES.items()}
    files |= {"secret/deploy/chart.yaml": UNSAFE.encode(), ".env": f"A={P}url\n".encode()}
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return root


@pytest.fixture
def shop(embedder, source) -> Settings:
    run("repo", "add", "shop", str(source))
    run("index", "--repo", "shop")
    return open_repo(Settings(_env_file=None), "shop")


@pytest.fixture
def client(shop, embedder):
    engine = Engine(Settings(_env_file=None), lambda _: embedder, lambda *_: FakeGenerator())
    yield TestClient(create_app(engine))
    engine.close()


def recorded() -> dict[str, FileCoverage]:
    return {e.path: e for e in Registry.from_settings(Settings(_env_file=None)).coverage("shop")}


def stored(settings: Settings, collection: str) -> list[dict]:
    client = cli._open_client(settings)
    try:
        if not client.collection_exists(collection):
            return []
        points, _ = client.scroll(collection, limit=10_000, with_payload=True)
        return [dict(point.payload or {}) for point in points]
    finally:
        client.close()


# --- secrets --------------------------------------------------------------------------------------


def leaks(text: str) -> list[int]:
    """Which secrets are in a text: their places in the list, so a failure does not print one."""
    return [number for number, secret in enumerate(EVERY_SECRET) if secret in text]


def test_no_secret_is_sent_stored_or_written(embedder, source, tmp_path, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    said = run("repo", "add", "shop", str(source))
    said += run("index", "--repo", "shop", "--dry-run") + run("index", "--repo", "shop")
    said += run("repo", "coverage", "shop", "--files") + run("repo", "coverage", "shop", "--json")
    said += run("context", "the password of the database", "--repo", "shop", "--sources", "all")
    said += run("context", "database password", "--repo", "shop", "--sources", "sections")
    settings = open_repo(Settings(_env_file=None), "shop")

    assert any(redact.MASK in text for text in embedder.sent), "nothing was masked: a bad test"
    assert leaks("\n".join(embedder.sent)) == []
    payloads = [
        payload
        for name in (
            settings.qdrant_collection, settings.docs_collection, settings.sections_collection
        )
        for payload in stored(settings, name)
    ]  # fmt: skip
    assert payloads and leaks(json.dumps(payloads, ensure_ascii=False)) == []
    assert leaks(said) == []
    assert leaks(caplog.text) == []
    made = [p for p in tmp_path.rglob("*") if p.is_file() and not p.is_relative_to(source)]
    assert {"graph.sqlite", "manifest_sections.sqlite", "coderag.sqlite"} <= {p.name for p in made}
    for path in made:  # manifests, graph, caches, database, the index itself
        assert leaks(path.read_bytes().decode("utf-8", errors="replace")) == [], path.name


def test_a_file_whose_secret_cannot_be_masked_is_left_out_and_said(shop) -> None:
    files = recorded()
    chart = files["secret/deploy/chart.yaml"]
    assert (chart.tier, chart.reason, chart.chunks) == (Tier.EXCLUDED, Reason.SECRET, 0)
    assert files[".env"].reason is Reason.SECRET_FILE
    assert files["secret/docker-compose.yml"].masked >= 4
    assert files["docker-compose.yml"].masked == 0


def test_the_lines_behind_a_citation_are_masked_too(client) -> None:
    asked = {"path": "secret/tools/run.py", "start": 1, "end": 3}
    body = client.get("/repos/shop/code", params=asked).json()
    assert redact.MASK in body["lines"][1] and leaks(json.dumps(body)) == []
    asked = {"path": "secret/docker-compose.yml", "start": 1, "end": 7}
    assert redact.MASK in client.get("/repos/shop/code", params=asked).json()["lines"][5]
    for path in (".env", "secret/deploy/chart.yaml"):
        asked = {"path": path, "start": 1, "end": 1}
        assert client.get("/repos/shop/code", params=asked).status_code == 404


# --- what is made of it ---------------------------------------------------------------------------


def test_every_kind_goes_into_its_own_collection(shop) -> None:
    code = stored(shop, shop.qdrant_collection)
    docs = stored(shop, shop.docs_collection)
    sections = stored(shop, shop.sections_collection)

    assert {"section", "doc_section"}.isdisjoint(payload["kind"] for payload in code)
    assert {payload["kind"] for payload in docs} == {"doc_section"}
    assert {payload["kind"] for payload in sections} == {"section"}
    assert {"yaml", "json", "sql", "dockerfile"} <= {payload["language"] for payload in sections}
    assert set(DEFINITIONS) <= {payload["file_path"] for payload in code}
    assert "tools/seed.py" in {payload["file_path"] for payload in code}


def test_the_graph_holds_the_calls_of_every_language(shop) -> None:
    with open_graph(shop.graph_db_path) as graph:
        found = set(
            graph.execute(
                "SELECT a.qualname, b.qualname FROM calls c JOIN symbols a ON a.id = c.caller_id"
                " JOIN symbols b ON b.id = c.target_id"
            )
        )
        read_by = dict(
            graph.execute("SELECT f.path, r.reader FROM readers r JOIN files f ON f.id = r.file_id")
        )
    graph.close()
    assert found >= CALLS - ON_OBJECTS
    assert read_by["tools/seed.py"] == "python-ast" and read_by["web/src/App.tsx"]


def test_a_second_run_has_nothing_to_do(shop, embedder) -> None:
    before = len(embedder.sent)
    said = run("index", "--repo", "shop")
    assert len(embedder.sent) == before and "graph:   up to date" in said


def test_sections_enter_a_context_only_when_asked_for(client) -> None:
    def kinds(sources: str | None) -> set[str]:
        body = {"query": "services compose volumes orders"} | (
            {"sources": sources} if sources else {}
        )
        answer = client.post("/repos/shop/context", json=body)
        assert answer.status_code == 200, answer.text
        return {
            next(iter(Path(block["path"]).suffixes[-1:]), "") for block in answer.json()["blocks"]
        }

    asked = kinds("sections")
    assert asked & {".yml", ".yaml", ".json", ".sql"} and not asked & {".py", ".ts", ".md"}
    for sources in (None, "auto", "code", "docs", "all"):
        assert not kinds(sources) & {".yml", ".yaml", ".json", ".sql"}
    found = client.post(
        "/repos/shop/search", json={"query": "CREATE TABLE orders", "sources": "sections"}
    ).json()
    assert found["hits"][0]["path"].endswith(".sql")


def test_no_docs_leaves_the_sections_as_they_are(shop, source) -> None:
    before = stored(shop, shop.sections_collection)
    (source / "docker-compose.yml").write_text("changed: 1\n", encoding="utf-8")
    (source / "new.yaml").write_text("a: 1\n", encoding="utf-8")
    run("index", "--repo", "shop", "--no-docs")

    def ids(payloads: list[dict]) -> set[str]:
        return {payload["chunk_id"] for payload in payloads}

    assert ids(stored(shop, shop.sections_collection)) == ids(before)
    assert recorded()["docker-compose.yml"].chunks == 1
    assert recorded()["new.yaml"].reason is Reason.NOT_INDEXED


def test_removing_the_repository_removes_its_sections(shop, tmp_path) -> None:
    run("repo", "remove", "shop", "--yes")
    assert stored(shop, shop.sections_collection) == []
    assert not shop.sections_manifest_path.exists()


# --- the layers and the scope ---------------------------------------------------------------------


def test_a_generic_reader_never_takes_a_file_from_an_adapter(monkeypatch) -> None:
    class Greedy:
        def claims(self, path: str) -> bool:
            return True

    assert reader_for("a.py") == (Layer.ADAPTER, PYTHON)
    assert reader_for("a.md") == (Layer.ADAPTER, MARKDOWN)
    layers = [(layer, (Greedy(), *all_)) if layer is not Layer.ADAPTER else (layer, all_)
              for layer, all_ in readers._LAYERS]  # fmt: skip
    monkeypatch.setattr(readers, "_LAYERS", tuple(layers))
    assert reader_for("a.py") == (Layer.ADAPTER, PYTHON)
    assert reader_for("a.ts") == (Layer.ADAPTER, TYPESCRIPT)
    assert reader_for("a.go")[0] is Layer.BASIC


def test_python_is_read_as_before_in_the_wide_scope(source) -> None:
    narrow = {e.path: e.adapter for e in cover(source, 500_000) if e.tier is Tier.CODE}
    wide = {e.path: e.adapter for e in cover(source, 500_000, "all")}
    assert narrow and all(wide[path] == name for path, name in narrow.items())


def test_the_scope_adapters_reads_what_it_always_did(embedder, source) -> None:
    run("repo", "add", "shop", str(source), "--scope", "adapters")
    run("index", "--repo", "shop")
    settings = open_repo(Settings(_env_file=None), "shop")
    files = recorded()
    assert stored(settings, settings.sections_collection) == []
    assert files["web/src/api.ts"].reason is Reason.UNSUPPORTED_LANGUAGE
    assert {e.adapter for e in files.values() if e.adapter} == {"python-ast", "markdown-sections"}
    assert "typescript" in run("repo", "coverage", "shop")  # the report names it all the same


def test_an_unknown_scope_is_refused(embedder, source) -> None:
    result = CliRunner().invoke(cli.app, ["repo", "add", "shop", str(source), "--scope", "some"])
    assert result.exit_code == 2 and "--scope must be one of" in result.output


@pytest.mark.parametrize("part", [redact, triage])
def test_other_rules_make_the_index_stale(shop, monkeypatch, part) -> None:
    assert index_warning(shop) is None
    monkeypatch.setattr(part, "VERSION", part.VERSION + 1)
    warning = index_warning(shop)
    assert warning is not None and "yaml-sections" in warning and "basic-go" in warning
    run("index", "--repo", "shop")
    assert index_warning(open_repo(Settings(_env_file=None), "shop")) is None


# --- the report -----------------------------------------------------------------------------------


def test_the_report_names_language_layer_and_reason(shop, client) -> None:
    shown = json.loads(run("repo", "coverage", "shop", "--json"))
    rows = {row["language"]: row for row in shown["languages"]}

    assert rows["python"]["adapter"] == rows["python"]["files"] == 2
    assert rows["csharp"]["adapter"] == rows["csharp"]["files"] == 4
    assert rows["yaml"]["sections"] == rows["yaml"]["files"] - 1  # the one with the secret
    assert rows["yaml"]["masked"] > 5
    assert shown["reasons"] == {"data": 2, "secret": 1, "secret_file": 1}
    assert shown["files"] == len(recorded()) == sum(row["files"] for row in rows.values())

    body = client.get("/repos/shop/coverage").json()
    parts = ("files", "folders", "languages", "reasons", "calls")
    assert {key: body[key] for key in parts} == shown
    assert body["entries"] is None
    everything = client.get("/repos/shop/coverage", params={"entries": True}).json()["entries"]
    assert len(everything) == shown["files"]
    [only] = client.get("/repos/shop/coverage", params={"reason": "secret"}).json()["entries"]
    assert (only["path"], only["layer"]) == ("secret/deploy/chart.yaml", "excluded")
    assert client.get("/repos/none/coverage").status_code == 404

    table = run("repo", "coverage", "shop")
    assert "language" in table and "csharp" in table and "excluded:secret" in table
    status = client.get("/repos/shop").json()
    assert status["scope"] == "all" and status["sections_points"] > 0


def test_the_report_before_an_index(embedder, source) -> None:
    run("repo", "add", "shop", str(source))
    result = CliRunner().invoke(cli.app, ["repo", "coverage", "shop"])
    assert result.exit_code == 1 and "--scan" in result.output
    assert "secret_file" in run("repo", "coverage", "shop", "--scan")
    assert embedder.sent == [] and recorded() == {}  # nothing was sent or kept
