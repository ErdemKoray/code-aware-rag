"""Bring the index and the graph to the state of the repository: the steps `rag index` and the
API share (S16).

`run_index` takes the open Qdrant client and the embedder, so the CLI (which opens them for one
command) and the service (which keeps them) use the same code. `plan_dry_run` says what a run
would do and sends and writes nothing. A run that would embed more than `max_tokens` is refused
before anything is sent.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.adapters.versions import Reader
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


class RepoTooLarge(IndexRefused):
    """The repository is over a limit of its size."""


@dataclass(frozen=True, slots=True)
class DryRun:
    files: int
    chunks: int
    plan: Plan
    reconciled: Reconciliation
    graph: GraphSync | None  # what the graph would do; None when it is left alone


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
    graph: bool = True,
) -> DryRun:
    """What a run would add, update, move and delete. Nothing is sent, written or created."""
    manifest = read_manifest(settings, recreate or store is None)
    try:
        plan, reconciled = plan_index(chunks, store, manifest)
    finally:
        manifest.close()
    difference = graph_difference(files, settings.graph_db_path) if graph else None
    return DryRun(code_files(files), len(chunks), plan, reconciled, difference)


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
    allow_removal: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
    before_write: Callable[[], None] | None = None,
    on_recreated: Callable[[str], None] | None = None,
    readers: Mapping[str, Reader] | None = None,
) -> IndexOutcome:
    """Index the chunks (only what changed is embedded) and bring the graph up to date.

    Without `recreate`, raises `IndexRefused` when the index was made from another repository, or
    when the run would remove most of it (no chunks at all, or more than half of what is stored
    gone for good) and `allow_removal` is not given. It is also raised when the plan needs more
    than `max_tokens` embedding tokens. Nothing is changed by a refused run. Raises
    `ManifestError` or `IndexMismatchError` when the stored index is of another model, and
    `EmbeddingError` when the embedding service fails (what was stored stays; run again).

    `before_write` is called once, after every refusal and before the first write, when the run has
    something to write; `on_recreated(collection)` when `recreate` has made the collection anew,
    before anything is embedded into it. `readers` says what read each file the chunks are from
    (default: the readers of `files`); it is kept when all of them are stored.
    """
    store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
    if recreate and max_tokens is not None:  # before the old manifest is replaced
        _check_tokens(_plan_from_nothing(settings, chunks), max_tokens)
    manifest = open_manifest(settings, embedder, recreate)
    try:
        writes = True
        if not recreate:
            _check_repository(manifest, root)
            exists = client.collection_exists(settings.qdrant_collection)
            if exists:
                plan, reconciled = plan_index(chunks, store, manifest)
                if not allow_removal:
                    _check_removal(plan, len(reconciled.entries), len(chunks))
                writes = not plan.nothing_to_do
            else:
                plan = _plan_from_nothing(settings, chunks)
            if max_tokens is not None:
                _check_tokens(plan, max_tokens)
        if writes and before_write is not None:
            before_write()
        store.ensure(
            recreate=recreate,
            average_length=average_length(embedding_text(chunk) for chunk in chunks),
        )
        if recreate:
            manifest.clear()
            if on_recreated is not None:
                on_recreated(settings.qdrant_collection)
        # written before the first chunk, so a run that stops halfway is still known by it
        manifest.set_meta(repository=root.resolve().name)
        result = index_chunks(chunks, embedder, store, manifest, on_progress=on_progress)
        manifest.set_meta(revision=repository_revision(root))
        manifest.set_readers(
            {file.path: file.reader for file in files if not file.is_config}
            if readers is None
            else readers
        )
    finally:
        manifest.close()
    graph = None
    if with_graph:
        graph = sync_graph(files, settings.graph_db_path, source=repository_revision(root))
    return IndexOutcome(code_files(files), len(chunks), result, graph)


def code_files(files: Sequence[SourceFile]) -> int:
    return sum(1 for file in files if not file.is_config)


def _check_repository(manifest: Manifest, root: Path) -> None:
    """Refuse to bring an index to another repository: that would remove everything in it."""
    made_from = (
        manifest.get_meta("repository")
        or (
            manifest.get_meta("revision") or ""  # manifests from before the repository was kept
        ).partition("@")[0]
    )
    name = root.resolve().name
    if made_from and made_from != name and manifest.count():
        raise IndexRefused(
            f"the index holds the repository {made_from!r}, not {name!r}, and indexing would "
            "remove all of it; give the other repository a folder of its own (INDEX_DIR), or "
            "replace this index with --recreate"
        )


def _check_removal(plan: Plan, stored: int, wanted: int) -> None:
    """Refuse a run that empties the index or takes most of it away: more often a folder that is
    not checked out, or the wrong one, than code that was really deleted."""
    if stored and (not wanted or plan.deleted > stored / 2):
        raise IndexRefused(
            f"the run would remove {plan.deleted} of the {stored} chunks in the index and the "
            f"repository has {wanted} chunks now; check that it is the right folder and checked "
            "out, then run `rag index --allow-removal`"
        )


def _plan_from_nothing(settings: Settings, chunks: Sequence[Chunk]) -> Plan:
    manifest = Manifest.open(":memory:", settings.qdrant_collection)
    try:
        return plan_index(chunks, None, manifest)[0]
    finally:
        manifest.close()


def _check_tokens(plan: Plan, max_tokens: int) -> None:
    if plan.estimated_tokens > max_tokens:
        raise IndexRefused(
            f"the run would embed about {plan.estimated_tokens} tokens in {len(plan.embed)} "
            f"chunks, more than the {max_tokens} allowed (API_INDEX_MAX_TOKENS); "
            "use `rag index` for a larger run"
        )
