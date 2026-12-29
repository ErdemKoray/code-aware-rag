import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from coderag.cli import app
from coderag.config import Settings
from coderag.eval.markdown import TIMINGS_END, TIMINGS_START, strip_timings
from coderag.eval.phase1 import Phase1, measure, measure_timings, render_report

runner = CliRunner()
REPORT = Path(__file__).resolve().parents[1] / "reports" / "phase1.md"
SIZES = {"max_file_size_bytes": 500_000, "max_chunk_bytes": 4_000}

MAIN = '''\
"""The app."""
import json
from fastapi import Depends, FastAPI

app = FastAPI()


def get_db():
    return json.dumps({})


@app.get("/items")
def read(db=Depends(get_db)):
    """Read."""
    return helper(db)


class Api:
    def make(self):
        return self.run()

    def run(self):
        pass
'''
TEST = "from app.main import read\n\n\ndef test_read():\n    assert read(1) is None\n"


@pytest.fixture
def repo(tmp_path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(MAIN, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text(TEST, encoding="utf-8")
    (tmp_path / "docs_src").mkdir()
    (tmp_path / "docs_src" / "tutorial.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def run_measure(root: Path) -> Phase1:
    return measure(root, tag="0.0.1", sha="abc123", **SIZES)


# --- measuring ----------------------------------------------------------------------------------


def test_measure_counts_files_chunks_and_metadata(repo):
    result = run_measure(repo)

    assert (result.included, result.included_tests) == (2, 1)
    assert result.pruned_dirs == ("docs_src",)
    assert result.excluded == {"symlink": 0, "gitignored": 0, "too_large": 0, "unreadable": 0}
    assert result.parse_agreement["valid for both"] == 2
    # app/main.py: module, get_db, read, the header of Api, two methods; the test file: a module
    # chunk and one function.
    assert result.kind_counts["function"] == (2, 1)
    assert result.kind_counts["method"] == (2, 0)
    assert result.kind_counts["class_header"] == (1, 0)
    assert result.chunks == sum(sum(v) for v in result.kind_counts.values())
    assert result.fields["docstring"] == (2, 0)  # the module and read()
    assert result.routes == {"GET": 1}
    assert result.route_chunks == 1
    assert result.dependencies == {"default": 1}
    assert result.dependency_kinds == {"Depends": 1}
    assert result.dependency_chunks == 1
    assert result.git is None  # no .git in the directory


def test_measure_checks_the_guarantees_and_the_ast_comparison(repo):
    result = run_measure(repo)

    assert set(result.invariants.values()) == {0}
    assert [c.name for c in result.checks][:2] == ["parse", "definitions"]
    assert all(c.mismatches == [] for c in result.checks)
    # Nothing in the sample is defined under an if or a try, so that check has nothing to compare.
    assert [c.name for c in result.checks if c.compared == 0] == ["conditional_definitions"]


def test_measure_classifies_calls_by_group(repo):
    result = run_measure(repo)

    # Source: FastAPI() and json.dumps() (imported), helper() (nowhere), self.run() (own method).
    # The route decorator and the Depends() default are not calls of the body.
    assert result.calls["source"] == {"imported": 2, "unknown": 1, "self_method": 1}
    assert result.calls["test"] == {"imported": 1}  # read(1), imported from the app
    assert result.calls["all"] == {"imported": 3, "unknown": 1, "self_method": 1}


def test_a_directory_without_python_files_gives_an_empty_report(tmp_path):
    result = run_measure(tmp_path)
    report = render_report(result)

    assert (result.included, result.chunks) == (0, 0)
    assert report.startswith("# Phase 1 report")
    assert "0.0%" in report


def test_the_git_comparison_counts_tracked_files_in_pruned_directories(repo):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)

    result = run_measure(repo)

    assert result.git is not None
    assert (result.git.tracked, result.git.in_pruned_dirs) == (3, 1)
    assert (result.git.only_scan, result.git.only_git) == (0, 0)


def test_the_git_comparison_shows_a_file_git_does_not_track(repo):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "app/main.py"], check=True)

    result = run_measure(repo)

    assert result.git is not None
    assert result.git.only_scan == 1  # tests/test_main.py is in the scan, not in git


