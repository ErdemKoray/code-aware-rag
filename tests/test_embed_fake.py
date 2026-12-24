import math

import pytest

from coderag.embed.base import Embedder
from coderag.embed.fake import FakeEmbedder
from coderag.embed.tokens import estimate_tokens


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def test_it_is_an_embedder_with_a_model_and_a_dimension():
    embedder = FakeEmbedder(dim=8, model="fake-8")

    assert isinstance(embedder, Embedder)
    assert (embedder.model, embedder.dim) == ("fake-8", 8)
    assert FakeEmbedder().dim == 16


def test_dimension_must_be_positive():
    with pytest.raises(ValueError, match="dim"):
        FakeEmbedder(dim=0)


def test_one_vector_per_text_in_order_with_the_right_length():
    embedder = FakeEmbedder(dim=8)

    vectors = embedder.embed_documents(["alpha beta", "gamma", "alpha beta"])

    assert [len(v) for v in vectors] == [8, 8, 8]
    assert vectors[0] == vectors[2]
    assert vectors[0] != vectors[1]
    assert len(embedder.embed_query("alpha")) == 8


def test_vectors_are_the_same_in_every_instance_and_call():
    first = FakeEmbedder(dim=8).embed_documents(["def f(): pass"])
    second = FakeEmbedder(dim=8).embed_documents(["def f(): pass"])

    assert first == second


def test_vectors_have_length_one():
    vector = FakeEmbedder().embed_documents(["router include_router prefix"])[0]

    assert math.isclose(math.hypot(*vector), 1.0)


def test_a_known_vector_does_not_change():
    # Recorded values (shake_256 of the word), so that a change of the hashing is noticed:
    # tests of later sprints may depend on them.
    embedder = FakeEmbedder(dim=4)

    assert [round(v, 6) for v in embedder.embed_documents(["router"])[0]] == [
        0.653956,
        -0.711232,
        0.007206,
        0.257757,
    ]
    assert [round(v, 6) for v in embedder.embed_query("router")] == [
        0.457323,
        -0.751944,
        -0.056212,
        0.471462,
    ]
    assert embedder.embed_documents(["ROUTER"]) == embedder.embed_documents(["router"])


def test_a_query_differs_from_the_same_text_as_a_document_but_stays_close():
    embedder = FakeEmbedder(dim=64)

    document = embedder.embed_documents(["how to include a router"])[0]
    query = embedder.embed_query("how to include a router")

    assert document != query
    assert cosine(document, query) > 0.8


def test_texts_that_share_words_are_closer_than_texts_that_do_not():
    embedder = FakeEmbedder(dim=64)
    query = embedder.embed_query("include router prefix")

    near = embedder.embed_documents(["APIRouter include router with a prefix"])[0]
    far = embedder.embed_documents(["def render template cache jinja"])[0]

    assert cosine(query, near) > cosine(query, far)


def test_a_text_without_words_still_has_a_vector():
    embedder = FakeEmbedder(dim=8)

    empty = embedder.embed_documents([""])[0]
    symbols = embedder.embed_documents(["()[]"])[0]

    assert len(empty) == 8 and math.isclose(math.hypot(*empty), 1.0)
    assert empty == symbols
    assert empty != embedder.embed_query("")


def test_calls_texts_and_tokens_are_counted():
    embedder = FakeEmbedder()
    texts = ["alpha beta gamma", "x" * 90]

    embedder.embed_documents(texts)
    embedder.embed_query("alpha")

    stats = embedder.stats
    assert stats.calls == 2
    assert stats.requests == 2
    assert stats.texts == 3
    assert stats.tokens == sum(estimate_tokens(t) for t in [*texts, "alpha"])
    assert stats.retries == 0


def test_an_empty_list_is_a_call_without_a_request():
    embedder = FakeEmbedder()

    assert embedder.embed_documents([]) == []
    assert (embedder.stats.calls, embedder.stats.requests, embedder.stats.texts) == (1, 0, 0)
