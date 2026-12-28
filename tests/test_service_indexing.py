import pytest
from index_helpers import chunks_of, source_files
from qdrant_client import QdrantClient

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.index.store import ChunkStore
from coderag.service.indexing import IndexRefused, plan_dry_run, run_index

DIM = 8
MODEL = "fake-embedder"


@pytest.fixture
def settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    return Settings(_env_file=None)


@pytest.fixture
def client(settings):
    opened = QdrantClient(path=str(settings.qdrant_path))
    yield opened
    opened.close()


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder(dim=DIM, model=MODEL)


def run(settings, embedder, client, tmp_path, **options):
    files = source_files()
    return run_index(settings, embedder, client, files, chunks_of(files), tmp_path, **options)


def test_a_run_stores_the_chunks_and_makes_the_graph(settings, embedder, client, tmp_path):
    seen: list[tuple[int, int]] = []

    outcome = run(
        settings,
        embedder,
        client,
        tmp_path,
        on_progress=lambda done, total: seen.append((done, total)),
    )

    assert outcome.result.embedded == outcome.chunks > 0
    assert outcome.graph is not None and outcome.graph.status == "created"
    assert settings.graph_db_path.is_file()
    assert seen and seen[-1][0] == seen[-1][1]
    store = ChunkStore(client, settings.qdrant_collection, DIM, MODEL)
    assert store.count() == outcome.chunks


def test_a_second_run_embeds_nothing(settings, embedder, client, tmp_path):
    run(settings, embedder, client, tmp_path)

    again = run(settings, embedder, client, tmp_path)

    assert again.result.embedded == 0
    assert again.result.already_done == again.chunks
    assert again.graph is not None and again.graph.status == "unchanged"


def test_the_graph_can_be_left_alone(settings, embedder, client, tmp_path):
    outcome = run(settings, embedder, client, tmp_path, with_graph=False)

    assert outcome.graph is None and not settings.graph_db_path.exists()


def test_a_run_over_the_ceiling_is_refused_before_anything_is_sent(
    settings, embedder, client, tmp_path
):
    with pytest.raises(IndexRefused, match="API_INDEX_MAX_TOKENS"):
        run(settings, embedder, client, tmp_path, max_tokens=1)

    assert not client.collection_exists(settings.qdrant_collection)


def test_a_run_under_the_ceiling_goes_through_and_a_finished_index_needs_no_tokens(
    settings, embedder, client, tmp_path
):
    first = run(settings, embedder, client, tmp_path, max_tokens=100_000)
    assert first.result.embedded > 0

    again = run(settings, embedder, client, tmp_path, max_tokens=1)  # nothing to embed

    assert again.result.embedded == 0


def test_a_dry_run_says_what_would_happen_and_changes_nothing(settings, embedder, client, tmp_path):
    files = source_files()
    report = plan_dry_run(settings, files, chunks_of(files), None, recreate=False)

    assert report.chunks == len(chunks_of(files)) and report.files == 3
    assert report.plan.added == report.chunks and report.plan.estimated_tokens > 0
    assert report.graph.status == "created"
    assert not settings.graph_db_path.exists()
    assert not client.collection_exists(settings.qdrant_collection)
