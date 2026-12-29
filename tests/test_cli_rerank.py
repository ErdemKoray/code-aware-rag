import json
from collections.abc import Sequence

import pytest
from index_helpers import APP, HELPERS, TESTS
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import MissingSettingError
from coderag.embed.fake import FakeEmbedder
from coderag.rerank.base import Reranked, RerankStats

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"

QUESTIONS = [
    {
        "id": "q1",
        "question": "Where is the function that lists the items defined?",
        "type": "definition",
        "expected_files": ["app/main.py"],
        "expected_symbols": ["app/main.py::read_items"],
    },
    {
        "id": "q2",
        "question": "Which helper shouts a text out loud?",
        "type": "how_it_works",
        "expected_files": ["app/helpers.py"],
        "expected_symbols": ["app/helpers.py::shout"],
    },
]


class Reverser:
    """A reranker that turns the order of the candidates round, and remembers what it was asked."""

    model = "rerank-fake"

    def __init__(self) -> None:
        self.stats = RerankStats()
        self.asked: list[tuple[str, list[str]]] = []

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        self.asked.append((query, list(documents)))
        self.stats.tokens += 5
        count = len(documents)
        return Reranked(
            scores=tuple(float(position) for position in range(count)), tokens=5, seconds=0.125
        )


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    monkeypatch.setenv("RERANK_MODEL", "rerank-fake")
    monkeypatch.delenv("RERANK_ENABLED", raising=False)
    monkeypatch.setenv("RERANK_DOCUMENT", "text")
    fake = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
    reranker = Reverser()
    monkeypatch.setattr(cli, "make_reranker", lambda settings: reranker)
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    golden = tmp_path / "golden.jsonl"
    golden.write_text("".join(json.dumps(q) + "\n" for q in QUESTIONS), encoding="utf-8")
    assert runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)}).exit_code == 0
    return repo, golden, tmp_path / "runs", reranker, fake


def names(output: str) -> list[str]:
    return [line.split()[3] for line in output.strip().splitlines()]


def forbid_the_reranker(monkeypatch):
    def none(settings):
        raise AssertionError("the reranking service must not be touched")

    monkeypatch.setattr(cli, "make_reranker", none)


# --- rag search -------------------------------------------------------------------------------


def test_search_does_not_rerank_unless_asked(setup, monkeypatch):
    forbid_the_reranker(monkeypatch)

    result = runner.invoke(app, ["search", "list the items read_items"])

    assert result.exit_code == 0, result.output


def test_rerank_reads_the_candidates_and_puts_them_in_the_order_of_its_scores(setup):
    reranker = setup[3]
    plain = runner.invoke(app, ["search", "list the items read_items", "-n", "4"])

    result = runner.invoke(
        app, ["search", "list the items read_items", "-n", "4", "--rerank", "--candidates", "4"]
    )

    assert result.exit_code == 0, result.output
    (query, documents), *_ = reranker.asked
    assert query == "list the items read_items" and len(documents) == 4
    assert names(result.output) == list(reversed(names(plain.output)))  # the last scores highest


def test_the_candidates_are_the_fused_results_and_the_limit_cuts_after_reranking(setup):
    reranker = setup[3]

    result = runner.invoke(
        app, ["search", "list the items read_items", "-n", "2", "--rerank", "--candidates", "5"]
    )

    assert result.exit_code == 0, result.output
    assert len(reranker.asked[0][1]) == 5 and len(result.output.strip().splitlines()) == 2


def test_the_rerank_setting_turns_it_on_and_no_rerank_turns_it_off(setup, monkeypatch):
    monkeypatch.setenv("RERANK_ENABLED", "true")
    monkeypatch.setenv("RERANK_CANDIDATES", "3")
    reranker = setup[3]

    on = runner.invoke(app, ["search", "list the items read_items", "-n", "3"])
    off = runner.invoke(app, ["search", "list the items read_items", "-n", "3", "--no-rerank"])

    assert on.exit_code == 0 and off.exit_code == 0
    assert len(reranker.asked) == 1 and len(reranker.asked[0][1]) == 3


def test_the_text_the_reranker_reads_is_the_text_of_the_chunk_by_default(setup):
    reranker = setup[3]

    runner.invoke(app, ["search", "shout", "-n", "3", "--rerank", "--candidates", "3"])

    assert any("def shout" in document for document in reranker.asked[0][1])


def test_the_embedding_text_mode_gives_the_reranker_the_header_and_context(setup, monkeypatch):
    monkeypatch.setenv("RERANK_DOCUMENT", "embedding")
    monkeypatch.setenv("REPO_PATH", str(setup[0]))
    reranker = setup[3]

    result = runner.invoke(app, ["search", "shout", "-n", "3", "--rerank", "--candidates", "3"])

    assert result.exit_code == 0, result.output
    documents = reranker.asked[0][1]
    assert all(document.startswith("# ") for document in documents)  # the header line of each
    assert any("def shout" in document for document in documents)


