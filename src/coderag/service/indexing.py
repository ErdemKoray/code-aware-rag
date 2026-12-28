"""Bring the index and the graph to the state of the repository: the steps `rag index` and the
API share (S16).

`run_index` takes the open Qdrant client and the embedder, so the CLI (which opens them for one
command) and the service (which keeps them) use the same code. `plan_dry_run` says what a run
would do and sends and writes nothing. A run that would embed more than `max_tokens` is refused
before anything is sent.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.chunking.model import Chunk
from coderag.config import Settings
from coderag.embed.base import Embedder
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile, repository_revision
from coderag.graph.sync import GraphSync, graph_difference, sync_graph
from coderag.index.manifest import Manifest, ManifestError
from coderag.index.pipeline import IndexResult, Reconciliation, index_chunks, plan_index
from coderag.index.plan import Plan
from coderag.index.sparse import average_length
from coderag.index.store import ChunkStore


class IndexRefused(Exception):
    """A run was refused before anything was sent (a message without secrets)."""


@dataclass(frozen=True, slots=True)
class DryRun:
    files: int
    chunks: int
    plan: Plan
    reconciled: Reconciliation
    graph: GraphSync  # what the graph would do


@dataclass(frozen=True, slots=True)
class IndexOutcome:
    files: int
    chunks: int
    result: IndexResult
    graph: GraphSync | None  # None when the graph was left alone


def read_manifest(settings: Settings, empty: bool) -> Manifest:
    """The manifest to plan from, opened for reading: a missing file is an empty manifest."""
    if not empty and settings.manifest_path.is_file():
        return Manifest.open(
            settings.manifest_path,
            settings.qdrant_collection,
            settings.voyage_model,
            settings.embedding_dim,
            create=False,
        )
    return Manifest.open(":memory:", settings.qdrant_collection)


def open_manifest(settings: Settings, embedder: Embedder, recreate: bool) -> Manifest:
    """The manifest of the collection; with `recreate` one made for another model is replaced."""
    try:
        return Manifest.open(
            settings.manifest_path, settings.qdrant_collection, embedder.model, embedder.dim
        )
    except ManifestError:
        if not recreate:
            raise
    settings.manifest_path.unlink()
    return Manifest.open(
        settings.manifest_path, settings.qdrant_collection, embedder.model, embedder.dim
    )


def plan_dry_run(
    settings: Settings,
    files: Sequence[SourceFile],
    chunks: Sequence[Chunk],
    store: ChunkStore | None,
    recreate: bool,
) -> DryRun:
    """What a run would add, update, move and delete. Nothing is sent, written or created."""
    manifest = read_manifest(settings, recreate or store is None)
    try:
        plan, reconciled = plan_index(chunks, store, manifest)
    finally:
        manifest.close()
    graph = graph_difference(files, settings.graph_db_path)
    return DryRun(len(files), len(chunks), plan, reconciled, graph)


def run_index(
    settings: Settings,
    embedder: Embedder,
    client: QdrantClient,
    files: Sequence[SourceFile],
    chunks: Sequence[Chunk],
    root: Path,
    *,
    recreate: bool = False,
    with_graph: bool = True,
    max_tokens: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> IndexOutcome:
    """Index the chunks (only what changed is embedded) and bring the graph up to date.

    Raises `IndexRefused` when the index was made from another repository (and `recreate` is not
    asked), or when the plan needs more than `max_tokens` embedding tokens,
    `ManifestError` or `IndexMismatchError` when the stored index is of another model, and
    `EmbeddingError` when the embedding service fails (what was stored stays; run again).
    """
    store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
    manifest = open_manifest(settings, embedder, recreate)
    try:
        if not recreate:
            _check_repository(manifest, root)
        if max_tokens is not None:
            _check_tokens(settings, client, store, manifest, chunks, recreate, max_tokens)
        store.ensure(
            recreate=recreate,
            average_length=average_length(embedding_text(chunk) for chunk in chunks),
        )
        if recreate:
            manifest.clear()
        result = index_chunks(chunks, embedder, store, manifest, on_progress=on_progress)
        manifest.set_meta(revision=repository_revision(root))
    finally:
        manifest.close()
    graph = None
    if with_graph:
        graph = sync_graph(files, settings.graph_db_path, source=repository_revision(root))
    return IndexOutcome(len(files), len(chunks), result, graph)


def _check_repository(manifest: Manifest, root: Path) -> None:
    """Refuse to bring an index to another repository: that would remove everything in it."""
    made_from = (manifest.get_meta("revision") or "").partition("@")[0]
    name = root.resolve().name
    if made_from and made_from != name and manifest.count():
        raise IndexRefused(
            f"the index holds the repository {made_from!r}, not {name!r}, and indexing would "
            "remove all of it; give the other repository a folder of its own (INDEX_DIR), or "
            "replace this index with --recreate"
        )


def _check_tokens(
    settings: Settings,
    client: QdrantClient,
    store: ChunkStore,
    manifest: Manifest,
    chunks: Sequence[Chunk],
    recreate: bool,
    max_tokens: int,
) -> None:
    exists = not recreate and client.collection_exists(settings.qdrant_collection)
    planned_from = manifest if exists else Manifest.open(":memory:", settings.qdrant_collection)
    plan, _ = plan_index(chunks, store if exists else None, planned_from)
    if planned_from is not manifest:
        planned_from.close()
    if plan.estimated_tokens > max_tokens:
        raise IndexRefused(
            f"the run would embed about {plan.estimated_tokens} tokens in {len(plan.embed)} "
            f"chunks, more than the {max_tokens} allowed (API_INDEX_MAX_TOKENS); "
            "use `rag index` for a larger run"
        )
