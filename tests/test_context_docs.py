"""Documentation in the context of a question: the four ways it can enter, and what a request may
ask for itself (S23)."""

import json

import pytest
from fastapi.testclient import TestClient
from service_helpers import make_engine, service_env

from coderag.api.app import create_app
from coderag.context.docs import DOCS_BUDGET, docs_mode

README = b"# Guide\n\n## Install\n\nRun `pip install read-items`.\n\n## Design\n\nThe items.\n"
QUESTION = "where is read_items?"


@pytest.mark.parametrize(
    ("sources", "default", "mode"),
    [
        ("auto", "off", "off"),
        ("auto", "gate", "gate"),
        ("code", "share", "off"),
        ("docs", "off", "only"),
        ("all", "off", "share"),
    ],
)
def test_a_request_decides_and_auto_follows_the_settings(sources, default, mode):
    assert docs_mode(sources, default) == mode


@pytest.fixture
def settings(monkeypatch, tmp_path):
    made = service_env(monkeypatch, tmp_path)
    (tmp_path / "repo" / "README.md").write_bytes(README)
    return made


@pytest.fixture
def engine(settings):
    made = make_engine(settings)
    job = made.start_index(repo="repo")
    finished = made.jobs.wait(job.id, timeout=60)
    assert finished is not None and finished.state == "succeeded", finished
    assert finished.result["documents"]["sections"] > 0
    yield made
    made.close()


def pack(engine, mode: str, margin: float = 0.0, budget: int | None = None):
    engine.settings = engine.settings.model_copy(
        update={"context_docs": mode, "context_docs_margin": margin}
    )
    return engine.context(QUESTION, engine.context_params(budget=budget), repo="repo")


def paths(made) -> set[str]:
    return {part.path for part in made.parts}


def test_off_leaves_the_context_to_the_code(engine):
    assert not any(path.endswith(".md") for path in paths(pack(engine, "off")))


def test_share_packs_the_documentation_within_the_budget(engine):
    code = pack(engine, "off")

    both = pack(engine, "share")

    assert "README.md" in paths(both) and paths(code) <= paths(both)
    assert both.budget == code.budget and both.tokens <= both.budget
    assert [p.path for p in both.parts][-1] == "README.md"  # the code first


def test_extra_keeps_the_code_context_and_adds_to_it(engine):
    code = pack(engine, "off")

    both = pack(engine, "extra")

    assert both.parts[: len(code.parts)] == code.parts
    assert paths(both) - paths(code) == {"README.md"}
    assert both.budget == code.budget + DOCS_BUDGET


def test_the_gate_opens_only_for_documentation_clearly_nearer(engine):
    assert pack(engine, "gate", margin=-2.0).parts == pack(engine, "share").parts
    assert pack(engine, "gate", margin=2.0).parts == pack(engine, "off").parts


def test_the_api_searches_and_answers_from_the_sources_asked_for(engine):
    client = TestClient(create_app(engine))

    def found(sources):
        body = {"query": "read_items", "sources": sources, "limit": 4}
        hits = client.post("/repos/repo/search", json=body).json()["hits"]
        return [hit["path"].endswith(".md") for hit in hits]

    assert not any(found("auto")) and not any(found("code"))
    assert found("docs") and all(found("docs"))
    assert found("all")[:2] == [False, True]  # one of each in turn, the code first

    body = {"query": QUESTION, "sources": "docs"}
    context = client.post("/repos/repo/context", json=body).json()
    assert context["files"] == ["README.md"]

    streamed = client.post("/repos/repo/query", json={"question": QUESTION, "sources": "all"})
    trace = next(
        json.loads(block.split("data: ", 1)[1])
        for block in streamed.text.split("\n\n")
        if block.startswith("event: trace")
    )
    origins = {block["path"]: block["origin"] for block in trace["blocks"]}
    assert origins["README.md"] == "docs" and origins["app/main.py"] != "docs"

    lines = client.get("/repos/repo/code", params={"path": "README.md", "start": 3, "end": 5})
    assert lines.json()["lines"][0] == "## Install" and lines.json()["inside"] is None


def test_a_repository_without_documentation_has_none_to_give(monkeypatch, tmp_path):
    engine = make_engine(service_env(monkeypatch, tmp_path))
    try:
        job = engine.start_index(repo="repo")
        engine.jobs.wait(job.id, timeout=60)

        assert engine.search("read_items", limit=3, sources="docs", repo="repo") == []
        both = engine.context(QUESTION, engine.context_params(), sources="all", repo="repo")
        assert both.parts
    finally:
        engine.close()
