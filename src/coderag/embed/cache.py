"""A local cache of query vectors, so the embedding service is asked once per question (S11, S24).

A query vector is a function of the model, the vector size and the text: the cache key is the
sha256 of the three. The same question is then never sent twice, which makes an evaluation free
after its first run and its scores the same every time (the service answers the same text with
slightly different numbers from one call to the next).

`CachedQueryEmbedder` is an `Embedder` that answers `embed_query` from the cache and makes the
real embedder only when a query is missing, so a run whose queries are all cached needs no API
key and sends nothing. The vectors never expire: delete the file to ask the service again.

`RememberingEmbedder` is what `rag ask`, `rag search` and the service use (S24). The service
answers the same text with slightly different numbers from one call to the next, which is enough
to swap two results, change the context and miss the answer cache; with the cache the same
question gets the same vector and so the same order. These rows keep no question, only its hash,
and only the newest `KEPT_QUERIES` of them stay. The rows of an evaluation, which carry their
text, are never dropped, and a question the evaluation has asked gets the vector it was measured
with.
"""

import hashlib
import logging
import sqlite3
import struct
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from coderag.embed.base import Embedder, EmbedStats

KEPT_QUERIES = 10_000  # vectors of questions that were asked (not evaluated), about 80 MB
log = logging.getLogger("coderag.embed")

_DDL = """
CREATE TABLE IF NOT EXISTS queries (
    key        TEXT PRIMARY KEY,
    model      TEXT NOT NULL,
    dim        INTEGER NOT NULL,
    text       TEXT NOT NULL,
    vector     BLOB NOT NULL,
    created_at REAL NOT NULL
);
"""


def cache_key(model: str, dim: int, text: str) -> str:
    return hashlib.sha256(f"{model}\0{dim}\0query\0{text}".encode()).hexdigest()


class QueryCache:
    """The cached query vectors in a SQLite file (or in memory with `":memory:"`)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    @classmethod
    def open(cls, path: Path | str) -> "QueryCache":
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path))
        connection.executescript(_DDL)
        connection.commit()
        return cls(connection)

    def close(self) -> None:
        self._db.close()

    def count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM queries").fetchone()[0])

    def get(self, model: str, dim: int, text: str) -> list[float] | None:
        row = self._db.execute(
            "SELECT vector FROM queries WHERE key = ?", (cache_key(model, dim, text),)
        ).fetchone()
        if row is None:
            return None
        return list(struct.unpack(f"<{dim}d", row[0]))

    def put(self, model: str, dim: int, text: str, vector: Sequence[float]) -> None:
        self._insert("INSERT OR REPLACE", model, dim, text, text, vector)
        self._db.commit()

    def remember(
        self, model: str, dim: int, text: str, vector: Sequence[float], keep: int = KEPT_QUERIES
    ) -> list[float]:
        """Keep the vector of a question that was asked, without its text, and give back the one
        that is kept: the first that was written, when two processes asked at once. Only the
        newest `keep` such rows stay."""
        self._insert("INSERT OR IGNORE", model, dim, text, "", vector)
        self._db.execute(
            "DELETE FROM queries WHERE text = '' AND rowid NOT IN ("
            "SELECT rowid FROM queries WHERE text = '' "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?)",
            (keep,),
        )
        self._db.commit()
        kept = self.get(model, dim, text)
        return list(vector) if kept is None else kept

    def _insert(
        self, verb: str, model: str, dim: int, text: str, shown: str, vector: Sequence[float]
    ) -> None:
        if len(vector) != dim:
            raise ValueError(f"a vector of {len(vector)} numbers cannot be cached as {dim}")
        self._db.execute(
            f"{verb} INTO queries (key, model, dim, text, vector, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                cache_key(model, dim, text),
                model,
                dim,
                shown,
                struct.pack(f"<{dim}d", *vector),
                time.time(),
            ),
        )


class CachedQueryEmbedder:
    """Answers queries from the cache; the real embedder (made on the first miss) does the rest."""

    def __init__(
        self, cache: QueryCache, model: str, dim: int, make_embedder: Callable[[], Embedder]
    ) -> None:
        self._cache = cache
        self._model = model
        self._dim = dim
        self._make = make_embedder
        self._inner: Embedder | None = None
        self.cached = 0  # queries answered from the cache
        self.sent = 0  # queries sent to the embedding service

    @property
    def model(self) -> str:
        return self._model

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def stats(self) -> EmbedStats:
        """What the real embedder has done (nothing, if it was never needed)."""
        return self._inner.stats if self._inner is not None else EmbedStats()

    def _embedder(self) -> Embedder:
        if self._inner is None:
            inner = self._make()
            if inner.model != self._model or inner.dim != self._dim:
                raise ValueError(
                    f"the embedder is {inner.model!r} with {inner.dim} numbers, the cache is "
                    f"kept for {self._model!r} with {self._dim}"
                )
            self._inner = inner
        return self._inner

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embedder().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        vector = self._cache.get(self._model, self._dim, text)
        if vector is not None:
            self.cached += 1
            return vector
        vector = self._embedder().embed_query(text)
        self._cache.put(self._model, self._dim, text, vector)
        self.sent += 1
        return vector


class RememberingEmbedder:
    """An embedder that asks the service for a question once and keeps the vector in the query
    cache of the repository. The file is opened for each question, so threads may share one of
    these. A cache that cannot be used does not stop a question."""

    def __init__(self, inner: Embedder, path: Path | str, keep: int = KEPT_QUERIES) -> None:
        self._inner = inner
        self._path = path
        self._keep = keep

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dim(self) -> int:
        return self._inner.dim

    @property
    def stats(self) -> EmbedStats:
        return self._inner.stats

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        try:
            cache = QueryCache.open(self._path)
        except (sqlite3.Error, OSError) as error:
            log.warning("the query cache cannot be used (%s)", type(error).__name__)
            return self._inner.embed_query(text)
        try:
            vector = self._get(cache, text)
            if vector is None:
                vector = self._inner.embed_query(text)  # no transaction is open while waiting
                vector = self._remember(cache, text, vector)
            return vector
        finally:
            cache.close()

    def _get(self, cache: QueryCache, text: str) -> list[float] | None:
        try:
            return cache.get(self.model, self.dim, text)
        except sqlite3.Error as error:
            log.warning("the query cache cannot be read (%s)", type(error).__name__)
            return None

    def _remember(self, cache: QueryCache, text: str, vector: list[float]) -> list[float]:
        try:
            return cache.remember(self.model, self.dim, text, vector, self._keep)
        except sqlite3.Error as error:
            log.warning("the query cache cannot be written (%s)", type(error).__name__)
            return vector
