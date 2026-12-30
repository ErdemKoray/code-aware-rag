from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest

from coderag.config import Settings

# The tests of the adapter contract live in a module that is imported, not collected.
pytest.register_assert_rewrite("adapter_contract")

PRIVATE_FILES = {
    "QDRANT_PATH": "qdrant",
    "MANIFEST_PATH": "manifest.sqlite",
    "GRAPH_DB_PATH": "graph.sqlite",
    "QUERY_CACHE_PATH": "query_cache.sqlite",
    "RERANK_CACHE_PATH": "rerank_cache.sqlite",
    "ANSWER_CACHE_PATH": "answer_cache.sqlite",
    "ANSWER_LOG_PATH": "answer_log.jsonl",
    "JUDGE_CACHE_PATH": "judge_cache.sqlite",
    "JUDGE_LOG_PATH": "judge_log.jsonl",
    "DOCS_MANIFEST_PATH": "manifest_docs.sqlite",
    "SECTIONS_MANIFEST_PATH": "manifest_sections.sqlite",
    "ABLATION_QDRANT_PATH": "qdrant_fixed",
    "ABLATION_MANIFEST_PATH": "manifest_fixed.sqlite",
    "INDEX_DIR": "index",
}


@pytest.fixture(autouse=True)
def _private_index_files(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test reads or writes the real index, caches, cost logs or database: each gets files of
    its own, and `.env` is not read (it may point at a real server). A live test is left alone:
    what it spends belongs in the real ledger."""
    if request.node.get_closest_marker("live"):
        return
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.delenv("QDRANT_URL", raising=False)
    for name, file in PRIVATE_FILES.items():
        monkeypatch.setenv(name, str(tmp_path / file))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'coderag.sqlite').as_posix()}")


class RealRequestRefused(AssertionError):
    """A test tried to send a request to the Anthropic API."""


@pytest.fixture(autouse=True)
def _no_real_anthropic_requests(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test but a live one may reach the Anthropic API (the SDK sends with httpx2)."""
    if request.node.get_closest_marker("live"):
        return

    send = httpx2.Client.send

    def refuse(self: httpx2.Client, request: httpx2.Request, *args: Any, **kwargs: Any) -> Any:
        if request.url.host == "testserver":  # starlette's TestClient talks to the app in-process
            return send(self, request, *args, **kwargs)
        raise RealRequestRefused("a test sent a request to the API; use FakeGenerator")

    monkeypatch.setattr(httpx2.Client, "send", refuse)


@pytest.fixture(autouse=True)
def _no_real_voyage_requests(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test but a live one may reach the Voyage API: a key in `.env` must not be spent by a
    test that forgot its fake. Only the real transport is closed; a mock transport works."""
    if request.node.get_closest_marker("live"):
        return

    send = httpx.HTTPTransport.handle_request

    def refuse(self: httpx.HTTPTransport, outgoing: httpx.Request) -> httpx.Response:
        if outgoing.url.host.endswith("voyageai.com"):
            raise RealRequestRefused("a test sent a request to Voyage; use FakeEmbedder")
        return send(self, outgoing)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