# --- rendering ------------------------------------------------------------------------------------


def test_the_report_has_every_section_in_order(repo):
    report = render_report(run_measure(repo))

    headings = [line for line in report.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Summary",
        "## Scan",
        "## Parse",
        "## Chunking",
        "## Metadata",
        "## Comparison with Python's `ast`",
        "## Known limits",
        "## Timings",
        "## Reproducing the numbers",
    ]
    assert "FastAPI `0.0.1`, commit `abc123`" in report
    assert report.endswith("\n") and not report.endswith("\n\n")


def test_the_report_is_the_same_every_time_apart_from_its_timings(repo):
    result = run_measure(repo)

    first = render_report(result, measure_timings(repo, runs=1, **SIZES))
    second = render_report(result, measure_timings(repo, runs=1, **SIZES))

    assert strip_timings(first) == strip_timings(second)
    assert render_report(result) == render_report(result)


def test_timings_are_measured_and_rendered_between_markers(repo):
    result = run_measure(repo)
    timings = measure_timings(repo, runs=2, **SIZES)

    report = render_report(result, timings)

    assert (
        timings.runs == 2 and min(timings.scan, timings.tree_sitter, timings.ast, timings.chunk) > 0
    )
    block = report[report.index(TIMINGS_START) : report.index(TIMINGS_END)]
    assert f"Generated {timings.generated}" in block
    assert "| scan |" in block and "chunking (parse included)" in block
    assert "Not measured" not in block


def test_the_timings_block_says_when_nothing_was_measured(repo):
    report = render_report(run_measure(repo))

    assert "Not measured in this run." in report


def test_strip_timings_removes_only_the_block():
    text = f"before\n{TIMINGS_START}\nnumbers\n{TIMINGS_END}\nafter\n"

    assert strip_timings(text) == "before\n\nafter\n"
    assert strip_timings("no markers") == "no markers"


# --- the command ----------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")


def test_the_command_prints_the_report(repo):
    result = runner.invoke(app, ["phase1-report", "--no-timings"], env={"REPO_PATH": str(repo)})

    assert result.exit_code == 0
    assert result.output.startswith("# Phase 1 report")
    assert "Not measured in this run." in result.output


def test_the_command_writes_the_report_to_a_file(repo, tmp_path):
    target = tmp_path / "out" / "phase1.md"

    result = runner.invoke(
        app,
        ["phase1-report", "--no-timings", "--output", str(target)],
        env={"REPO_PATH": str(repo)},
    )

    assert result.exit_code == 0
    assert "Wrote" in result.output
    assert target.read_text(encoding="utf-8").startswith("# Phase 1 report")
    assert "\r" not in target.read_text(encoding="utf-8")


def test_the_command_measures_timings_by_default(repo):
    result = runner.invoke(app, ["phase1-report"], env={"REPO_PATH": str(repo)})

    assert result.exit_code == 0
    assert "| scan |" in result.output


def test_the_command_fails_for_a_missing_directory(tmp_path):
    result = runner.invoke(app, ["phase1-report"], env={"REPO_PATH": str(tmp_path / "nope")})

    assert result.exit_code == 2
    assert "is not a directory" in result.output


# --- the committed report -------------------------------------------------------------------------


def test_the_committed_report_is_what_the_command_prints_now():
    settings = Settings()
    root = settings.repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    if not REPORT.exists():
        pytest.fail(
            "reports/phase1.md is missing; run: "
            "uv run python -m coderag phase1-report -o reports/phase1.md"
        )

    fresh = measure(
        root,
        max_file_size_bytes=settings.max_file_size_bytes,
        max_chunk_bytes=settings.max_chunk_bytes,
        tag=settings.fastapi_tag,
        sha=settings.fastapi_sha,
    )

    committed = REPORT.read_text(encoding="utf-8")
    assert strip_timings(render_report(fresh)) == strip_timings(committed)
    assert "Generated " in committed and "Not measured" not in committed
