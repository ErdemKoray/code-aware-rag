from pathlib import Path

import httpx2
import pytest


@pytest.fixture(autouse=True)
def _private_index_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test writes the real manifest, graph or caches: each test gets files of its own."""
    monkeypatch.setenv("MANIFEST_PATH", str(tmp_path / "manifest.sqlite"))
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "graph.sqlite"))
    monkeypatch.setenv("QUERY_CACHE_PATH", str(tmp_path / "query_cache.sqlite"))
    monkeypatch.setenv("RERANK_CACHE_PATH", str(tmp_path / "rerank_cache.sqlite"))


class RealRequestRefused(AssertionError):
    """A test tried to send a request to the Anthropic API."""


@pytest.fixture(autouse=True)
def _no_real_anthropic_requests(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test but a live one may reach the Anthropic API (the SDK sends with httpx2)."""
    if request.node.get_closest_marker("live"):
        return

    def refuse(self: object, *args: object, **kwargs: object) -> None:
        raise RealRequestRefused("a test sent a request to the API; use FakeGenerator")

    monkeypatch.setattr(httpx2.Client, "send", refuse)
