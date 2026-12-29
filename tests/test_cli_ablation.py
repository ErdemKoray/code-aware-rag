import json

import pytest
from test_cli_eval_answers import setup  # noqa: F401
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.eval.run import from_json
from coderag.rerank.base import Reranked, RerankStats

runner = CliRunner()


class Reverse:
    """A reranker that puts the candidates the other way round."""

    model = "rerank-3"

    def __init__(self) -> None:
        self.calls = 0
        self.stats = RerankStats()

    def rerank(self, query, documents):
        self.calls += 1
        return Reranked(scores=tuple(float(n) for n in range(len(documents))))


@pytest.fixture
def ablation(setup, monkeypatch, tmp_path):  # noqa: F811
    repo, golden, notes, _, made = setup
    monkeypatch.setenv("ABLATION_QDRANT_PATH", str(tmp_path / "qdrant_fixed"))
    monkeypatch.setenv("ABLATION_MANIFEST_PATH", str(tmp_path / "manifest_fixed.sqlite"))
    monkeypatch.setenv("RERANK_CACHE_PATH", str(tmp_path / "rerank.sqlite"))
    monkeypatch.setenv("QUERY_CACHE_PATH", str(tmp_path / "queries.sqlite"))
    reranker = Reverse()
    monkeypatch.setattr(cli, "make_reranker", lambda settings: reranker)

    # Unlike the `rag eval` tests, every configuration makes its generators anew: the answerer
    # and the judge are told apart by the order they are asked for in.
    state = {"count": 0}

    def make(settings, model):
        from coderag.generate.fake import FakeGenerator

        state["count"] += 1
        reply = None if state["count"] % 2 else json.dumps(SCORES)
        generator = FakeGenerator(model, reply=reply)
        made.generators.setdefault(model, []).append(generator)
        return generator

    monkeypatch.setattr(cli, "make_generator", make)

    def run(*options):
        return runner.invoke(
            app,
            ["ablation", "--golden", str(golden), "--notes", str(notes)]
            + ["--runs", str(tmp_path / "ablation"), "-o", str(tmp_path / "ablation.md")]
            + ["--commentary", str(tmp_path / "commentary.md"), *options],
            env={"REPO_PATH": str(repo)},
        )

    return run, tmp_path, made, reranker


SCORES = {
    "correctness": {"reason": "Right.", "score": 4},
    "groundedness": {"reason": "In context.", "score": 5},
    "citations": {"reason": "Fine.", "score": 3},
}


def asked(made) -> int:
    return sum(len(g.requests) for gs in made.generators.values() for g in gs)


def saved(tmp_path, key):
    return from_json((tmp_path / "ablation" / f"{key}.json").read_text(encoding="utf-8"))


def test_every_configuration_is_measured_and_reported(ablation):
    run, tmp_path, _, reranker = ablation
    (tmp_path / "commentary.md").write_text("## Findings\n\nWritten by hand.\n", encoding="utf-8")

    result = run()

    assert result.exit_code == 0, result.output
    report = (tmp_path / "ablation.md").read_text(encoding="utf-8")
    for heading in ("## Results", "## Control", "## What each step adds", "## Limits"):
        assert heading in report
    assert "Written by hand." in report and "2b. AST chunks, dense, budget filled" in report
    for key in ("1", "2", "3", "4", "5", "1b", "2b", "3b"):
        assert saved(tmp_path, key).answers is not None
    assert reranker.calls > 0


def test_fixed_size_chunks_have_their_own_index_and_the_main_one_is_left_alone(ablation):
    run, tmp_path, _, _ = ablation

    result = run("--configs", "1,4")

    assert result.exit_code == 0, result.output
    fixed, ast = saved(tmp_path, "1"), saved(tmp_path, "4")
    assert fixed.settings["collection"] == "chunks_fixed" and (tmp_path / "qdrant_fixed").is_dir()
    assert ast.settings["collection"] == "test_chunks"
    assert fixed.settings["points"] == 3  # one piece per small file
    assert ast.settings["points"] > 3
    assert {h.qualified_name for q in fixed.questions for h in q.hits} == {None}


def test_a_second_run_sends_nothing_and_writes_the_same_report(ablation):
    run, tmp_path, made, reranker = ablation
    assert run().exit_code == 0
    first = (tmp_path / "ablation.md").read_bytes()
    before, calls = asked(made), reranker.calls

    result = run()

    assert result.exit_code == 0, result.output
    assert (tmp_path / "ablation.md").read_bytes() == first
    assert before > 0 and asked(made) == before and reranker.calls == calls
    assert "Indexing" not in result.stderr and "paid for answers and judging: $0.0000" in (
        result.stdout
    )


def test_an_unknown_configuration_is_refused(ablation):
    run, *_ = ablation

    result = run("--configs", "9")

    assert result.exit_code == 2 and "unknown configuration" in result.stderr


def test_a_larger_index_than_allowed_is_refused_before_anything_is_sent(ablation):
    run, _, made, _ = ablation

    result = run("--configs", "1", "--max-embed-tokens", "1")

    assert result.exit_code == 2 and "--max-embed-tokens" in result.stderr
    assert asked(made) == 0
