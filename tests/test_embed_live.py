"""Smoke test against the real Voyage API: `uv run python -m pytest -m live`.

It costs a few thousand tokens (a fraction of a cent). It is not selected by a plain `pytest`
run, is skipped without a key and never runs in CI (see `live_guard`).
"""

import logging
import math
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from live_guard import live_skip_reason

from coderag.chunking.chunker import chunk_source
from coderag.config import Settings
from coderag.embed.text import embedding_text
from coderag.embed.voyage import VoyageEmbedder

# A live test may wait minutes for a rate limit: it gets more time than the default.
pytestmark = [pytest.mark.live, pytest.mark.timeout(600)]

CLONE = Path(Settings(_env_file=None).fastapi_repo_path)
SOURCE_FILE = "fastapi/encoders.py"


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = Settings()
    key = settings.voyage_api_key.get_secret_value() if settings.voyage_api_key else None
    reason = live_skip_reason(os.environ, key)
    if reason:
        pytest.skip(reason)
    return settings


@pytest.fixture(scope="module")
def embedder(settings) -> Iterator[VoyageEmbedder]:
    with VoyageEmbedder.from_settings(settings) as embedder:
        yield embedder


@pytest.fixture(scope="module")
def texts(settings) -> list[str]:
    """Four real chunks, the shortest first: an account without a payment method may send only
    10 000 tokens and 3 requests a minute, and the embedder waits for room when it must."""
    path = CLONE / SOURCE_FILE
    if not path.exists():
        pytest.skip(f"the clone is missing: {path}")
    chunks = chunk_source(path.read_bytes(), SOURCE_FILE, settings.max_chunk_bytes)
    return sorted((embedding_text(chunk) for chunk in chunks), key=len)[:4]


@pytest.fixture(scope="module")
def document_vectors(embedder, texts) -> list[list[float]]:
    return embedder.embed_documents(texts)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def test_real_chunks_give_vectors_of_the_configured_size(
    embedder, texts, settings, document_vectors
):
    assert len(document_vectors) == len(texts) == 4
    assert all(len(v) == settings.embedding_dim for v in document_vectors)
    assert all(math.isfinite(x) for v in document_vectors for x in v)
    assert embedder.stats.tokens > 0
    assert embedder.stats.texts >= 4


def test_the_call_is_logged_with_tokens_and_cost_and_without_the_key(
    embedder, texts, settings, caplog
):
    caplog.set_level(logging.INFO, logger="coderag.embed")

    embedder.embed_query("how is a model turned into JSON")

    assert "token(s)" in caplog.text and "about $" in caplog.text
    assert settings.voyage_api_key.get_secret_value() not in caplog.text


def test_a_query_and_a_document_of_the_same_text_are_different_vectors(embedder, texts):
    text = texts[0]

    as_document = embedder.embed_documents([text])[0]
    as_query = embedder.embed_query(text)

    assert len(as_document) == len(as_query) == embedder.dim
    assert as_document != as_query  # the service put a different instruction in front of each
    assert 0.5 < cosine(as_document, as_query) < 0.9999


def test_the_vectors_carry_meaning_they_do_not_all_look_alike(embedder, document_vectors):
    question = embedder.embed_query("how is a pydantic model converted to JSON-compatible data")

    scores = [cosine(question, v) for v in document_vectors]

    assert max(scores) > min(scores)
