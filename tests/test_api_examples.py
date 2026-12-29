"""The recorded answers of the page: true to the questions, the checks and the code (S21)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from service_helpers import index_it, make_engine, service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.api.app import create_app
from coderag.api.examples import EXAMPLES, load_examples, record
from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.eval.golden import load_golden
from coderag.generate.citations import parse_citations
from coderag.generate.fake import FakeGenerator
from coderag.generate.prompt import PROMPT_VERSION
from coderag.service.errors import ServiceError

ROOT = Path(__file__).parents[1]
RECORDED = load_examples()["examples"]
each = pytest.mark.parametrize("item", RECORDED, ids=lambda item: item["slug"])


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return service_env(monkeypatch, tmp_path)


@pytest.fixture
def client(settings):
    """A service with no index, no repository worth reading and nothing left to spend."""
    engine = make_engine(settings.model_copy(update={"answer_daily_limit_usd": 0.0}))
    yield TestClient(create_app(engine))
    engine.close()


def test_the_recording_has_every_example_and_its_golden_question():
    golden = {q.id: q for q in load_golden(ROOT / "eval/golden.jsonl")}

    assert [item["slug"] for item in RECORDED] == [example.slug for example in EXAMPLES]
    for item, example in zip(RECORDED, EXAMPLES, strict=True):
        question = golden[example.golden_id]
        assert (item["question"], item["type"]) == (question.question, question.type)
        assert item["label"] == example.label
    assert len({item["type"] for item in RECORDED}) == 5  # every kind of question
    assert load_examples()["source"]["prompt_version"] == PROMPT_VERSION


@each
def test_a_recorded_answer_agrees_with_its_own_checks(item):
    found = parse_citations(item["text"])
    listed = item["sources"]["citations"]

    assert item["done"]["status"] == "ANSWERED" and found
    assert [(c.path, c.start, c.end) for c in found] == [
        (c["path"], c["start_line"], c["end_line"]) for c in listed
    ]
    places = [(b["path"], b["start_line"], b["end_line"]) for b in item["trace"]["blocks"]]
    assert places == [
        (b["path"], b["start_line"], b["end_line"]) for b in item["sources"]["blocks"]
    ]
    for citation in listed:
        inside = any(
            path == citation["path"] and a <= citation["start_line"] and citation["end_line"] <= b
            for path, a, b in places
        )
        assert inside == citation["valid"]
    assert sum(not c["valid"] for c in listed) == item["sources"]["invalid_citations"]
    assert "spent_today_usd" not in item["done"]


@each
def test_the_code_an_example_cites_is_in_the_clone(item):
    repo = ROOT / "data/repos/fastapi"
    if not repo.is_dir():
        pytest.skip("the FastAPI clone is not here")
    assert Settings(_env_file=None).fastapi_sha in load_examples()["source"]["revision"]
    for citation in item["sources"]["citations"]:
        lines = (repo / citation["path"]).read_text(encoding="utf-8").splitlines()
        assert 1 <= citation["start_line"] <= citation["end_line"] <= len(lines)


def test_examples_are_served_without_an_index_or_a_budget(client):
    listed = client.get("/repos/fastapi/examples").json()
    assert [item["slug"] for item in listed["examples"]] == [e.slug for e in EXAMPLES]
    assert all(set(item) == {"slug", "label", "type", "question"} for item in listed["examples"])

    for item in listed["examples"]:
        body = client.get(f"/repos/fastapi/examples/{item['slug']}").json()
        assert body["question"] == item["question"] and body["text"]
        assert body["trace"]["blocks"] and body["sources"]["citations"]


@pytest.mark.parametrize("slug", ["nope", "..%2fexamples", "g04"])
def test_an_unknown_example_is_404(client, slug):
    assert client.get(f"/repos/fastapi/examples/{slug}").status_code == 404


def test_recording_joins_the_stream_and_leaves_the_service_out(settings):
    engine = make_engine(settings)
    try:
        index_it(engine)
        kept = record(engine.ask("where is read_items?"))
    finally:
        engine.close()

    assert set(kept) == {"start", "trace", "text", "sources", "done"}
    assert kept["text"].startswith("The code is in")
    assert not set(kept["done"]) & {"paid_usd", "spent_today_usd", "from_cache"}


def test_a_failed_answer_is_not_recorded(settings):
    engine = make_engine(settings)  # no index
    try:
        with pytest.raises(ServiceError, match="no_index"):
            record(engine.ask("where is read_items?"))
    finally:
        engine.close()


def test_the_command_writes_the_file(settings, monkeypatch, tmp_path):
    engine = make_engine(settings)
    index_it(engine)
    engine.close()
    fake = FakeEmbedder(dim=settings.embedding_dim, model=settings.voyage_model)
    monkeypatch.setattr(cli, "make_embedder", lambda _settings: fake)
    monkeypatch.setattr(cli, "make_generator", lambda _settings, _model: FakeGenerator())
    output = tmp_path / "examples.json"
    golden = str(ROOT / "eval/golden.jsonl")

    result = CliRunner().invoke(
        cli.app, ["record-examples", "--output", str(output), "--golden", golden]
    )

    assert result.exit_code == 0, result.output
    written = json.loads(output.read_text(encoding="utf-8"))
    assert [item["slug"] for item in written["examples"]] == [e.slug for e in EXAMPLES]
    assert written["source"]["prompt_version"] == PROMPT_VERSION
