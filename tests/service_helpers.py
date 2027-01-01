"""A service over a small repository, with the fake embedder and generator, for the S16 tests."""

from pathlib import Path

from index_helpers import APP, HELPERS, TESTS

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.service.engine import Engine
from coderag.tracer.fake import ScriptedTurns
from coderag.tracer.model import TurnModel

DIM = 8
MODEL = "fake-embedder"


def service_env(monkeypatch, tmp_path: Path) -> Settings:
    """Settings whose every file is under `tmp_path`, over a repository of three small files."""
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    monkeypatch.delenv("QDRANT_URL", raising=False)
    for key, value in {
        "QDRANT_PATH": tmp_path / "qdrant",
        "QDRANT_COLLECTION": "test_chunks",
        "REPO_PATH": repo,
        "ANSWER_CACHE_PATH": tmp_path / "answer_cache.sqlite",
        "ANSWER_LOG_PATH": tmp_path / "answer_log.jsonl",
        "MAX_FILE_SIZE_BYTES": 500_000,
        "MAX_CHUNK_BYTES": 4_000,
        "VOYAGE_MODEL": MODEL,
        "EMBEDDING_DIM": DIM,
        # the API's guards are tested on their own (test_api_guards.py)
        "API_INDEX_ENABLED": "true",
        "API_ALLOW_COSTLY_OPTIONS": "true",
        "API_ALLOWED_HOSTS": "testserver",
    }.items():
        monkeypatch.setenv(key, str(value))
    return Settings(_env_file=None)


def make_engine(
    settings: Settings, generator: FakeGenerator | None = None, turns: TurnModel | None = None
) -> Engine:
    fake_embedder = FakeEmbedder(dim=DIM, model=MODEL)
    fake_generator = generator or FakeGenerator()
    fake_turns = turns or ScriptedTurns([("finish", {"summary": "Nothing to say."})])
    return Engine(
        settings,
        lambda _: fake_embedder,
        lambda _settings, _model: fake_generator,
        turns_factory=lambda _settings, _model: fake_turns,
    )


def index_it(engine: Engine, **options) -> dict:
    """Run an index job to its end and return what it reports."""
    job = engine.start_index(**options)
    finished = engine.jobs.wait(job.id, timeout=60)
    assert finished is not None and finished.state == "succeeded", finished
    assert finished.result is not None
    return finished.result
