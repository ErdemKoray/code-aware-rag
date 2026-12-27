from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _private_index_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test writes the real manifest, graph or caches: each test gets files of its own."""
    monkeypatch.setenv("MANIFEST_PATH", str(tmp_path / "manifest.sqlite"))
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "graph.sqlite"))
    monkeypatch.setenv("QUERY_CACHE_PATH", str(tmp_path / "query_cache.sqlite"))
    monkeypatch.setenv("RERANK_CACHE_PATH", str(tmp_path / "rerank_cache.sqlite"))
