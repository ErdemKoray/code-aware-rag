import json
import subprocess
from datetime import UTC, datetime

import pytest

from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.metrics import MIXED, SOURCE
from coderag.eval.retrieval import judge
from coderag.eval.run import (
    RunError,
    find_run,
    from_json,
    git_state,
    load_run,
    new_run,
    render_run,
    save_run,
    to_json,
    with_free_id,
)
from coderag.index.store import Hit

NOW = datetime(2026, 12, 25, 10, 30, 12, 999, tzinfo=UTC)


def hit(path: str, name: str | None, start: int = 1, end: int = 5, score: float = 0.5) -> Hit:
    return Hit(score, f"{path}-{name}", path, name, "function", start, end, False, "text")


def question(name: str, kind: QuestionType, files: tuple[str, ...], symbol: str) -> GoldenQuestion:
    return GoldenQuestion(
        id=name,
        question=f"Where is {symbol} defined in the code base?",
        type=kind,
        expected_files=files,
        expected_symbols=(f"{files[0]}::{symbol}",),
    )


@pytest.fixture
def golden(tmp_path):
    path = tmp_path / "golden.jsonl"
    path.write_text('{"id": "q1"}\n', encoding="utf-8")
    return path


@pytest.fixture
def results():
    return [
        judge(
            question("q1", QuestionType.DEFINITION, ("fastapi/a.py",), "alpha"),
            [hit("x.py", "z"), hit("fastapi/a.py", "alpha", score=0.75)],
        ),
        judge(
            question("q2", QuestionType.MULTI_FILE, ("fastapi/b.py", "tests/test_b.py"), "beta"),
            [hit("tests/test_b.py", "test_beta"), hit("fastapi/c.py", None)],
        ),
        judge(question("q3", QuestionType.FLOW, ("fastapi/d.py",), "delta"), [hit("x.py", "z")]),
    ]


def make_run(results, golden, tmp_path, **changes):
    values = {
        "mode": "dense",
        "repository": "fastapi@abc123",
        "golden": golden,
        "settings": {"collection": "chunks_hybrid", "points": 5604, "dim": 1024},
        "query_cache": {"queries": 3, "cached": 1, "sent": 2, "tokens": 40},
        "project_root": tmp_path,
        "now": NOW,
    }
    return new_run(results, **{**values, **changes})


def test_a_run_keeps_the_ranks_the_judge_found(results, golden, tmp_path):
    run = make_run(results, golden, tmp_path)

    assert [q.id for q in run.questions] == ["q1", "q2", "q3"]
    assert [q.outcome.file_ranks for q in run.questions] == [(2,), (None, 1), (None,)]
    assert [q.source for q in run.questions] == [SOURCE, MIXED, SOURCE]
    assert run.metrics.hit_count(5) == 2 and run.metrics.questions == 3
    assert run.golden_questions == 3 and len(run.golden_sha256) == 64


def test_the_run_id_has_the_time_the_mode_and_the_commit(results, golden, tmp_path):
    run = make_run(results, golden, tmp_path)  # tmp_path is not a git repository

    assert run.created_at == "2026-12-25T10:30:12+00:00"
    assert run.run_id == "20261225-103012-dense-nogit"
    assert (run.commit, run.dirty) == ("unknown", False)


def test_the_json_round_trip_gives_the_same_run(results, golden, tmp_path):
    run = make_run(results, golden, tmp_path)

    again = from_json(to_json(run))

    assert again == run
    assert again.metrics == run.metrics
    assert json.loads(to_json(run))["code"] == {"commit": "unknown", "dirty": False}


def test_a_run_without_a_query_cache_round_trips(results, golden, tmp_path):
    run = make_run(results, golden, tmp_path, mode="sparse", query_cache=None)

    assert from_json(to_json(run)).query_cache is None


