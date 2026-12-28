"""Another repository and its index folder, chosen by the settings (S20)."""

from pathlib import Path

import pytest
from index_helpers import HELPERS
from service_helpers import index_it, make_engine, service_env

from coderag.config import Settings
from coderag.eval.judge import RUBRIC, JudgeItem, build_request, cache_key
from coderag.graph.build import repository_revision

NAMES = ("REPO_PATH", "FASTAPI_REPO_PATH", "INDEX_DIR", "QDRANT_PATH", "MANIFEST_PATH")
LOGS = ("ANSWER_LOG_PATH", "JUDGE_LOG_PATH")


@pytest.fixture
def clean(monkeypatch):
    for name in (*NAMES, *LOGS, "GRAPH_DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_the_default_is_the_pinned_repository_and_the_index_in_data(clean):
    settings = Settings(_env_file=None)

    assert settings.repo_path == Path("data/repos/fastapi") and settings.project_name == "FastAPI"
    assert settings.qdrant_path == Path("data/index/qdrant")
    assert settings.manifest_path == Path("data/index/manifest.sqlite")
    assert settings.graph_db_path == Path("data/index/graph.sqlite")


def test_an_index_folder_moves_the_index_the_manifest_and_the_graph(clean):
    clean.setenv("REPO_PATH", "data/repos/click")
    clean.setenv("INDEX_DIR", "data/index/click")

    settings = Settings(_env_file=None)

    assert settings.repo_path == Path("data/repos/click") and settings.project_name == "click"
    assert settings.qdrant_path == Path("data/index/click/qdrant")
    assert settings.manifest_path == Path("data/index/click/manifest.sqlite")
    assert settings.graph_db_path == Path("data/index/click/graph.sqlite")
    # caches and logs are not per repository: the spend limits must see every call
    assert settings.answer_log_path == Path("data/index/answer_log.jsonl")


def test_a_path_set_on_its_own_wins_over_the_index_folder(clean):
    clean.setenv("INDEX_DIR", "data/index/click")
    clean.setenv("MANIFEST_PATH", "data/out/m.sqlite")

    settings = Settings(_env_file=None)

    assert settings.manifest_path == Path("data/out/m.sqlite")
    assert settings.qdrant_path == Path("data/index/click/qdrant")


def test_the_older_name_of_the_repository_setting_still_works(clean):
    clean.setenv("FASTAPI_REPO_PATH", "data/repos/other")

    assert Settings(_env_file=None).repo_path == Path("data/repos/other")


def test_the_revision_of_the_current_folder_has_its_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert repository_revision(Path(".")) == tmp_path.name


def test_an_index_is_not_brought_to_another_repository_unless_asked(tmp_path, monkeypatch):
    settings = service_env(monkeypatch, tmp_path)
    engine = make_engine(settings)
    try:
        stored = index_it(engine)["points_stored"]
        other = tmp_path / "other"
        (other / "app").mkdir(parents=True)
        (other / "app" / "helpers.py").write_bytes(HELPERS)
        engine.settings = settings.model_copy(update={"repo_path": other})

        job = engine.jobs.wait(engine.start_index().id, timeout=60)

        assert job.state == "failed" and job.error.code == "index_refused"
        assert "INDEX_DIR" in job.error.detail
        assert engine.health().points == stored  # nothing was removed

        replaced = index_it(engine, recreate=True)
        assert replaced["points_stored"] < stored
    finally:
        engine.close()


def test_the_judge_is_told_the_project_and_the_fastapi_rubric_is_unchanged():
    item = JudgeItem("Where?", ("a",), "ctx", "ANSWERED", "there")
    other = JudgeItem("Where?", ("a",), "ctx", "ANSWERED", "there", "click")

    assert build_request(item).system == RUBRIC
    assert "FastAPI" not in build_request(other).system
    assert "the click source code" in build_request(other).system
    assert cache_key("m", item, 1) != cache_key("m", other, 1)