def test_debug_shows_where_each_result_stood_before(setup):
    result = runner.invoke(
        app, ["search", "read_items", "--debug", "--rerank", "--candidates", "3", "-n", "3"]
    )

    assert result.exit_code == 0, result.output
    header, *rows = result.output.strip().splitlines()
    assert "rerank" in header and "before" in header and "dense" in header
    assert len(rows) == 3 and all("(" in row for row in rows)


def test_rerank_needs_the_hybrid_search(setup):
    for flag in ("--dense-only", "--sparse-only"):
        result = runner.invoke(app, ["search", "read_items", flag, "--rerank"])

        assert result.exit_code == 2 and "hybrid" in result.output


def test_candidates_must_cover_the_limit(setup):
    result = runner.invoke(
        app, ["search", "read_items", "--rerank", "--candidates", "3", "--limit", "5"]
    )

    assert (
        result.exit_code == 2 and "--candidates (3) must be at least --limit (5)" in result.output
    )


def test_a_missing_key_is_reported_before_the_query_is_embedded(setup, monkeypatch):
    fake = setup[4]

    def refuse(settings):
        raise MissingSettingError("VOYAGE_API_KEY is not set; add it to .env")

    monkeypatch.setattr(cli, "make_reranker", refuse)
    before = fake.stats.calls

    result = runner.invoke(app, ["search", "read_items", "--rerank"])

    assert result.exit_code == 2 and "VOYAGE_API_KEY" in result.output
    assert fake.stats.calls == before


# --- rag eval ---------------------------------------------------------------------------------


def run_eval(setup, *options, mode="hybrid"):
    repo, golden, runs, *_ = setup
    return runner.invoke(
        app,
        ["eval", "--mode", mode, "--golden", str(golden)] + ["--runs", str(runs), *options],
        env={"REPO_PATH": str(repo)},
    )


def saved(runs):
    return sorted(runs.glob("*.json"), key=lambda p: (len(p.name), p.name))


def test_a_reranked_run_is_saved_with_its_model_candidates_and_cost(setup):
    result = run_eval(setup, "--rerank", "--candidates", "10")

    assert result.exit_code == 0, result.output
    assert "2 questions, hybrid-rerank" in result.output
    assert "rerank calls: 0 from the cache, 2 sent (10 tokens)" in result.output
    (path,) = saved(setup[2])
    data = json.loads(path.read_text(encoding="utf-8"))
    settings = data["settings"]
    assert data["mode"] == "hybrid-rerank" and "hybrid-rerank" in path.name
    assert (settings["rerank_model"], settings["rerank_candidates"]) == ("rerank-fake", 10)
    assert settings["rerank_document"] == "text" and settings["rrf_k"] == 10
    assert (settings["rerank_calls"], settings["rerank_sent"], settings["rerank_tokens"]) == (
        2,
        2,
        10,
    )
    assert settings["rerank_latency_p50_ms"] == 125.0 and settings["rerank_call_tokens_total"] == 10


def test_a_second_reranked_run_sends_nothing_and_gives_the_same_hits(setup, monkeypatch):
    first = run_eval(setup, "--rerank", "--candidates", "10")
    forbid_the_reranker(monkeypatch)

    second = run_eval(setup, "--rerank", "--candidates", "10")

    assert first.exit_code == 0 and second.exit_code == 0, second.output
    assert "rerank calls: 2 from the cache, 0 sent (0 tokens)" in second.output
    one, two = (json.loads(p.read_text(encoding="utf-8")) for p in saved(setup[2]))
    assert one["questions"] == two["questions"]
    assert two["settings"]["rerank_latency_p50_ms"] == 125.0  # the original call's seconds


def test_the_reranker_changes_the_order_of_a_run(setup):
    plain = run_eval(setup)
    reranked = run_eval(setup, "--rerank", "--candidates", "10")

    assert plain.exit_code == 0 and reranked.exit_code == 0
    plain_run, reranked_run = (json.loads(p.read_text(encoding="utf-8")) for p in saved(setup[2]))
    assert plain_run["mode"] == "hybrid" and "rerank_model" not in plain_run["settings"]
    first = [hit["path"] for hit in plain_run["questions"][0]["hits"]]
    second = [hit["path"] for hit in reranked_run["questions"][0]["hits"]]
    assert sorted(first) == sorted(second) and first != second


def test_rerank_in_a_run_needs_the_hybrid_mode_and_enough_candidates(setup):
    not_hybrid = run_eval(setup, "--rerank", mode="dense")
    too_few = run_eval(setup, "--rerank", "--candidates", "5")

    assert not_hybrid.exit_code == 2 and "use --mode hybrid" in not_hybrid.output
    assert too_few.exit_code == 2 and "at least 10" in too_few.output
    assert saved(setup[2]) == []


def test_the_rerank_setting_does_not_touch_the_other_modes(setup, monkeypatch):
    monkeypatch.setenv("RERANK_ENABLED", "true")
    forbid_the_reranker(monkeypatch)

    result = run_eval(setup, mode="dense")

    assert result.exit_code == 0, result.output
