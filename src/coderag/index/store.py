"""The vector store: one Qdrant collection with a point per chunk (decisions G3 to G6, H1).

Each point has two named vectors, a dense one (`dense`, from the embedding model) and a sparse
one (`sparse`, made on this machine from the same text, see `index.sparse`), and a payload that
says where the chunk is (`file_path`, `qualified_name`, `start_line`, `end_line`), what it is
(`kind`, `is_test`), which chunk it is (`chunk_id`), the chunk's own text, and what it was
embedded from (`text_hash` of the embedding text, `embedding_model`). The point id is a UUID
derived from the chunk id, so the same chunk always lands on the same point and an upsert
replaces it.

Local mode (a folder, one process at a time) and server mode (a URL) use the same code: the
connection is the difference (`client_options`), and that a server is asked for an exact search.
A server would otherwise search large collections approximately, through its HNSW graph; local
mode always compares every vector, and the two must rank alike (S22). A repository is thousands
of chunks, where an exact search takes milliseconds.
"""

import hashlib
import uuid
import warnings
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models
from qdrant_client.local.qdrant_local import QdrantLocal

from coderag.chunking.model import Chunk, ChunkKind
from coderag.config import Settings
from coderag.index.sparse import DEFAULT_AVERAGE_LENGTH, SparseEncoder, SparseVec, document_text
from coderag.languages import language_of

VECTOR_NAME = "dense"
SPARSE_NAME = "sparse"
# The collection's own metadata: the average document length the sparse weights were made with.
AVERAGE_LENGTH_KEY = "sparse_average_length"
# Fixed once: it decides every point id, so changing it would orphan every index.
_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/ErdemKoray/code-aware-rag/chunk")


class IndexMismatchError(Exception):
    """The collection on disk was built for another vector size or model."""


def point_id(chunk_id: str) -> str:
    """The point id of a chunk: a UUID that depends on nothing but the chunk id."""
    return str(uuid.uuid5(_NAMESPACE, chunk_id))


