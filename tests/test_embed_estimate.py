from pathlib import Path

import pytest
from graph_repo import write_repo
from typer.testing import CliRunner

from coderag.cli import app
from coderag.config import Settings
from coderag.embed.estimate import (
    BASIC_LIMITS,
    UNPAID_LIMITS,
    EmbeddingEstimate,
    _duration,
    _plan,
    measure_embedding,
    render_embedding_report,
)
from coderag.embed.pricing import estimate_cost
from coderag.embed.text import embedding_text
from coderag.embed.tokens import estimate_tokens
from coderag.graph.build import SourceFile, read_repository, repository_revision

SIZES = (500_000, 4_000)
REPORT = Path(__file__).resolve().parents[1] / "reports" / "embedding.md"
runner = CliRunner()


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> list[SourceFile]:
    return read_repository(write_repo(tmp_path_factory.mktemp("repo")), *SIZES)


@pytest.fixture(scope="module")
def estimate(files) -> EmbeddingEstimate:
    return measure_embedding(files, "voyage-code-3", "fixture")


# --- the numbers of the fixture repository ----------------------------------------------------


def test_chunks_and_tokens_are_those_of_the_embedding_texts(files, estimate):
    texts = [embedding_text(c) for f in files for c in f.chunks]

    assert estimate.files == len(files) == 8
    assert estimate.chunks == len(texts) > 0
    assert estimate.tokens == sum(estimate_tokens(t) for t in texts)
    assert estimate.embed_bytes == sum(len(t.encode()) for t in texts)
    assert estimate.text_bytes == sum(len(c.text.encode()) for f in files for c in f.chunks)
    assert estimate.embed_bytes > estimate.text_bytes  # the header lines


def test_the_groups_and_the_kinds_add_up_to_the_total(estimate):
    for part in (estimate.by_group, estimate.by_kind):
        assert sum(c for c, _ in part.values()) == estimate.chunks
        assert sum(t for _, t in part.values()) == estimate.tokens
    assert set(estimate.by_group) == {"source", "tests"}


def test_the_groups_follow_the_files_marked_as_tests(files, estimate):
    tests = sum(len(f.chunks) for f in files if f.is_test)

    assert estimate.by_group["tests"][0] == tests > 0


