"""The vector store: one Qdrant collection with a point per chunk (decisions G3 to G6).

Each point has one named dense vector (`dense`) and a payload that says where the chunk is
(`file_path`, `qualified_name`, `start_line`, `end_line`), what it is (`kind`, `is_test`), which
chunk it is (`chunk_id`), the chunk's own text, and what it was embedded from (`text_hash` of the
embedding text, `embedding_model`). The point id is a UUID derived from the chunk id, so the same
chunk always lands on the same point and an upsert replaces it.

Local mode (a folder, one process at a time) and server mode (a URL) use the same code: the
connection is the only difference (`client_options`).
"""

import hashlib
import uuid
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from coderag.chunking.model import Chunk
from coderag.config import Settings

VECTOR_NAME = "dense"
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
    return {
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


class ChunkStore:
    def __init__(self, client: QdrantClient, collection: str, dim: int, model: str) -> None:
        self._client = client
        self._collection = collection
        self._dim = dim
        self._model = model

    @property
    def collection(self) -> str:
        return self._collection

    def close(self) -> None:
        self._client.close()

    # --- the collection --------------------------------------------------------------------

    def ensure(self, recreate: bool = False) -> bool:
        """Make sure the collection exists with the right vector; True if it was created.

        An existing collection with another vector size is an error (the embedder changed),
        unless `recreate` is set: then it is dropped and made again.
        """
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
        vectors = self._client.get_collection(self._collection).config.params.vectors
        params = vectors.get(VECTOR_NAME) if isinstance(vectors, dict) else None
        if params is None or params.size != self._dim:
            found = "no dense vector" if params is None else f"vectors of {params.size} numbers"
            raise IndexMismatchError(
                f"collection {self._collection!r} has {found}, the embedder gives {self._dim}; "
                "index again with --recreate"
            )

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
        """Store chunks with the vectors made from their embedding texts."""
        if not len(chunks) == len(texts) == len(vectors):
            raise ValueError("chunks, texts and vectors must be as many")
        points = [
            models.PointStruct(
                id=point_id(chunk.id),
                vector={VECTOR_NAME: list(vector)},
                payload=payload_of(chunk, text_hash(text), self._model),
            )
            for chunk, text, vector in zip(chunks, texts, vectors, strict=True)
        ]
        if points:
            self._client.upsert(self._collection, points=points)

    def delete(self, point_ids: Sequence[str]) -> None:
        if point_ids:
            self._client.delete(
                self._collection, points_selector=models.PointIdsList(points=list(point_ids))
            )

    # --- search ----------------------------------------------------------------------------

    def search(
        self,
        vector: Sequence[float],
        limit: int = 10,
        kinds: Sequence[str] = (),
        include_tests: bool = True,
    ) -> list[Hit]:
        """The chunks nearest to a vector, best first; optionally only some kinds, no tests."""
        must: list[models.Condition] = []
        if kinds:
            must.append(models.FieldCondition(key="kind", match=models.MatchAny(any=list(kinds))))
        if not include_tests:
            must.append(models.FieldCondition(key="is_test", match=models.MatchValue(value=False)))
        found = self._client.query_points(
            self._collection,
            query=list(vector),
            using=VECTOR_NAME,
            limit=limit,
            query_filter=models.Filter(must=must) if must else None,
            with_payload=True,
        ).points
        return [
            Hit(
                score=point.score,
                chunk_id=(point.payload or {})["chunk_id"],
                path=(point.payload or {})["file_path"],
                qualified_name=(point.payload or {})["qualified_name"],
                kind=(point.payload or {})["kind"],
                start_line=(point.payload or {})["start_line"],
                end_line=(point.payload or {})["end_line"],
                is_test=(point.payload or {})["is_test"],
                text=(point.payload or {})["text"],
            )
            for point in found
        ]