def text_hash(text: str) -> str:
    """A short fingerprint of an embedding text: what the stored vector was made from."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def embed_hash_of(embedding_text: str) -> str:
    """What decides that a dense vector is out of date: the embedding text without its lines.

    The header of an embedding text ends with the line range of the chunk; a chunk that only
    moves to other lines keeps this fingerprint and so keeps its vector (decision J3).
    """
    return text_hash(document_text(embedding_text))


def client_options(settings: Settings) -> dict[str, Any]:
    """The arguments of QdrantClient: a server when a URL is set, else a folder."""
    if settings.qdrant_url:
        return {"url": settings.qdrant_url}
    return {"path": str(settings.qdrant_path)}


def connect(settings: Settings) -> QdrantClient:
    """Open the Qdrant of the settings (the folder is created for local mode)."""
    options = client_options(settings)
    if "path" in options:
        Path(options["path"]).mkdir(parents=True, exist_ok=True)
    return QdrantClient(**options)


@dataclass(frozen=True, slots=True)
class Hit:
    """One search result."""

    score: float
    chunk_id: str
    path: str
    qualified_name: str | None
    kind: str
    start_line: int
    end_line: int
    is_test: bool
    text: str


def payload_of(chunk: Chunk, fingerprint: str, model: str) -> dict[str, Any]:
    payload = {
        "chunk_id": chunk.id,
        "file_path": chunk.path,
        "qualified_name": chunk.qualname,
        "kind": chunk.kind.value,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "is_test": chunk.is_test,
        "part": chunk.part,
        "part_count": chunk.part_count,
        "text": chunk.text,
        "text_hash": fingerprint,
        "embedding_model": model,
    }
    if chunk.kind is ChunkKind.DOC_SECTION:  # code points keep the payload they have
        payload |= {"language": "markdown", "includes": list(chunk.includes)}
    elif chunk.kind is ChunkKind.SECTION:
        payload |= {"language": language_of(chunk.path)}
    return payload


def payload_for(chunk: Chunk, embedding_text: str, model: str) -> dict[str, Any]:
    """The whole payload of a chunk that is embedded from `embedding_text`."""
    return {
        **payload_of(chunk, text_hash(embedding_text), model),
        "embed_hash": embed_hash_of(embedding_text),
    }


class ChunkStore:
    def __init__(self, client: QdrantClient, collection: str, dim: int, model: str) -> None:
        self._client = client
        self._collection = collection
        self._dim = dim
        self._model = model
        self._encoder: SparseEncoder | None = None

    @classmethod
    def reader(cls, client: QdrantClient, collection: str) -> "ChunkStore":
        """A store that only searches: without the embedder it cannot fill the index."""
        return cls(client, collection, dim=0, model="")

    @property
    def collection(self) -> str:
        return self._collection

    @property
    def client(self) -> QdrantClient:
        """For opening another collection beside this one (a local folder allows one client)."""
        return self._client

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def model(self) -> str:
        return self._model

    def close(self) -> None:
        self._client.close()

    def _search_params(self, using: str) -> models.SearchParams | None:
        """How a server is asked so that it ranks like local mode, which is told nothing.

        Exact search, because local mode is exact. For words also the IDF of the points that are
        there now: without a corpus a server counts superseded versions of updated points until
        its segments are optimised, and the scores drift. An empty filter is every point.
        """
        if isinstance(getattr(self._client, "_client", None), QdrantLocal):
            return None
        if using != SPARSE_NAME:
            return models.SearchParams(exact=True)
        return models.SearchParams(exact=True, idf=models.IdfCorpusParams(corpus=models.Filter()))

    @property
    def encoder(self) -> SparseEncoder:
        """The sparse encoder of this collection (its average length is kept in the collection)."""
        if self._encoder is None:
            metadata = self._client.get_collection(self._collection).config.metadata or {}
            length = metadata.get(AVERAGE_LENGTH_KEY)
            if not isinstance(length, int | float) or length <= 0:
                raise IndexMismatchError(
                    f"collection {self._collection!r} has no sparse average length; "
                    "make it again with `rag migrate-sparse` or `rag index --recreate`"
                )
            self._encoder = SparseEncoder(float(length))
        return self._encoder

    # --- the collection --------------------------------------------------------------------

    def ensure(
        self, recreate: bool = False, average_length: float = DEFAULT_AVERAGE_LENGTH
    ) -> bool:
        """Make sure the collection exists with the right vectors; True if it was created.

        An existing collection with another vector size, or without the sparse vector, is an
        error (the embedder changed, or the collection is from before sprint 09), unless
        `recreate` is set: then it is dropped and made again. `average_length` (the mean number
        of tokens of the chunks, `index.sparse.average_length`) is kept in the new collection:
        the sparse weights of every document depend on it.
        """
        self._encoder = None
        if self._client.collection_exists(self._collection):
            if not recreate:
                self._check_vector()
                return False
            # Local mode keeps the old points in its storage when a collection of the same
            # name is dropped and made again, so they are emptied out first.
            self._client.delete(
                self._collection, points_selector=models.FilterSelector(filter=models.Filter())
            )
            self._client.delete_collection(self._collection)
        self._client.create_collection(
            self._collection,
            vectors_config={
                VECTOR_NAME: models.VectorParams(size=self._dim, distance=models.Distance.COSINE)
            },
            # The IDF modifier weighs every query term by how rare it is in the collection.
            sparse_vectors_config={
                SPARSE_NAME: models.SparseVectorParams(modifier=models.Modifier.IDF)
            },
            metadata={AVERAGE_LENGTH_KEY: average_length},
        )
        # Payload indexes speed up the filters on a server; local mode ignores them and says so.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for field, schema in (
                ("file_path", models.PayloadSchemaType.KEYWORD),
                ("kind", models.PayloadSchemaType.KEYWORD),
                ("is_test", models.PayloadSchemaType.BOOL),
            ):
                self._client.create_payload_index(self._collection, field, schema)
        return True

    def _check_vector(self) -> None:
        params = self._client.get_collection(self._collection).config.params
        dense = params.vectors.get(VECTOR_NAME) if isinstance(params.vectors, dict) else None
        if dense is None or dense.size != self._dim:
            found = "no dense vector" if dense is None else f"vectors of {dense.size} numbers"
            raise IndexMismatchError(
                f"collection {self._collection!r} has {found}, the embedder gives {self._dim}; "
                "index again with --recreate"
            )
        if SPARSE_NAME not in (params.sparse_vectors or {}):
            raise IndexMismatchError(
                f"collection {self._collection!r} has no sparse vector (it was made before "
                "sprint 09); copy it with `rag migrate-sparse` or index again with --recreate"
            )
        _ = self.encoder  # fails if the average length is missing

    def count(self) -> int:
        return self._client.count(self._collection, exact=True).count

    # --- the points ------------------------------------------------------------------------

    def existing(self) -> dict[str, str]:
        """What is stored: point id -> fingerprint of the text it was embedded from.

        Points made by another embedding model are an error: their vectors cannot be compared
        with the ones this embedder makes.
        """
        found: dict[str, str] = {}
        offset = None
        while True:
            records, offset = self._client.scroll(
                self._collection,
                limit=1_000,
                offset=offset,
                with_payload=["text_hash", "embedding_model"],
                with_vectors=False,
            )
            for record in records:
                payload = record.payload or {}
                if payload.get("embedding_model") != self._model:
                    raise IndexMismatchError(
                        f"collection {self._collection!r} was made with "
                        f"{payload.get('embedding_model')!r}, the embedder is {self._model!r}; "
                        "index again with --recreate"
                    )
                found[str(record.id)] = payload.get("text_hash", "")
            if offset is None:
                return found

    def upsert(
        self, chunks: Sequence[Chunk], texts: Sequence[str], vectors: Sequence[Sequence[float]]
    ) -> None:
        """Store chunks with the dense vectors made from their embedding texts.

        The sparse vector of each chunk is made here, from the same text.
        """
        if not len(chunks) == len(texts) == len(vectors):
            raise ValueError("chunks, texts and vectors must be as many")
        self.put(
            [point_id(chunk.id) for chunk in chunks],
            [
                payload_for(chunk, text, self._model)
                for chunk, text in zip(chunks, texts, strict=True)
            ],
            vectors,
            texts,
        )

    def put(
        self,
        ids: Sequence[str],
        payloads: Sequence[dict[str, Any]],
        vectors: Sequence[Sequence[float]],
        texts: Sequence[str],
    ) -> None:
        """Store points whose payload and dense vector are ready (the sparse one is made here)."""
        if not len(ids) == len(payloads) == len(vectors) == len(texts):
            raise ValueError("ids, payloads, vectors and texts must be as many")
        encoder = self.encoder
        points = []
        for point, payload, vector, text in zip(ids, payloads, vectors, texts, strict=True):
            sparse = encoder.document(document_text(text))
            points.append(
                models.PointStruct(
                    id=point,
                    vector={VECTOR_NAME: list(vector), SPARSE_NAME: _qdrant_sparse(sparse)},
                    payload=payload,
                )
            )
        if points:
            self._client.upsert(self._collection, points=points)

    def put_records(self, records: Sequence[models.Record]) -> None:
        """Store points read from another collection, both vectors and payload as they are."""
        if records:
            self._client.upsert(
                self._collection,
                points=[
                    models.PointStruct(id=r.id, vector=r.vector, payload=r.payload) for r in records
                ],
            )

    def payloads(self) -> dict[str, dict[str, Any]]:
        """The payload of every point, by point id (no vectors are read).

        Points made by another embedding model are an error: their vectors cannot be compared
        with the ones this embedder makes.
        """
        found: dict[str, dict[str, Any]] = {}
        for record in self.records():
            payload = dict(record.payload or {})
            if payload.get("embedding_model") != self._model:
                raise IndexMismatchError(
                    f"collection {self._collection!r} was made with "
                    f"{payload.get('embedding_model')!r}, the embedder is {self._model!r}; "
                    "index again with --recreate"
                )
            found[str(record.id)] = payload
        return found

    def update_payloads(self, chunks: Sequence[Chunk], texts: Sequence[str]) -> None:
        """Bring the payload of these points up to date (lines, fingerprints); no vector changes.

        For chunks whose dense vector is still right: they only moved to other lines.
        """
        if len(chunks) != len(texts):
            raise ValueError("chunks and texts must be as many")
        for chunk, text in zip(chunks, texts, strict=True):
            self._client.set_payload(
                self._collection,
                payload=payload_for(chunk, text, self._model),
                points=[point_id(chunk.id)],
            )

    def set_embed_hashes(self, hashes: dict[str, str]) -> None:
        """Write `embed_hash` into the payload of points made before it existed."""
        for point, value in hashes.items():
            self._client.set_payload(
                self._collection, payload={"embed_hash": value}, points=[point]
            )

    def set_average_length(self, average_length: float) -> None:
        """Change the average document length the sparse weights are made with.

        Every sparse vector of the collection has to be made again afterwards (`replace_sparse`):
        the weights of the stored ones were made with the old length.
        """
        self._client.update_collection(
            self._collection, metadata={AVERAGE_LENGTH_KEY: average_length}
        )
        self._encoder = None

    def replace_sparse(self, ids: Sequence[str], texts: Sequence[str]) -> None:
        """Make the sparse vector of these points again from their embedding texts.

        The dense vectors and the payloads are not touched.
        """
        if len(ids) != len(texts):
            raise ValueError("ids and texts must be as many")
        encoder = self.encoder
        points = [
            models.PointVectors(
                id=point,
                vector={SPARSE_NAME: _qdrant_sparse(encoder.document(document_text(text)))},
            )
            for point, text in zip(ids, texts, strict=True)
        ]
        if points:
            self._client.update_vectors(self._collection, points=points)

    def delete(self, point_ids: Sequence[str]) -> None:
        if point_ids:
            self._client.delete(
                self._collection, points_selector=models.PointIdsList(points=list(point_ids))
            )

    def records(self, with_vectors: bool = False, batch: int = 500) -> Iterator[models.Record]:
        """Every point of the collection, with its payload (and vectors when asked)."""
        offset = None
        while True:
            found, offset = self._client.scroll(
                self._collection,
                limit=batch,
                offset=offset,
                with_payload=True,
                with_vectors=with_vectors,
            )
            yield from found
            if offset is None:
                return

    def retrieve(self, ids: Sequence[str]) -> list[models.Record]:
        """The points with these ids, payload and vectors."""
        return self._client.retrieve(
            self._collection, ids=list(ids), with_payload=True, with_vectors=True
        )

    def get_chunks(self, chunk_ids: Sequence[str]) -> list[Hit]:
        """The chunks with these ids, in the order asked; an id the index does not hold is left
        out. Each has the score 0: it was not found by a search."""
        if not chunk_ids:
            return []
        points = self._client.retrieve(
            self._collection,
            ids=[point_id(chunk_id) for chunk_id in chunk_ids],
            with_payload=True,
            with_vectors=False,
        )
        by_id = {}
        for point in points:
            payload = point.payload or {}
            by_id[payload["chunk_id"]] = Hit(
                score=0.0,
                chunk_id=payload["chunk_id"],
                path=payload["file_path"],
                qualified_name=payload["qualified_name"],
                kind=payload["kind"],
                start_line=payload["start_line"],
                end_line=payload["end_line"],
                is_test=payload["is_test"],
                text=payload["text"],
            )
        return [by_id[chunk_id] for chunk_id in chunk_ids if chunk_id in by_id]

    # --- search ----------------------------------------------------------------------------

    def search(
        self,
        vector: Sequence[float],
        limit: int = 10,
        kinds: Sequence[str] = (),
        include_tests: bool = True,
        paths: Sequence[str] = (),
    ) -> list[Hit]:
        """The chunks nearest to a vector, best first; optionally only some kinds, no tests, or
        only those of some files."""
        return self._query(list(vector), VECTOR_NAME, limit, kinds, include_tests, paths)

    def search_sparse(
        self,
        query: str,
        limit: int = 10,
        kinds: Sequence[str] = (),
        include_tests: bool = True,
        paths: Sequence[str] = (),
    ) -> list[Hit]:
        """The chunks whose words fit a query best (BM25), best first; no embedding is made."""
        vector = self.encoder.query(query)
        if not len(vector):
            return []
        return self._query(_qdrant_sparse(vector), SPARSE_NAME, limit, kinds, include_tests, paths)

    def _query(
        self,
        query: list[float] | models.SparseVector,
        using: str,
        limit: int,
        kinds: Sequence[str],
        include_tests: bool,
        paths: Sequence[str] = (),
    ) -> list[Hit]:
        must: list[models.Condition] = []
        if paths:
            files = models.MatchAny(any=list(paths))
            must.append(models.FieldCondition(key="file_path", match=files))
        if kinds:
            must.append(models.FieldCondition(key="kind", match=models.MatchAny(any=list(kinds))))
        if not include_tests:
            must.append(models.FieldCondition(key="is_test", match=models.MatchValue(value=False)))

        def fetch(count: int) -> list[Hit]:
            found = self._client.query_points(
                self._collection,
                query=query,
                using=using,
                limit=count,
                query_filter=models.Filter(must=must) if must else None,
                search_params=self._search_params(using),
                with_payload=True,
            ).points
            return [_hit_of(point) for point in found]

        return ranked(fetch, limit)


def _hit_of(point: models.ScoredPoint) -> Hit:
    payload = point.payload or {}
    return Hit(
        score=point.score,
        chunk_id=payload["chunk_id"],
        path=payload["file_path"],
        qualified_name=payload["qualified_name"],
        kind=payload["kind"],
        start_line=payload["start_line"],
        end_line=payload["end_line"],
        is_test=payload["is_test"],
        text=payload["text"],
    )


SCORE_DIGITS = 6  # scores equal to this many decimals are a tie
# So are scores this close, relative to their size: a few units in the last place of the 32-bit
# floats the index computes in, which a local folder and a server round differently.
SCORE_NOISE = 2e-7
MAX_FETCH = 4096  # how far a tie at the cut may be followed


def tied(a: float, b: float) -> bool:
    if round(a, SCORE_DIGITS) == round(b, SCORE_DIGITS):
        return True
    return abs(a - b) <= SCORE_NOISE * max(abs(a), abs(b))


def in_order(hits: Sequence[Hit]) -> list[Hit]:
    """The order of results: best score first, ties by path, line and chunk id (decision L2).

    The vector index returns equal scores in an order that depends on how its storage is laid
    out, so the same query could rank tied chunks differently after an unrelated change of the
    index. The path, the first line and the chunk id belong to the chunk alone. A tie is a run of
    scores each tied with the one before it: rounding alone would part two equal scores that
    happen to lie on either side of a step.
    """
    ordered: list[Hit] = []
    run: list[Hit] = []

    def close() -> None:
        ordered.extend(sorted(run, key=lambda hit: (hit.path, hit.start_line, hit.chunk_id)))
        run.clear()

    for hit in sorted(hits, key=lambda hit: -hit.score):
        if run and not tied(run[-1].score, hit.score):
            close()
        run.append(hit)
    close()
    return ordered


def ranked(fetch: Callable[[int], list[Hit]], limit: int) -> list[Hit]:
    """The best `limit` hits in a fixed order, whatever order the index gave equal scores in.

    A tie that reaches over the cut would let the index choose which of its members come in, so
    more is fetched until the score at the cut is different from the one after it.
    """
    count = limit + 1
    while True:
        found = fetch(count)
        if len(found) < count or count >= MAX_FETCH:
            break
        if not tied(found[limit - 1].score, found[limit].score):
            break
        count = min(count * 2, MAX_FETCH)
    return in_order(found)[:limit]


def _qdrant_sparse(vector: SparseVec) -> models.SparseVector:
    return models.SparseVector(indices=list(vector.indices), values=list(vector.values))
