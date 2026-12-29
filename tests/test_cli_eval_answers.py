import json

import pytest
from index_helpers import APP, HELPERS, TESTS
from ledger_helpers import event_rows, spend_rows
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import MissingSettingError, Settings
from coderag.embed.fake import FakeEmbedder
from coderag.eval.run import from_json
from coderag.generate.fake import FakeGenerator

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"
SCORES = {
    "correctness": {"reason": "Right.", "score": 5},
    "groundedness": {"reason": "In context.", "score": 4},
    "citations": {"reason": "Fine.", "score": 3},
}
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


def note(question_id: str, term: str) -> dict:
    point = {"point": f"It is {term}", "terms": [term], "file": "app/main.py", "start": 1}
    return {"id": question_id, "points": [{**point, "end": 2, "quote": "x" * 8}] * 3}


class Made:
    def __init__(self) -> None:
        self.models: list[str] = []
        self.generators: dict[str, list[FakeGenerator]] = {}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    monkeypatch.setenv("ANSWER_CACHE_PATH", str(tmp_path / "answers.sqlite"))
    monkeypatch.setenv("JUDGE_CACHE_PATH", str(tmp_path / "judge.sqlite"))
    for name in ("ANSWER_MODEL", "ANSWER_FINAL_MODEL", "EVAL_DAILY_LIMIT_USD"):
        monkeypatch.delenv(name, raising=False)
    fake = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
    made = Made()
    calls = {"count": 0}

    def make(settings, model):
        # the first generator asked for answers, the later ones judge
        calls["count"] += 1
        made.models.append(model)
        reply = None if calls["count"] == 1 else json.dumps(SCORES)
        generator = FakeGenerator(model, reply=reply)
        made.generators.setdefault(model, []).append(generator)
        return generator

    monkeypatch.setattr(cli, "make_generator", make)
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    assert runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)}).exit_code == 0
    golden = tmp_path / "golden.jsonl"
    golden.write_text("".join(json.dumps(q) + "\n" for q in QUESTIONS), encoding="utf-8")
    notes = tmp_path / "notes.jsonl"
    notes.write_text(
        json.dumps(note("q1", "read_items")) + "\n" + json.dumps(note("q2", "shout")) + "\n",
        encoding="utf-8",
    )
    return repo, golden, notes, tmp_path / "runs", made


def run_eval(setup, *options, mode="hybrid"):
    repo, golden, notes, runs, _ = setup
    return runner.invoke(
        app,
        ["eval", "--mode", mode, "--golden", str(golden)]
        + ["--runs", str(runs), "--notes", str(notes), *options],
        env={"REPO_PATH": str(repo)},
    )


def test_the_run_has_the_search_measures_and_the_answers_with_their_scores(setup, tmp_path):
    result = run_eval(setup, "--answers")

    assert result.exit_code == 0, result.output
    assert "correctness" in result.stdout and "spent: $" in result.stdout
    (saved,) = sorted(setup[3].glob("*.json"))
    run = from_json(saved.read_text(encoding="utf-8"))
    assert run.answers is not None and len(run.answers.records) == 2
    assert run.answers.model == HAIKU and run.answers.judges == (HAIKU,)
    first = run.answers.records[0]
    assert first.status == "ANSWERED" and first.score("correctness") == 5
    assert "## Answer quality" in saved.with_suffix(".md").read_text(encoding="utf-8")
    kinds = [(row["kind"], row["source"]) for row in event_rows(Settings())]
    assert sorted(set(kinds)) == [("answer", "eval"), ("judge", "eval")] and len(kinds) == 4
    assert {row["purpose"] for row in spend_rows(Settings())} == {"eval"}


def test_a_second_run_sends_nothing_new_to_the_models(setup):
    run_eval(setup, "--answers")
    made = setup[4]
    asked = sum(len(g.requests) for gs in made.generators.values() for g in gs)

    result = run_eval(setup, "--answers")

    assert result.exit_code == 0, result.output
    assert asked > 0
    assert sum(len(g.requests) for gs in made.generators.values() for g in gs) == asked


