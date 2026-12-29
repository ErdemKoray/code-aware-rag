import json

import pytest
from index_helpers import APP, HELPERS, TESTS
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import MissingSettingError
from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder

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
    {
        "id": "q3",
        "question": "How do the tests call the item reader and which files are involved?",
        "type": "multi_file",
        "expected_files": ["app/main.py", "tests/test_main.py"],
        "expected_symbols": ["tests/test_main.py::test_read_items"],
    },
]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    fake = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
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
    return repo, golden, tmp_path / "runs", fake


def run_eval(setup, mode, *options):
    repo, golden, runs, _ = setup
    return runner.invoke(
        app,
        ["eval", "--mode", mode, "--golden", str(golden)] + ["--runs", str(runs), *options],
        env={"REPO_PATH": str(repo)},
    )


def saved(runs):
    return sorted(runs.glob("*.json"), key=lambda p: (len(p.name), p.name))  # oldest first


def forbid_the_service(monkeypatch):
    def none(settings):
        raise AssertionError("the embedding service must not be touched")

    monkeypatch.setattr(cli, "make_embedder", none)


def test_a_sparse_run_is_saved_with_its_measures_and_sends_nothing(setup, monkeypatch):
    forbid_the_service(monkeypatch)

    result = run_eval(setup, "sparse")

    assert result.exit_code == 0, result.output
    assert "3 questions, sparse" in result.output
    assert "Hit@5" in result.output and "Recall@10" in result.output and "MRR" in result.output
    files = saved(setup[2])
    assert len(files) == 1 and files[0].with_suffix(".md").is_file()
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["mode"] == "sparse" and data["query_cache"] is None
    assert data["settings"]["collection"] == "test_chunks"
    assert data["settings"]["sparse_average_length"] > 0
    assert [q["id"] for q in data["questions"]] == ["q1", "q2", "q3"]
    assert data["questions"][1]["source"] == "source"
    assert data["questions"][2]["source"] == "mixed"
    assert data["questions"][0]["hits"][0]["path"] == "app/main.py"
    assert "paths" not in json.dumps(data["settings"])  # no folder of the machine in the record


def test_a_dense_run_embeds_each_question_once_and_a_second_run_sends_nothing(setup, monkeypatch):
    fake = setup[3]
    before = fake.stats.calls  # the documents of the index

    first = run_eval(setup, "dense")

    assert first.exit_code == 0, first.output
    assert fake.stats.calls - before == 3 and "0 from the cache, 3 sent" in first.output

    forbid_the_service(monkeypatch)  # no embedder, no key: everything comes from the cache
    second = run_eval(setup, "dense")

    assert second.exit_code == 0, second.output
    assert "3 from the cache, 0 sent (0 tokens)" in second.output
    one, two = (json.loads(p.read_text(encoding="utf-8")) for p in saved(setup[2]))
    assert one["questions"] == two["questions"]  # the same hits and the same scores, exactly
    assert (one["query_cache"]["sent"], two["query_cache"]["sent"]) == (3, 0)
    assert (one["query_cache"]["cached"], two["query_cache"]["cached"]) == (0, 3)
    assert one["settings"]["embedding_model"] == MODEL and one["settings"]["embedding_dim"] == DIM


def test_a_dense_question_is_embedded_again_only_when_it_is_new(setup):
    fake = setup[3]
    before = fake.stats.calls
    run_eval(setup, "dense")
    repo, golden, runs, _ = setup
    golden.write_text(
        golden.read_text(encoding="utf-8")
        + json.dumps({**QUESTIONS[0], "id": "q4", "question": "Where are the items listed?"})
        + "\n",
        encoding="utf-8",
    )

    result = run_eval(setup, "dense")

    assert result.exit_code == 0, result.output
    assert fake.stats.calls - before == 4 and "3 from the cache, 1 sent" in result.output


