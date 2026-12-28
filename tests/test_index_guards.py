"""A run that would lose most of an index, or mix two repositories, is refused (S20)."""

import shutil
from pathlib import Path

import pytest
from index_helpers import HELPERS
from service_helpers import MODEL, index_it, make_engine, service_env

from coderag.config import Settings
from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder
from coderag.graph.build import read_repository
from coderag.index.pipeline import select_chunks
from coderag.index.store import connect
from coderag.service.indexing import IndexRefused, run_index


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    return service_env(monkeypatch, tmp_path)


def run(settings: Settings, root: Path, embedder=None, **options):
    files = read_repository(root, settings.max_file_size_bytes, settings.max_chunk_bytes)
    client = connect(settings)
    try:
        return run_index(
            settings,
            embedder or FakeEmbedder(dim=settings.embedding_dim, model=MODEL),
            client,
            files,
            select_chunks(files),
            root,
            **options,
        )
    finally:
        client.close()


def stored(settings: Settings) -> int:
    client = connect(settings)
    try:
        return client.count(settings.qdrant_collection).count
    finally:
        client.close()


def test_an_emptied_repository_does_not_empty_the_index_unless_allowed(settings):
    run(settings, settings.repo_path)
    before = stored(settings)
    for file in settings.repo_path.rglob("*.py"):
        file.unlink()

    with pytest.raises(IndexRefused, match="--allow-removal"):
        run(settings, settings.repo_path, max_tokens=0)

    assert stored(settings) == before
    assert run(settings, settings.repo_path, allow_removal=True).result.stored == 0


def test_an_interrupted_first_run_is_still_known_by_its_repository(settings, tmp_path):
    class Stops(FakeEmbedder):
        def embed_documents(self, texts):
            raise EmbeddingError("rate limited")

    with pytest.raises(EmbeddingError):
        run(settings, settings.repo_path, Stops(dim=settings.embedding_dim, model=MODEL))
    run(settings, settings.repo_path)
    other = tmp_path / "other"
    shutil.copytree(settings.repo_path, other)

    with pytest.raises(IndexRefused, match="'repo'"):
        run(settings, other)


def test_without_a_manifest_the_removal_guard_still_holds(settings, tmp_path):
    run(settings, settings.repo_path)
    settings.manifest_path.unlink()
    other = tmp_path / "other"
    (other / "lib").mkdir(parents=True)
    (other / "lib" / "helpers.py").write_bytes(HELPERS)

    with pytest.raises(IndexRefused, match="would remove"):
        run(settings, other)


def test_a_refused_recreate_keeps_the_old_manifest(settings):
    run(settings, settings.repo_path)
    before = settings.manifest_path.read_bytes()

    with pytest.raises(IndexRefused, match="tokens"):
        run(settings, settings.repo_path, recreate=True, max_tokens=0)

    assert settings.manifest_path.read_bytes() == before


def test_the_api_cannot_remove_most_of_the_index(settings):
    engine = make_engine(settings)
    try:
        before = index_it(engine)["points_stored"]
        for file in settings.repo_path.rglob("*.py"):
            file.unlink()

        job = engine.jobs.wait(engine.start_index().id, timeout=60)

        assert job.state == "failed" and job.error.code == "index_refused"
        assert engine.health().points == before
    finally:
        engine.close()
