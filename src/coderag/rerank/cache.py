"""A local cache of rerank answers, so an evaluation asks the reranking service once (S13).

What a reranker says is a function of the model, the query and the candidates it reads, in the
order they are given. The cache key is the sha256 of the model, the query and the content hash of
every candidate text, in order: change the model, the question, a candidate's text or the list,
and the call is made again; leave them, and it never is. The answer is kept with the tokens and
the seconds of the call that made it, so a report on a cached run can still say what a call costs.

`CachedReranker` is a `Reranker` that answers from the cache and makes the real reranker only
when a call is missing, so a run whose calls are all cached needs no API key and sends nothing.
The cache never expires: delete the file to ask the service again.
"""

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from coderag.rerank.base import Reranked, Reranker, RerankStats

_DDL = """
CREATE TABLE IF NOT EXISTS reranks (
    key        TEXT PRIMARY KEY,
    model      TEXT NOT NULL,
    query      TEXT NOT NULL,
    documents  INTEGER NOT NULL,
    scores     TEXT NOT NULL,
    tokens     INTEGER NOT NULL,
    seconds    REAL NOT NULL,
    created_at REAL NOT NULL
);
"""


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cache_key(model: str, query: str, documents: Sequence[str]) -> str:
    hashes = ",".join(content_hash(text) for text in documents)
    return hashlib.sha256(f"{model}\0{query}\0{hashes}".encode()).hexdigest()


class RerankCache:
    """The cached answers in a SQLite file (or in memory with `":memory:"`)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    @classmethod
    def open(cls, path: Path | str) -> "RerankCache":
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path))
        connection.executescript(_DDL)
        connection.commit()
        return cls(connection)

    def close(self) -> None:
        self._db.close()

    def count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM reranks").fetchone()[0])

    def get(self, model: str, query: str, documents: Sequence[str]) -> Reranked | None:
        row = self._db.execute(
            "SELECT scores, tokens, seconds FROM reranks WHERE key = ?",
            (cache_key(model, query, documents),),
        ).fetchone()
        if row is None:
            return None
        scores = tuple(json.loads(row[0]))
        if len(scores) != len(documents):
            return None  # a damaged row is a miss
        return Reranked(scores=scores, tokens=int(row[1]), seconds=float(row[2]), from_cache=True)

    def put(self, model: str, query: str, documents: Sequence[str], result: Reranked) -> None:
        if len(result.scores) != len(documents):
            raise ValueError(f"{len(result.scores)} scores cannot be cached for {len(documents)}")
        self._db.execute(
            "INSERT OR REPLACE INTO reranks "
            "(key, model, query, documents, scores, tokens, seconds, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cache_key(model, query, documents),
                model,
                query,
                len(documents),
                json.dumps(list(result.scores)),  # repr of a float: exact on the way back
                result.tokens,
                result.seconds,
                time.time(),
            ),
        )
        self._db.commit()


class CachedReranker:
    """Answers from the cache; the real reranker (made on the first miss) does the rest."""

    def __init__(
        self, cache: RerankCache, model: str, make_reranker: Callable[[], Reranker]
    ) -> None:
        self._cache = cache
        self._model = model
        self._make = make_reranker
        self._inner: Reranker | None = None
        self.cached = 0  # calls answered from the cache
        self.sent = 0  # calls sent to the service
        self.calls: list[Reranked] = []  # every answer, cached or not, in order

    @property
    def model(self) -> str:
        return self._model

    @property
    def stats(self) -> RerankStats:
        """What the real reranker has done (nothing, if it was never needed)."""
        return self._inner.stats if self._inner is not None else RerankStats()

    def _reranker(self) -> Reranker:
        if self._inner is None:
            inner = self._make()
            if inner.model != self._model:
                raise ValueError(
                    f"the reranker is {inner.model!r}, the cache is kept for {self._model!r}"
                )
            self._inner = inner
        return self._inner

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        if not documents:
            return Reranked(scores=())
        result = self._cache.get(self._model, query, documents)
        if result is not None:
            self.cached += 1
        else:
            result = self._reranker().rerank(query, documents)
            self._cache.put(self._model, query, documents, result)
            self.sent += 1
        self.calls.append(result)
        return result
