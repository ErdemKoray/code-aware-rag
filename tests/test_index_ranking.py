"""The order of search results: equal scores are ordered by the chunk, not by the index."""

import random

from coderag.index.store import Hit, in_order, ranked


def hit(path: str, score: float, start: int = 1, chunk_id: str | None = None) -> Hit:
    return Hit(
        score, chunk_id or f"{path}:{start}", path, "f", "function", start, start + 4, False, ""
    )


def fetcher(everything: list[Hit], shuffle_seed: int | None = None):
    """A stand-in for the index: the `count` best hits, equal scores in an order of its own."""
    calls: list[int] = []

    def fetch(count: int) -> list[Hit]:
        calls.append(count)
        pool = list(everything)
        if shuffle_seed is not None:
            random.Random(shuffle_seed + count).shuffle(pool)
        return sorted(pool, key=lambda h: -round(h.score, 6))[:count]

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def test_hits_are_ordered_by_score_and_then_by_path_line_and_chunk_id():
    hits = [hit("b.py", 5.0), hit("a.py", 5.0, 20), hit("a.py", 5.0, 3), hit("z.py", 9.0)]

    ordered = in_order(hits)

    assert [(h.path, h.start_line) for h in ordered] == [
        ("z.py", 1),
        ("a.py", 3),
        ("a.py", 20),
        ("b.py", 1),
    ]


def test_scores_that_differ_by_the_noise_of_32_bit_floats_are_a_tie():
    small = [hit("b.py", 1.0000002), hit("a.py", 1.0000001)]
    # A server and a local folder gave these two equal scores; rounding to six decimals parted them.
    large = [hit("b.py", 24.934252), hit("a.py", 24.934250)]

    assert [h.path for h in in_order(small)] == ["a.py", "b.py"]
    assert [h.path for h in in_order(large)] == ["a.py", "b.py"]


def test_scores_that_differ_more_than_that_keep_the_order_of_the_scores():
    hits = [hit("a.py", 24.9342), hit("b.py", 24.9343), hit("c.py", 0.51), hit("d.py", 0.50999)]

    assert [h.path for h in in_order(hits)] == ["b.py", "a.py", "c.py", "d.py"]
    # Two different cosines, 9e-7 apart: more than the noise, on two sides of a rounding step.
    close = [hit("a.py", 0.4866117), hit("b.py", 0.4866126)]
    assert [h.path for h in in_order(close)] == ["b.py", "a.py"]


def test_the_same_ties_give_the_same_ranking_whatever_order_the_index_returns_them_in():
    tied = [hit(f"f{n:02d}.py", 4.0) for n in range(12)]
    better = [hit("top.py", 8.0)]
    rankings = {
        tuple(h.path for h in ranked(fetcher(better + tied, seed), 5)) for seed in range(20)
    }

    assert rankings == {("top.py", "f00.py", "f01.py", "f02.py", "f03.py")}


def test_a_tie_that_reaches_over_the_cut_is_followed_until_it_ends():
    tied = [hit(f"f{n:02d}.py", 4.0) for n in range(40)]
    fetch = fetcher(tied, shuffle_seed=3)

    result = ranked(fetch, 3)

    assert [h.path for h in result] == ["f00.py", "f01.py", "f02.py"]
    assert fetch.calls == [4, 8, 16, 32, 64]  # the tie of 40 ends when the index runs out


def test_a_clean_cut_asks_the_index_once():
    hits = [hit(f"f{n}.py", 10.0 - n) for n in range(6)]
    fetch = fetcher(hits)

    result = ranked(fetch, 3)

    assert [h.path for h in result] == ["f0.py", "f1.py", "f2.py"]
    assert fetch.calls == [4]


def test_fewer_hits_than_the_limit_are_all_returned():
    fetch = fetcher([hit("a.py", 2.0), hit("b.py", 1.0)])

    assert [h.path for h in ranked(fetch, 5)] == ["a.py", "b.py"]
    assert ranked(fetcher([]), 5) == []