def test_the_spread_of_the_chunk_sizes(files, estimate):
    sizes = sorted(estimate_tokens(embedding_text(c)) for f in files for c in f.chunks)

    assert estimate.median == sizes[len(sizes) // 2] or estimate.median == pytest.approx(
        (sizes[len(sizes) // 2 - 1] + sizes[len(sizes) // 2]) / 2
    )
    assert estimate.mean == pytest.approx(sum(sizes) / len(sizes))
    assert estimate.p95 <= sizes[-1]
    assert [tokens for _, tokens in estimate.largest] == sorted(sizes, reverse=True)[:5]


def test_an_empty_repository_has_zero_of_everything():
    empty = measure_embedding([], "voyage-code-3", "none")

    assert (empty.chunks, empty.tokens, empty.mean, empty.p95, empty.largest) == (0, 0, 0.0, 0, ())
    assert [p.requests for p in empty.plans] == [0, 0]
    assert "0 chunks" in render_embedding_report(empty)


# --- the plans under the rate limits ----------------------------------------------------------


def test_a_plan_is_limited_by_whichever_of_requests_and_tokens_is_slower():
    # Three texts of 6 000 tokens, 10 000 a minute: a request each (the budget is 10 000),
    # 3 requests at 3 a minute take 1 minute, 18 000 tokens take 1.8 minutes.
    plan = _plan("p", UNPAID_LIMITS, [6_000, 6_000, 6_000])

    assert plan.requests == 3
    assert plan.minutes == pytest.approx(1.8)


def test_a_plan_with_many_small_texts_is_limited_by_requests():
    # 300 texts of 10 tokens: 128 a request, so 3 requests; 3 000 tokens are nothing.
    plan = _plan("p", UNPAID_LIMITS, [10] * 300)

    assert plan.requests == 3
    assert plan.minutes == pytest.approx(1.0)  # 3 requests at 3 a minute


def test_the_batches_of_the_paid_plan_are_cut_by_the_service_limit_not_the_minute_limit():
    plan = _plan("p", BASIC_LIMITS, [1_000] * 250)  # 250 000 tokens, at most 100 000 a request

    assert plan.requests == 3  # 100 000, 100 000 and 50 000 tokens
    assert plan.minutes == pytest.approx(250_000 / 3_000_000)  # the tokens, not the 3 requests


def test_the_estimate_has_the_two_plans_in_order(estimate):
    assert [p.name for p in estimate.plans] == ["without a payment method", "with a payment method"]
    assert (estimate.plans[0].requests_per_minute, estimate.plans[0].tokens_per_minute) == (
        3,
        10_000,
    )
    assert estimate.plans[0].minutes >= estimate.plans[1].minutes


@pytest.mark.parametrize(
    ("minutes", "text"), [(0.5, "30 s"), (1.0, "1 min"), (90, "90 min"), (150, "2.5 h")]
)
def test_durations_are_written_in_the_unit_that_reads_best(minutes, text):
    assert _duration(minutes) == text


# --- the report -------------------------------------------------------------------------------


def test_the_report_states_the_estimate_the_cost_and_the_times(estimate):
    report = render_embedding_report(estimate)
    cost = estimate_cost("voyage-code-3", estimate.tokens)

    assert report.startswith("# Embedding estimate")
    assert f"{estimate.chunks:,} chunks in 8 files" in report
    assert f"**{estimate.tokens:,} tokens**" in report
    assert f"**${cost:.4f}**" in report
    assert "| without a payment method | 3 / 10,000 |" in report
    assert "| with a payment method | 2,000 / 3,000,000 |" in report
    assert "has no free tokens" in report


def test_a_model_without_a_price_is_said_so(files):
    report = render_embedding_report(measure_embedding(files, "other-model", "fixture"))

    assert "unknown price" in report and "no price known for this model" in report


def test_the_report_does_not_change_between_two_runs(files):
    first = render_embedding_report(measure_embedding(files, "voyage-code-3", "x"))
    second = render_embedding_report(measure_embedding(files, "voyage-code-3", "x"))

    assert first == second


# --- the command ------------------------------------------------------------------------------


def test_the_command_prints_the_report_without_any_request(tmp_path, monkeypatch):
    root = write_repo(tmp_path / "repo")
    monkeypatch.setenv("VOYAGE_API_KEY", "")  # the command must not need a key

    result = runner.invoke(app, ["embed-estimate"], env={"REPO_PATH": str(root)})

    assert result.exit_code == 0
    assert result.output.startswith("# Embedding estimate")
    assert "8 files" in result.output


def test_the_command_writes_a_file(tmp_path):
    root = write_repo(tmp_path / "repo")
    target = tmp_path / "out" / "embedding.md"

    result = runner.invoke(app, ["embed-estimate", "-o", str(target)], env={"REPO_PATH": str(root)})

    assert result.exit_code == 0 and "Wrote" in result.output
    written = target.read_text(encoding="utf-8")
    assert "\r" not in written and written.startswith("# Embedding estimate")


def test_the_command_fails_for_a_missing_directory(tmp_path):
    result = runner.invoke(app, ["embed-estimate"], env={"REPO_PATH": str(tmp_path / "nope")})

    assert result.exit_code == 2 and "is not a directory" in result.output


# --- the committed report ---------------------------------------------------------------------


def test_the_committed_report_is_what_the_command_prints_now():
    settings = Settings(_env_file=None)
    root = settings.repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    if not REPORT.exists():
        pytest.fail(
            "reports/embedding.md is missing; run: "
            "uv run python -m coderag embed-estimate -o reports/embedding.md"
        )
    files = read_repository(root, settings.max_file_size_bytes, settings.max_chunk_bytes)
    fresh = render_embedding_report(
        measure_embedding(files, settings.voyage_model, repository_revision(root))
    )

    assert fresh == REPORT.read_text(encoding="utf-8")


def test_the_report_of_a_model_with_free_tokens_says_so():
    report = render_embedding_report(measure_embedding([], "voyage-4", "none"))

    assert "The first 200 million tokens of `voyage-4` are free" in report
    assert "has no free tokens" not in report
