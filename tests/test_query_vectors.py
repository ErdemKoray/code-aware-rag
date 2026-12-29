"""The same question gets the same vector, and so the same order (S24).

The embedding service answers one text with slightly different numbers each time. The embedder
here answers with entirely different ones, so a second call that reached it would show at once.
"""

import sqlite3

from service_helpers import DIM, MODEL, index_it, make_engine, service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.context.build import ContextParams
from coderag.embed.cache import QueryCache, RememberingEmbedder
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.service.engine import Engine

QUESTION = "list the items read_items"


class Wobbly(FakeEmbedder):
    """Never gives the same query vector twice."""

    def __init__(self) -> None:
        super().__init__(dim=DIM, model=MODEL)
        self.asked: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.asked.append(text)
        return super().embed_query(f"{text} {'wobble ' * len(self.asked)}{len(self.asked)}")


def rows(path) -> list[tuple[str, str]]:
    with sqlite3.connect(path) as connection:
        found = connection.execute("SELECT key, text FROM queries ORDER BY rowid").fetchall()
    connection.close()
    return found


def test_a_question_asked_again_is_not_sent_again(tmp_path):
    inner = Wobbly()
    embedder = RememberingEmbedder(inner, tmp_path / "queries.sqlite")

    first = embedder.embed_query("q")
    again = embedder.embed_query("q")
    other = RememberingEmbedder(inner, tmp_path / "queries.sqlite").embed_query("q")

    assert first == again == other
    assert inner.asked == ["q"]


def test_no_question_is_written_down(tmp_path):
    path = tmp_path / "queries.sqlite"

    RememberingEmbedder(Wobbly(), path).embed_query("a secret question")

    assert [text for _, text in rows(path)] == [""]
    assert b"a secret question" not in path.read_bytes()


def test_only_the_newest_questions_are_kept_and_those_of_an_evaluation_stay(tmp_path):
    path = tmp_path / "queries.sqlite"
    cache = QueryCache.open(path)
    measured = [float(n) for n in range(DIM)]
    cache.put(MODEL, DIM, "a golden question", measured)
    cache.close()
    inner = Wobbly()
    embedder = RememberingEmbedder(inner, path, keep=2)

    for question in ("one", "two", "three"):
        embedder.embed_query(question)

    assert sorted(text for _, text in rows(path)) == ["", "", "a golden question"]
    assert embedder.embed_query("a golden question") == measured
    embedder.embed_query("three")  # still kept
    embedder.embed_query("one")  # was dropped, so it is asked again
    assert inner.asked == ["one", "two", "three", "one"]


def test_the_first_vector_written_stays(tmp_path):
    cache = QueryCache.open(tmp_path / "queries.sqlite")
    first = [1.0] * DIM

    assert cache.remember(MODEL, DIM, "q", first) == first
    assert cache.remember(MODEL, DIM, "q", [2.0] * DIM) == first
    cache.close()


def test_a_cache_that_cannot_be_used_does_not_stop_a_question(tmp_path):
    path = tmp_path / "not-a-database"
    path.write_bytes(b"this is not SQLite" * 100)
    inner = Wobbly()

    vector = RememberingEmbedder(inner, path).embed_query("q")

    assert len(vector) == DIM and inner.asked == ["q"]


def test_the_service_searches_the_same_question_in_the_same_order(monkeypatch, tmp_path):
    settings = service_env(monkeypatch, tmp_path)
    inner = Wobbly()
    engine = Engine(settings, lambda _: inner, lambda _s, _m: FakeGenerator())
    try:
        index_it(engine)
        chosen = ContextParams()

        first = engine.search(QUESTION, limit=10)
        again = engine.search(QUESTION, limit=10)
        pack = engine.context(QUESTION, chosen).render()
        same = engine.context(QUESTION, chosen).render()
    finally:
        engine.close()

    assert [(item.hit.chunk_id, item.score) for item in first] == [
        (item.hit.chunk_id, item.score) for item in again
    ]
    assert pack == same
    assert inner.asked == [QUESTION]


def test_the_commands_ask_for_a_question_once(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    engine = make_engine(cli.Settings())
    try:
        index_it(engine)
    finally:
        engine.close()
    inner = Wobbly()
    monkeypatch.setattr(cli, "make_embedder", lambda settings: inner)
    monkeypatch.setattr(cli, "make_generator", lambda settings, model: FakeGenerator(model))
    runner = CliRunner()

    searches = [runner.invoke(app, ["search", QUESTION]) for _ in range(2)]
    contexts = [runner.invoke(app, ["context", QUESTION]) for _ in range(2)]
    answers = [runner.invoke(app, ["ask", QUESTION]) for _ in range(2)]

    for first, again in (searches, contexts, answers):
        assert first.exit_code == 0, first.output
        assert first.stdout == again.stdout
    assert inner.asked == [QUESTION]
    assert "from the answer cache" in answers[1].stderr
