import json

import pytest
from test_cli_ablation import SCORES, Reverse, asked
from test_cli_eval_answers import setup  # noqa: F401
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.eval.run import from_json
from coderag.generate.fake import FakeGenerator

runner = CliRunner()


@pytest.fixture
def heldout(setup, monkeypatch, tmp_path):  # noqa: F811
    repo, golden, notes, _, made = setup
    monkeypatch.setenv("RERANK_CACHE_PATH", str(tmp_path / "rerank.sqlite"))
    monkeypatch.setenv("QUERY_CACHE_PATH", str(tmp_path / "queries.sqlite"))
    reranker = Reverse()
    monkeypatch.setattr(cli, "make_reranker", lambda settings: reranker)
    state = {"count": 0}

    def make(settings, model):  # the answerer and the judge, in the order they are asked for
        state["count"] += 1
        reply = None if state["count"] % 2 else json.dumps(SCORES)
        generator = FakeGenerator(model, reply=reply)
        made.generators.setdefault(model, []).append(generator)
        return generator

    monkeypatch.setattr(cli, "make_generator", make)

    def run(*options):
        return runner.invoke(
            app,
            ["heldout", "--questions", str(golden), "--notes", str(notes)]
            + ["--runs", str(tmp_path / "runs"), "-o", str(tmp_path / "heldout.md")]
            + ["--commentary", str(tmp_path / "commentary.md"), *options],
            env={"REPO_PATH": str(repo)},
        )

    return run, tmp_path, made, reranker


def saved(tmp_path, key):
    return from_json((tmp_path / "runs" / f"{key}.json").read_text(encoding="utf-8"))


def test_the_four_settings_are_measured_and_the_rule_is_applied(heldout):
    run, tmp_path, _, reranker = heldout
    (tmp_path / "commentary.md").write_text("## Findings\n\nBy hand.\n", encoding="utf-8")

    result = run()

    assert result.exit_code == 0, result.output
    assert "chosen by the rule: A" in result.stdout  # the fake judge scores everything alike
    report = (tmp_path / "heldout.md").read_text(encoding="utf-8")
    for text in ("## The rule", "## Differences", "## Decision", "the defaults stay", "By hand."):
        assert text in report
    assert "## What a question costs" in report and "scored 2 times each" in report
    for key in "ABCD":
        answers = saved(tmp_path, key).answers
        assert answers is not None
        assert {len(record.judgements) for record in answers.records} == {2}
    assert reranker.calls > 0
    assert "rerank_latency_p50_ms" in saved(tmp_path, "C").settings
    assert "rerank_latency_p50_ms" not in saved(tmp_path, "A").settings


def test_a_second_run_of_the_held_out_questions_sends_nothing(heldout):
    run, tmp_path, made, reranker = heldout
    assert run().exit_code == 0
    first = (tmp_path / "heldout.md").read_bytes()
    before, calls = asked(made), reranker.calls

    result = run()

    assert result.exit_code == 0, result.output
    assert (tmp_path / "heldout.md").read_bytes() == first
    assert before > 0 and asked(made) == before and reranker.calls == calls
