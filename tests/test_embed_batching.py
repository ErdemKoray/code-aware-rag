import pytest

from coderag.embed.batching import batch_end, make_batches


def size(text: str) -> int:
    return len(text)


def test_no_texts_no_batches():
    assert make_batches([], size) == []


def test_texts_stay_in_order_and_none_is_lost():
    texts = [f"t{i}" for i in range(10)]

    batches = make_batches(texts, size, max_texts=4)

    assert batches == [texts[0:4], texts[4:8], texts[8:10]]
    assert [t for batch in batches for t in batch] == texts


def test_a_run_ends_before_the_text_that_passes_the_token_budget():
    batches = make_batches(["aaaa", "bbbb", "cccc", "dd"], size, max_texts=100, max_tokens=9)

    assert batches == [["aaaa", "bbbb"], ["cccc", "dd"]]


def test_a_batch_may_reach_the_budget_exactly():
    assert make_batches(["aaaa", "bbbb"], size, max_tokens=8) == [["aaaa", "bbbb"]]


def test_a_text_over_the_budget_has_a_batch_of_its_own():
    batches = make_batches(["a", "b" * 50, "c"], size, max_texts=100, max_tokens=10)

    assert batches == [["a"], ["b" * 50], ["c"]]


def test_the_first_text_over_the_budget_does_not_start_with_an_empty_batch():
    assert make_batches(["b" * 50], size, max_tokens=10) == [["b" * 50]]


@pytest.mark.parametrize("kwargs", [{"max_texts": 0}, {"max_tokens": 0}, {"max_texts": -1}])
def test_limits_must_be_positive(kwargs):
    with pytest.raises(ValueError, match="positive"):
        make_batches(["a"], size, **kwargs)


def test_batch_end_gives_the_end_of_the_run_that_starts_at_a_position():
    texts = ["aaaa", "bbbb", "cccc", "dd"]

    assert batch_end(texts, 0, size, max_texts=100, max_tokens=9) == 2
    assert batch_end(texts, 2, size, max_texts=100, max_tokens=9) == 4
    assert batch_end(texts, 1, size, max_texts=1, max_tokens=100) == 2
    assert batch_end(texts, 4, size) == 4  # nothing left


def test_batch_end_always_takes_at_least_one_text():
    assert batch_end(["b" * 50, "c"], 0, size, max_tokens=10) == 1


def test_the_budget_may_change_between_two_runs():
    texts = ["aaaa"] * 6

    assert batch_end(texts, 0, size, max_tokens=100) == 6
    assert batch_end(texts, 0, size, max_tokens=8) == 2


def test_defaults_keep_a_request_under_the_service_limits():
    texts = ["x" * 3_000] * 500  # 1 000 estimated tokens each at 3 bytes per token

    batches = make_batches(texts, lambda t: len(t) // 3)

    assert all(len(batch) <= 128 for batch in batches)
    assert all(sum(len(t) // 3 for t in batch) <= 100_000 for batch in batches)
    assert sum(len(batch) for batch in batches) == 500
