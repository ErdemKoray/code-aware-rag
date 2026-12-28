import sqlite3

from coderag.generate.base import Usage
from coderag.generate.cache import AnswerCache, cache_key

BASE = {"effort": "low", "max_tokens": 2000}


def key(**changes) -> str:
    arguments = {"model": "m", "question": "q", "context": "c", **BASE, **changes}
    return cache_key(**arguments)


def test_every_part_of_the_request_is_part_of_the_key():
    base = key()

    assert key() == base
    for changed in (
        key(model="other"),
        key(question="q2"),
        key(context="c2"),
        key(effort="high"),
        key(max_tokens=100),
        key(version="v2"),
        key(system="other instructions"),
    ):
        assert changed != base


def test_the_parts_cannot_run_into_each_other():
    assert key(question="ab", context="c") != key(question="a", context="bc")


def put(cache: AnswerCache, k: str, text: str = "STATUS: ANSWERED\nx") -> None:
    cache.put(
        k, model="m", question="q", context="c", text=text, usage=Usage(5, 6, 7, 8), seconds=1.5
    )


def test_an_answer_comes_back_as_it_went_in_with_the_usage_of_its_call():
    cache = AnswerCache.open(":memory:")
    put(cache, "k1")

    got = cache.get("k1")

    assert got is not None and got.text == "STATUS: ANSWERED\nx"
    assert got.usage == Usage(5, 6, 7, 8) and got.seconds == 1.5
    assert cache.get("k2") is None and cache.count() == 1


def test_it_is_kept_in_a_file_between_runs(tmp_path):
    path = tmp_path / "sub" / "answers.sqlite"
    first = AnswerCache.open(path)
    put(first, "k1")
    first.close()

    second = AnswerCache.open(path)

    assert second.get("k1") is not None
    second.close()


def test_a_damaged_row_is_a_miss():
    cache = AnswerCache.open(":memory:")
    put(cache, "k1")
    cache._db.execute("UPDATE answers SET usage = 'not json'")
    cache._db.commit()

    assert cache.get("k1") is None


def test_the_connection_is_a_plain_sqlite_one():
    assert isinstance(AnswerCache.open(":memory:")._db, sqlite3.Connection)
