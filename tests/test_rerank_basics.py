from collections.abc import Sequence

import pytest

from coderag.config import Settings
from coderag.index.store import Hit
from coderag.rerank.base import Reranked, Reranker, RerankError, RerankStats
from coderag.rerank.documents import (
    DocumentMode,
    EmbeddingTexts,
    chunk_text,
    document_reader,
)
from coderag.rerank.noop import NoopReranker
from coderag.rerank.pipeline import rerank_hits


def hit(name: str, score: float = 0.5, text: str | None = None) -> Hit:
    return Hit(
        score=score,
        chunk_id=f"id-{name}",
        path=f"app/{name}.py",
        qualified_name=name,
        kind="function",
        start_line=1,
        end_line=3,
        is_test=False,
        text=text if text is not None else f"def {name}(): ...",
    )


class Scripted:
    """A reranker that gives the scores it was told to, and keeps what it was asked."""

    model = "scripted"

    def __init__(self, scores: Sequence[float]) -> None:
        self._scores = tuple(scores)
        self.stats = RerankStats()
        self.asked: list[tuple[str, list[str]]] = []

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        self.asked.append((query, list(documents)))
        return Reranked(scores=self._scores, tokens=7, seconds=0.25)


def test_noop_keeps_the_order_it_is_given():
    result = NoopReranker().rerank("q", ["a", "b", "c"])

    assert result.scores == (3.0, 2.0, 1.0)
    assert result.tokens == 0 and not result.from_cache


def test_noop_is_a_reranker_and_counts_what_it_was_given():
    reranker = NoopReranker()

    reranker.rerank("q", ["a", "b"])

    assert isinstance(reranker, Reranker)
    assert reranker.model == "noop"
    assert (reranker.stats.calls, reranker.stats.documents) == (1, 2)


def test_rerank_hits_sorts_by_the_score_and_remembers_the_place_before():
    hits = [hit("a", 0.9), hit("b", 0.8), hit("c", 0.7)]
    reranker = Scripted([0.1, 0.9, 0.5])

    ranked, result = rerank_hits(reranker, "question", hits, chunk_text)

    assert [item.hit.qualified_name for item in ranked] == ["b", "c", "a"]
    assert [item.before_rank for item in ranked] == [2, 3, 1]
    assert [item.before_score for item in ranked] == [0.8, 0.7, 0.9]
    assert [item.score for item in ranked] == [0.9, 0.5, 0.1]
    assert result.tokens == 7


def test_rerank_hits_gives_the_reranker_the_question_and_the_texts_in_order():
    hits = [hit("a", text="AAA"), hit("b", text="BBB")]
    reranker = Scripted([0.2, 0.1])

    rerank_hits(reranker, "where is a", hits, chunk_text)

    assert reranker.asked == [("where is a", ["AAA", "BBB"])]


def test_a_tie_keeps_the_order_of_the_hybrid_search():
    hits = [hit("a"), hit("b"), hit("c"), hit("d")]

    ranked, _ = rerank_hits(Scripted([0.5, 0.9, 0.5, 0.5]), "q", hits, chunk_text)

    assert [item.hit.qualified_name for item in ranked] == ["b", "a", "c", "d"]


def test_the_limit_cuts_after_sorting():
    hits = [hit("a"), hit("b"), hit("c")]

    ranked, _ = rerank_hits(Scripted([0.1, 0.2, 0.3]), "q", hits, chunk_text, limit=2)

    assert [item.hit.qualified_name for item in ranked] == ["c", "b"]


def test_no_candidates_ask_the_reranker_nothing():
    reranker = Scripted([])

    ranked, result = rerank_hits(reranker, "q", [], chunk_text)

    assert ranked == [] and result.scores == () and reranker.asked == []


def test_a_wrong_number_of_scores_is_an_error():
    with pytest.raises(RerankError, match="1 scores for 2 candidates"):
        rerank_hits(Scripted([0.5]), "q", [hit("a"), hit("b")], chunk_text)


def test_embedding_texts_are_found_by_chunk_id_and_fall_back_to_the_text():
    texts = EmbeddingTexts({"id-a": "# app/a.py :: a\ndef a(): ..."})

    assert texts(hit("a")) == "# app/a.py :: a\ndef a(): ..."
    assert texts.missing == 0
    assert texts(hit("b", text="own text")) == "own text"
    assert texts.missing == 1


def test_the_document_reader_of_the_text_mode_is_the_chunk_text():
    reader = document_reader(DocumentMode.TEXT, Settings().fastapi_repo_path, Settings())

    assert reader is chunk_text
    assert reader(hit("a", text="own")) == "own"


def test_the_embedding_reader_is_made_from_the_repository(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("def read_items():\n    return []\n")
    settings = Settings()

    reader = document_reader(DocumentMode.EMBEDDING, tmp_path, settings)

    assert isinstance(reader, EmbeddingTexts)
    chunk_ids = list(reader._texts)
    assert chunk_ids
    text = reader._texts[chunk_ids[0]]
    assert text.startswith("# app/main.py")
    assert "def read_items" in text