def test_saving_writes_the_json_and_the_report_and_loading_reads_them_back(
    results, golden, tmp_path
):
    run = make_run(results, golden, tmp_path)

    json_path, report_path = save_run(run, tmp_path / "reports" / "eval")

    assert json_path.name == "20261225-103012-dense-nogit.json"
    assert report_path.name == "20261225-103012-dense-nogit.md"
    assert load_run(json_path) == run
    assert report_path.read_text(encoding="utf-8") == render_run(run)
    assert b"\r" not in json_path.read_bytes() + report_path.read_bytes()


def test_a_run_is_found_by_path_by_name_and_by_the_start_of_its_id(results, golden, tmp_path):
    directory = tmp_path / "runs"
    first, _ = save_run(make_run(results, golden, tmp_path), directory)
    second, _ = save_run(make_run(results, golden, tmp_path, mode="sparse"), directory)

    assert find_run(str(first), directory) == first
    assert find_run(first.name, directory) == first
    assert find_run("20261225-103012-sparse", directory) == second
    with pytest.raises(RunError, match="matches several runs"):
        find_run("20261225", directory)
    with pytest.raises(RunError, match="no run 'nothing'"):
        find_run("nothing", directory)


def test_a_file_that_is_not_a_run_is_refused_with_its_name(tmp_path):
    broken = tmp_path / "x.json"
    broken.write_text('{"schema": 1}', encoding="utf-8")
    other = tmp_path / "y.json"
    other.write_text('{"schema": 99}', encoding="utf-8")
    text = tmp_path / "z.json"
    text.write_text("not json", encoding="utf-8")

    for path, message in (
        (broken, "not a saved evaluation run"),
        (other, "schema 99"),
        (text, "not a saved evaluation run"),
    ):
        with pytest.raises(RunError, match=message) as error:
            load_run(path)
        assert path.name in str(error.value)
    with pytest.raises(RunError, match="cannot be read"):
        load_run(tmp_path / "missing.json")


def test_the_report_has_the_summary_the_breakdowns_and_the_hits(results, golden, tmp_path):
    report = render_run(make_run(results, golden, tmp_path))

    assert report.startswith("# Retrieval evaluation: dense")
    assert "| Hit@5 | 2/3 (67%) |" in report and "| Hit@10 | 2/3 (67%) |" in report
    assert "| Recall@5 | 0.500 |" in report  # (1 + 1/2 + 0) / 3
    assert "| MRR | 0.500 |" in report  # (1/2 + 1 + 0) / 3
    assert "### By question type" in report and "| definition | 1 |" in report
    assert "### By where the answer is" in report and "| mixed | 1 |" in report
    assert "| q3 | flow | source | - | 0/1 | - |" in report
    assert "### q3: NOT found in top 10" in report
    assert "*  1  0.5000  tests/test_b.py:1-5  test_beta  [function]" in report
    assert "Query vectors: 3 (from the cache: 1, sent to the service: 2, tokens: 40)" in report
    assert "`fastapi@abc123`" in report and "- collection: `chunks_hybrid`" in report
    assert report.endswith("\n") and "\r" not in report


def git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def test_git_state_gives_the_commit_and_notices_changes_but_not_saved_runs(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "one")

    commit, dirty = git_state(tmp_path)
    assert len(commit) == 40 and not dirty

    runs = tmp_path / "reports" / "eval"
    runs.mkdir(parents=True)
    (runs / "run.json").write_text("{}", encoding="utf-8")
    assert git_state(tmp_path) == (commit, False)  # a saved run is not a change of the code

    (tmp_path / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert git_state(tmp_path) == (commit, True)


def test_a_repeat_within_the_same_second_gets_a_free_id(results, golden, tmp_path):
    directory = tmp_path / "runs"
    run = make_run(results, golden, tmp_path)
    assert with_free_id(run, directory) == run

    save_run(run, directory)
    second = with_free_id(run, directory)
    save_run(second, directory)
    third = with_free_id(run, directory)

    assert (second.run_id, third.run_id) == (run.run_id + "-2", run.run_id + "-3")
    assert load_run(directory / f"{second.run_id}.json").run_id == second.run_id
