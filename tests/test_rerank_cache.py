import pytest

from coderag.rerank.base import Reranked, RerankStats
from coderag.rerank.cache import CachedReranker, RerankCache, cache_key


class Counting:
    """A real-reranker stand-in: scores by length, counts its calls."""

    def __init__(self, model: str = "m") -> None:
        self.model = model
        self.stats = RerankStats()
        self.calls = 0

    def rerank(self, query, documents):
        self.calls += 1
        self.stats.tokens += 11
        return Reranked(scores=tuple(float(len(d)) for d in documents), tokens=11, seconds=0.5)


@pytest.fixture
def cache():
    cache = RerankCache.open(":memory:")
    yield cache
    cache.close()


def test_the_key_depends_on_model_query_and_every_text_in_order():
    base = cache_key("m", "q", ["a", "b"])

    assert base == cache_key("m", "q", ["a", "b"])
    assert base != cache_key("n", "q", ["a", "b"])
    assert base != cache_key("m", "r", ["a", "b"])
    assert base != cache_key("m", "q", ["b", "a"])
    assert base != cache_key("m", "q", ["a", "c"])
    assert base != cache_key("m", "q", ["a"])
    assert cache_key("m", "q", ["ab"]) != cache_key("m", "q", ["a", "b"])


def test_a_stored_answer_comes_back_exactly_and_marked_as_cached(cache):
    answer = Reranked(scores=(0.455078125, 0.1 + 0.2), tokens=9, seconds=1.25)
    cache.put("m", "q", ["a", "b"], answer)

    got = cache.get("m", "q", ["a", "b"])

    assert got == Reranked(scores=answer.scores, tokens=9, seconds=1.25, from_cache=True)
    assert cache.get("m", "q", ["a", "c"]) is None
    assert cache.count() == 1


def test_a_cache_in_a_file_is_still_there_when_opened_again(tmp_path):
    path = tmp_path / "sub" / "rerank.sqlite"
    first = RerankCache.open(path)
    first.put("m", "q", ["a"], Reranked(scores=(0.5,), tokens=3, seconds=0.1))
    first.close()

    second = RerankCache.open(path)

    assert second.get("m", "q", ["a"]).scores == (0.5,)
    second.close()


def test_the_number_of_scores_must_match_the_documents(cache):
    with pytest.raises(ValueError, match="1 scores cannot be cached for 2"):
        cache.put("m", "q", ["a", "b"], Reranked(scores=(0.5,)))


def test_the_second_call_is_answered_from_the_cache_without_the_service(cache):
    inner = Counting()
    reranker = CachedReranker(cache, "m", lambda: inner)

    first = reranker.rerank("q", ["aa", "b"])
    second = reranker.rerank("q", ["aa", "b"])

    assert inner.calls == 1
    assert (reranker.sent, reranker.cached) == (1, 1)
    assert first.scores == second.scores == (2.0, 1.0)
    assert not first.from_cache and second.from_cache
    assert (second.tokens, second.seconds) == (11, 0.5)  # those of the call that filled it
    assert reranker.stats.tokens == 11  # the real reranker was billed once
    assert [call.from_cache for call in reranker.calls] == [False, True]


def test_a_run_whose_calls_are_all_cached_never_makes_the_real_reranker(cache):
    cache.put("m", "q", ["a"], Reranked(scores=(0.9,), tokens=4, seconds=0.2))
    made = []
    reranker = CachedReranker(cache, "m", lambda: made.append(1) or Counting())

    reranker.rerank("q", ["a"])

    assert made == [] and reranker.stats == RerankStats()


def test_another_candidate_list_is_a_new_call(cache):
    inner = Counting()
    reranker = CachedReranker(cache, "m", lambda: inner)

    reranker.rerank("q", ["a", "b"])
    reranker.rerank("q", ["a", "b", "c"])

    assert inner.calls == 2


def test_a_failure_leaves_nothing_in_the_cache(cache):
    class Failing(Counting):
        def rerank(self, query, documents):
            raise RuntimeError("down")

    reranker = CachedReranker(cache, "m", Failing)

    with pytest.raises(RuntimeError):
        reranker.rerank("q", ["a"])

    assert cache.count() == 0 and reranker.sent == 0


def test_a_reranker_of_another_model_is_refused_before_it_can_poison_the_cache(cache):
    reranker = CachedReranker(cache, "m", lambda: Counting(model="other"))

    with pytest.raises(ValueError, match="'other'"):
        reranker.rerank("q", ["a"])

    assert cache.count() == 0


def test_no_documents_are_not_asked_or_cached(cache):
    reranker = CachedReranker(cache, "m", Counting)

    assert reranker.rerank("q", []).scores == ()
    assert cache.count() == 0 and reranker.calls == []
