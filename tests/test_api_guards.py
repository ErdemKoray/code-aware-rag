"""What a stranger may not do with the API, which has no authentication (S20)."""

import threading

import pytest
from fastapi.testclient import TestClient
from service_helpers import DIM, MODEL, index_it, make_engine, service_env

from coderag.api.app import create_app
from coderag.chunking.model import ChunkKind
from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.service.engine import Engine


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    return service_env(monkeypatch, tmp_path)


def index_once(settings: Settings) -> None:
    engine = make_engine(settings)
    try:
        index_it(engine)
    finally:
        engine.close()


@pytest.fixture
def public(settings):
    """A service with an index, as it runs when nothing is allowed on purpose."""
    index_once(settings)
    engine = make_engine(
        settings.model_copy(update={"api_index_enabled": False, "api_allow_costly_options": False}),
        FakeGenerator("claude-haiku-5-5"),
    )
    yield TestClient(create_app(engine))
    engine.close()


@pytest.mark.parametrize(
    "body", [{}, {"recreate": True}, {"include_tests": False}, {"dry_run": True}]
)
def test_indexing_through_the_service_is_off_unless_asked_for(public, body):
    response = public.post("/repos/repo/index", json=body)

    assert response.status_code == 403 and response.json()["code"] == "not_allowed"
    assert "API_INDEX_ENABLED" in response.json()["detail"]


@pytest.mark.parametrize(
    "option",
    [
        {"tier": "final"},
        {"use_cache": False},
        {"max_tokens": 2001},
        {"budget": 8001},
        {"seeds": 11},
        {"per_result": 3},
    ],
)
def test_a_request_may_not_ask_for_more_than_the_settings_give(public, option):
    response = public.post("/repos/repo/query", json={"question": "Where is read_items?", **option})

    assert response.status_code == 403 and "API_ALLOW_COSTLY_OPTIONS" in response.json()["detail"]


def test_a_request_may_ask_for_less(public):
    body = {"question": "Where is read_items?", "seeds": 2, "budget": 2000, "max_tokens": 500}

    assert public.post("/repos/repo/query", json=body).status_code == 200
    larger = public.post("/repos/repo/context", json={"query": "read_items", "budget": 20_000})
    assert larger.status_code == 403


@pytest.mark.parametrize("host", ["evil.test", "evil.test:8000", "127.0.0.1.evil.test"])
def test_a_request_for_another_host_name_is_refused(public, host):
    assert public.get("/health", headers={"Host": host}).status_code == 400


def test_the_default_hosts_are_the_names_of_this_machine(settings):
    hosts = ["127.0.0.1", "localhost", "[::1]"]
    engine = make_engine(settings.model_copy(update={"api_allowed_hosts": hosts}))
    client = TestClient(create_app(engine))
    try:
        for host in ("127.0.0.1:8000", "localhost", "[::1]:8000"):
            assert client.get("/health", headers={"Host": host}).status_code == 200, host
        assert client.get("/health").status_code == 400  # "testserver" is not one of them
    finally:
        engine.close()


def test_an_unknown_kind_is_refused_and_a_known_one_filters(public):
    def search(kinds: list[str]):
        return public.post("/repos/repo/search", json={"query": "read_items", "kinds": kinds})

    assert search(["x"]).status_code == 422
    assert search(["function"] * (len(ChunkKind) + 1)).status_code == 422
    hits = search(["function"]).json()["hits"]
    assert hits and {hit["kind"] for hit in hits} == {"function"}


def test_a_slow_embedding_does_not_hold_up_the_requests_that_need_none(settings):
    started, release = threading.Event(), threading.Event()

    class Slow(FakeEmbedder):
        def embed_query(self, text):
            started.set()
            assert release.wait(30)
            return super().embed_query(text)

    index_once(settings)
    engine = Engine(settings, lambda _: Slow(dim=DIM, model=MODEL), lambda _s, _m: FakeGenerator())
    found: list = []
    waiting = threading.Thread(target=lambda: found.extend(engine.search("read_items", limit=3)))
    try:
        waiting.start()
        assert started.wait(30)

        assert engine.health().points  # answered while the search still waits for its vector
        assert engine.search("read_items", limit=3, mode="sparse")
    finally:
        release.set()
        waiting.join(30)
        engine.close()
    assert found
