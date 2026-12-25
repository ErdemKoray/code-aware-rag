import pytest

from coderag.embed.base import Embedder, EmbeddingError
from coderag.embed.cache import CachedQueryEmbedder, QueryCache, cache_key
from coderag.embed.fake import FakeEmbedder

DIM = 8


def test_a_vector_comes_back_exactly_as_it_went_in():
    cache = QueryCache.open(":memory:")
    vector = [0.1, -2.5, 1 / 3, 1e-300, 7.0, 0.0, -0.0, 123456.789]

    cache.put("m", DIM, "how are you", vector)

    assert cache.get("m", DIM, "how are you") == vector
    assert cache.count() == 1


def test_the_key_depends_on_the_model_the_size_and_the_text():
    keys = {
        cache_key("m", 8, "text"),
        cache_key("n", 8, "text"),
        cache_key("m", 9, "text"),
        cache_key("m", 8, "Text"),
    }

    assert len(keys) == 4
    assert QueryCache.open(":memory:").get("m", 8, "text") is None


def test_a_vector_of_the_wrong_size_is_refused():
    with pytest.raises(ValueError, match="cannot be cached"):
        QueryCache.open(":memory:").put("m", DIM, "q", [1.0, 2.0])


def test_the_cache_is_kept_in_its_file(tmp_path):
    path = tmp_path / "deep" / "cache.sqlite"
    first = QueryCache.open(path)
    first.put("m", DIM, "q", [float(n) for n in range(DIM)])
    first.close()

    again = QueryCache.open(path)

    assert again.get("m", DIM, "q") == [float(n) for n in range(DIM)]
    again.close()


def make(cache: QueryCache, fake: FakeEmbedder | None = None):
    fake = fake or FakeEmbedder(dim=DIM)
    made = []

    def factory() -> Embedder:
        made.append(1)
        return fake

    return CachedQueryEmbedder(cache, fake.model, DIM, factory), fake, made


def test_the_second_ask_for_a_query_sends_nothing_and_gives_the_same_vector():
    cache = QueryCache.open(":memory:")
    embedder, fake, _ = make(cache)

    first = embedder.embed_query("where is the router defined")
    second = embedder.embed_query("where is the router defined")

    assert first == second
    assert (embedder.sent, embedder.cached) == (1, 1)
    assert fake.stats.calls == 1


def test_a_new_embedder_over_the_same_cache_sends_nothing_for_known_queries(tmp_path):
    path = tmp_path / "cache.sqlite"
    embedder, _, _ = make(QueryCache.open(path))
    wanted = embedder.embed_query("q one")

    again, fake, made = make(QueryCache.open(path))

    assert again.embed_query("q one") == wanted
    assert made == [] and fake.stats.calls == 0  # the real embedder was not even made
    assert again.stats.requests == 0


def test_the_real_embedder_is_made_on_the_first_miss_only():
    embedder, _, made = make(QueryCache.open(":memory:"))

    embedder.embed_query("a")
    embedder.embed_query("b")

    assert made == [1]
    assert embedder.stats.calls == 2


def test_a_failing_embedder_caches_nothing():
    class Broken(FakeEmbedder):
        def embed_query(self, text):
            raise EmbeddingError("rate limit")

    cache = QueryCache.open(":memory:")
    embedder, _, _ = make(cache, Broken(dim=DIM))

    with pytest.raises(EmbeddingError):
        embedder.embed_query("q")

    assert cache.count() == 0 and embedder.sent == 0


def test_an_embedder_of_another_model_or_size_is_refused_before_it_can_fill_the_cache():
    cache = QueryCache.open(":memory:")
    wrong = CachedQueryEmbedder(cache, "fake-embedder", 4, lambda: FakeEmbedder(dim=DIM))

    with pytest.raises(ValueError, match="the cache is kept for"):
        wrong.embed_query("q")

    assert cache.count() == 0


def test_documents_are_not_cached():
    embedder, fake, _ = make(QueryCache.open(":memory:"))

    embedder.embed_documents(["a", "b"])
    embedder.embed_documents(["a", "b"])

    assert fake.stats.texts == 4