def test_final_uses_the_final_model_and_other_judges_score_once_more(setup):
    result = run_eval(
        setup,
        "--answers",
        "--final",
        "--judge-model",
        HAIKU,
        "--also-judge",
        SONNET,
        "--judge-repeats",
        "2",
    )

    assert result.exit_code == 0, result.output
    assert setup[4].models == [SONNET, HAIKU, SONNET]
    run = from_json(next(setup[3].glob("*.json")).read_text(encoding="utf-8"))
    assert run.answers is not None and run.answers.repeats == 2
    assert run.answers.judges == (HAIKU, SONNET)
    assert [(j.judge, j.repeat) for j in run.answers.records[0].judgements] == [
        (HAIKU, 1),
        (HAIKU, 2),
        (SONNET, 1),
    ]


def test_only_limits_the_questions(setup):
    result = run_eval(setup, "--answers", "--only", "q2")

    assert result.exit_code == 0, result.output
    run = from_json(next(setup[3].glob("*.json")).read_text(encoding="utf-8"))
    assert run.answers is not None and [r.id for r in run.answers.records] == ["q2"]


@pytest.mark.parametrize(
    ("options", "mode", "message"),
    [
        (["--answers"], "sparse", "hybrid search"),
        (["--answers", "--rerank"], "hybrid", "hybrid search"),
        (["--answers", "--only", "zz"], "hybrid", "names no question"),
    ],
)
def test_an_answer_run_that_cannot_be_measured_is_refused(setup, options, mode, message):
    result = run_eval(setup, *options, mode=mode)

    assert result.exit_code == 2 and message in result.stderr


def test_a_question_without_key_points_is_refused(setup):
    _, _, notes, _, _ = setup
    notes.write_text(json.dumps(note("q1", "read_items")) + "\n", encoding="utf-8")

    result = run_eval(setup, "--answers")

    assert result.exit_code == 2 and "no key points for q2" in result.stderr


def test_a_missing_notes_file_is_reported(setup):
    setup[2].unlink()

    result = run_eval(setup, "--answers")

    assert result.exit_code == 2 and "key points cannot be read" in result.stderr


def test_a_missing_api_key_is_reported(setup, monkeypatch):
    def refuse(settings, model):
        raise MissingSettingError("ANTHROPIC_API_KEY is not set")

    monkeypatch.setattr(cli, "make_generator", refuse)

    result = run_eval(setup, "--answers")

    assert result.exit_code == 2 and "ANTHROPIC_API_KEY" in result.stderr


def test_the_spend_limit_stops_the_run_and_says_how_to_go_on(setup, monkeypatch):
    monkeypatch.setenv("EVAL_DAILY_LIMIT_USD", "0.0000001")

    result = run_eval(setup, "--answers")

    assert result.exit_code == 1 and "run the command again" in result.stderr
    assert list(setup[3].glob("*.json")) == []  # nothing half-measured is saved


def test_without_answers_nothing_is_asked_of_a_model(setup):
    result = run_eval(setup)

    assert result.exit_code == 0, result.output
    assert setup[4].models == []
    run = from_json(next(setup[3].glob("*.json")).read_text(encoding="utf-8"))
    assert run.answers is None


def test_the_judge_reliability_report_is_made_from_saved_runs(setup, tmp_path):
    run_eval(setup, "--answers", "--judge-repeats", "2", "--also-judge", SONNET)
    runs = setup[3]
    out = tmp_path / "reliability.md"

    result = runner.invoke(
        app, ["eval-judge", next(runs.glob("*.json")).stem, "--runs", str(runs), "-o", str(out)]
    )

    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    assert "# Judge reliability" in text and "scored the same answers twice" in text
    assert f"`{HAIKU}` and `{SONNET}`" in text and "its own family" in text.replace("\n", " ")


def test_the_judge_report_needs_a_run_with_answers(setup):
    run_eval(setup)
    runs = setup[3]

    result = runner.invoke(app, ["eval-judge", next(runs.glob("*.json")).stem, "--runs", str(runs)])

    assert result.exit_code == 2 and "was not made with --answers" in result.stderr