def test_a_hybrid_run_fuses_the_channels_and_records_the_fusion_settings(setup, monkeypatch):
    monkeypatch.setenv("RRF_K", "30")
    monkeypatch.setenv("RRF_TEST_WEIGHT", "0.5")

    first = run_eval(setup, "hybrid")
    forbid_the_service(monkeypatch)
    second = run_eval(setup, "hybrid")  # the query vectors come from the cache

    assert first.exit_code == 0 and second.exit_code == 0, first.output + second.output
    one, two = (json.loads(p.read_text(encoding="utf-8")) for p in saved(setup[2]))
    assert one["mode"] == "hybrid" and one["questions"] == two["questions"]
    settings = one["settings"]
    assert (settings["rrf_k"], settings["rrf_test_weight"], settings["rrf_depth"]) == (30, 0.5, 50)
    assert settings["rrf_dense_weight"] == 1.0 and settings["sparse_average_length"] > 0
    assert one["query_cache"]["sent"] == 3 and two["query_cache"]["cached"] == 3
    assert 0 < len(one["questions"][0]["hits"]) <= 10


def test_runs_of_the_same_second_do_not_overwrite_each_other(setup):
    run_eval(setup, "sparse")
    run_eval(setup, "sparse")

    assert len(saved(setup[2])) == 2


def test_no_save_prints_the_report_and_keeps_nothing(setup):
    result = run_eval(setup, "sparse", "--no-save")

    assert result.exit_code == 0 and result.stdout.startswith("# Retrieval evaluation: sparse")
    assert not setup[2].exists()


def test_a_dense_run_needs_the_key_only_for_a_question_that_is_not_cached(setup, monkeypatch):
    def no_key(settings):
        raise MissingSettingError("VOYAGE_API_KEY is not set; add it to .env")

    monkeypatch.setattr(cli, "make_embedder", no_key)

    result = run_eval(setup, "dense")

    assert result.exit_code == 2 and "VOYAGE_API_KEY is not set" in result.output
    assert not setup[2].exists()


def test_a_failing_embedding_service_stops_the_run_without_saving(setup, monkeypatch):
    class Broken(FakeEmbedder):
        def embed_query(self, text):
            raise EmbeddingError("rate limit")

    monkeypatch.setattr(cli, "make_embedder", lambda settings: Broken(dim=DIM, model=MODEL))

    result = run_eval(setup, "dense")

    assert result.exit_code == 1 and "rate limit" in result.output
    assert not setup[2].exists()


def test_the_command_rejects_a_missing_index_golden_file_or_mode(setup, tmp_path, monkeypatch):
    repo, golden, runs, _ = setup
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "empty"))
    no_index = run_eval(setup, "sparse")
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    broken = tmp_path / "broken.jsonl"
    broken.write_text("{not json}\n", encoding="utf-8")

    missing = runner.invoke(
        app, ["eval", "--mode", "sparse", "--golden", str(tmp_path / "no.jsonl")]
    )
    bad = runner.invoke(app, ["eval", "--mode", "sparse", "--golden", str(broken)])
    unknown = runner.invoke(app, ["eval", "--mode", "banana", "--golden", str(golden)])

    assert no_index.exit_code == 2 and "no index yet" in no_index.output
    assert missing.exit_code == 2 and "is not a file" in missing.output
    assert bad.exit_code == 2 and "not valid JSON" in bad.output
    assert unknown.exit_code == 2
    assert not runs.exists()


def test_eval_compare_lists_what_was_won_and_lost(setup, tmp_path):
    run_eval(setup, "dense")
    run_eval(setup, "sparse")
    runs = setup[2]
    first, second = (p.stem for p in saved(runs))
    out = tmp_path / "out" / "compare.md"

    printed = runner.invoke(app, ["eval-compare", first, second, "--runs", str(runs)])
    written = runner.invoke(
        app, ["eval-compare", first, second, "--runs", str(runs), "-o", str(out)]
    )

    assert printed.exit_code == 0, printed.output
    assert printed.stdout.startswith("# Evaluation comparison")
    assert "3 questions asked by both" in printed.output and "## Questions won" in printed.output
    assert written.exit_code == 0 and "3" in written.output
    assert out.read_text(encoding="utf-8") == printed.stdout


def test_eval_compare_says_which_run_it_cannot_find(setup):
    run_eval(setup, "sparse")
    runs = setup[2]
    (name,) = [p.stem for p in runs.glob("*.json")]

    result = runner.invoke(app, ["eval-compare", name, "nothing", "--runs", str(runs)])
    junk = runs / "junk.json"
    junk.write_text("[]", encoding="utf-8")
    broken = runner.invoke(app, ["eval-compare", name, "junk", "--runs", str(runs)])

    assert result.exit_code == 2 and "no run 'nothing'" in result.output
    assert broken.exit_code == 2 and "junk.json" in broken.output
