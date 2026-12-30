"""Index everything of one repository: code, graph, documentation and the record of its files (S23).

`rag index` and `POST /index` both come through here. The code goes into the repository's code
collection as before (`service.indexing`), the sections of the Markdown documentation into its
documentation collection with a manifest of their own, and what became of every file is recorded
in the registry. The settings are those of the one repository (`coderag.repos`).

A repository over a size limit (`REPO_MAX_FILES`, `REPO_MAX_BYTES`, `REPO_MAX_TOKENS`, S24) is
refused while it is read, before anything is sent.
"""

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.adapters.contract import ReadOptions
from coderag.adapters.registry import adapter_for
from coderag.adapters.versions import Reader, reader_of
from coderag.chunking.model import Chunk
from coderag.config import Settings
from coderag.coverage import FileCoverage, Reason, Tier, cover
from coderag.embed.base import Embedder
from coderag.embed.text import embedding_text
from coderag.embed.tokens import estimate_tokens
from coderag.graph.build import SourceFile, read_repository
from coderag.index.pipeline import select_chunks
from coderag.index.store import ChunkStore
from coderag.repos import Registry
from coderag.service.indexing import (
    DryRun,
    IndexOutcome,
    IndexRefused,
    RepoTooLarge,
    plan_dry_run,
    run_index,
)


@dataclass(frozen=True, slots=True)
class Sources:
    """What is read from the repository."""

    root: Path
    files: list[SourceFile]  # the Python files
    code: list[Chunk]
    documents: list[Chunk]  # the sections of the documentation
    coverage: list[FileCoverage]  # every file, with the number of chunks made of it
    include_docs: bool = True
    document_readers: Mapping[str, Reader] = field(default_factory=dict)  # path -> what read it

    @property
    def document_files(self) -> int:
        return sum(1 for entry in self.coverage if entry.tier is Tier.DOCS)


@dataclass(frozen=True, slots=True)
class RepositoryPlan:
    code: DryRun
    documents: DryRun | None  # None: the documentation is left as it is, or there is none

    @property
    def estimated_tokens(self) -> int:
        documents = self.documents.plan.estimated_tokens if self.documents else 0
        return self.code.plan.estimated_tokens + documents


@dataclass(frozen=True, slots=True)
class RepositoryOutcome:
    code: IndexOutcome
    documents: IndexOutcome | None


def docs_settings(settings: Settings) -> Settings:
    """The same repository with its documentation where code usually is."""
    return settings.model_copy(
        update={
            "qdrant_collection": settings.docs_collection,
            "manifest_path": settings.docs_manifest_path,
        }
    )


def read_sources(
    settings: Settings,
    root: Path | None = None,
    *,
    include_tests: bool = True,
    include_docs: bool = True,
) -> Sources:
    """What there is to index. `RepoTooLarge` when it is over a limit: the size is checked before
    a file is parsed."""
    root = settings.repo_path if root is None else root
    entries = cover(root, settings.max_file_size_bytes)
    _check_size(settings, entries, include_docs)
    files = read_repository(root, settings.max_file_size_bytes, settings.max_chunk_bytes)
    code = select_chunks(files, include_tests=include_tests)
    documents: list[Chunk] = []
    document_readers: dict[str, Reader] = {}
    if include_docs:
        options = ReadOptions(settings.max_chunk_bytes, root)
        for entry in entries:
            adapter = adapter_for(entry.path) if entry.tier is Tier.DOCS else None
            if adapter is not None:
                data = (root / entry.path).read_bytes()
                documents += adapter.read(data, entry.path, options).chunks
                document_readers[entry.path] = reader_of(adapter, settings.max_chunk_bytes)
    _check_estimate(settings, [*code, *documents])
    made = Counter(chunk.path for chunk in (*code, *documents))
    tests = set() if include_tests else {file.path for file in files if file.is_test}
    coverage = [
        replace(entry, tier=Tier.EXCLUDED, reason=Reason.TESTS_LEFT_OUT, adapter=None)
        if entry.path in tests
        else replace(entry, chunks=made[entry.path])
        for entry in entries
    ]
    return Sources(root, files, code, documents, coverage, include_docs, document_readers)


def _check_size(settings: Settings, entries: Sequence[FileCoverage], include_docs: bool) -> None:
    wanted = (Tier.CODE, Tier.DOCS) if include_docs else (Tier.CODE,)
    read = [entry for entry in entries if entry.tier in wanted]
    if len(read) > settings.repo_max_files:
        raise RepoTooLarge(
            f"the repository has {len(read)} files to index, more than the "
            f"{settings.repo_max_files} allowed (REPO_MAX_FILES)"
        )
    size = sum(entry.size_bytes or 0 for entry in read)
    if size > settings.repo_max_bytes:
        raise RepoTooLarge(
            f"the files to index hold {size} bytes, more than the {settings.repo_max_bytes} "
            "allowed (REPO_MAX_BYTES)"
        )


def _check_estimate(settings: Settings, chunks: Sequence[Chunk]) -> None:
    tokens = sum(estimate_tokens(embedding_text(chunk)) for chunk in chunks)
    if tokens > settings.repo_max_tokens:
        raise RepoTooLarge(
            f"indexing the repository takes about {tokens} embedding tokens, more than the "
            f"{settings.repo_max_tokens} allowed (REPO_MAX_TOKENS)"
        )


def _store(client: QdrantClient, settings: Settings, dim: int, model: str) -> ChunkStore | None:
    if not client.collection_exists(settings.qdrant_collection):
        return None
    return ChunkStore(client, settings.qdrant_collection, dim, model)


def _has_documents(client: QdrantClient, settings: Settings, sources: Sources) -> bool:
    """Whether the documentation collection has anything to do: a repository without Markdown
    gets none."""
    return sources.include_docs and bool(
        sources.documents or client.collection_exists(settings.docs_collection)
    )


def plan_repository(
    settings: Settings,
    sources: Sources,
    client: QdrantClient | None,
    *,
    recreate: bool = False,
    recreated: Collection[str] = (),
) -> RepositoryPlan:
    """What a run would do. Nothing is sent, written or created. `client` is None when there is
    no index to look at. `recreate` does not apply to the collections in `recreated`: an earlier
    attempt of the same job has made them anew."""
    dim, model = settings.embedding_dim, settings.voyage_model
    anew = recreate and settings.qdrant_collection not in recreated
    store = None if anew or client is None else _store(client, settings, dim, model)
    code = plan_dry_run(settings, sources.files, sources.code, store, anew)
    documents = None
    wanted = sources.include_docs and (
        bool(sources.documents)
        or (client is not None and client.collection_exists(settings.docs_collection))
    )
    if wanted:
        docs = docs_settings(settings)
        anew = recreate and docs.qdrant_collection not in recreated
        store = None if anew or client is None else _store(client, docs, dim, model)
        documents = plan_dry_run(docs, [], sources.documents, store, anew, graph=False)
    return RepositoryPlan(code, documents)


def index_repository(
    settings: Settings,
    sources: Sources,
    embedder: Embedder,
    client: QdrantClient,
    *,
    recreate: bool = False,
    with_graph: bool = True,
    max_tokens: int | None = None,
    allow_removal: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
    recreated: Collection[str] = (),
    before_write: Callable[[], None] | None = None,
    on_recreated: Callable[[str], None] | None = None,
) -> RepositoryOutcome:
    """Bring the code index, the graph and the documentation index to the state of `sources`.

    `max_tokens` caps what both together may embed; a run that needs more is refused before
    anything is sent. Raises what `run_index` raises.

    The repository is marked incomplete before the first write and unmarked when both indexes are
    brought up to date, so a run that stops halfway, however it stops, is known by it.
    """
    if max_tokens is not None:
        planned = plan_repository(
            settings, sources, client, recreate=recreate, recreated=recreated
        ).estimated_tokens
        if planned > max_tokens:
            raise IndexRefused(
                f"the run would embed about {planned} tokens, more than the {max_tokens} allowed"
            )
    total = len(sources.code) + len(sources.documents)
    registry = None if settings.repo_id is None else Registry.from_settings(settings)
    repo_id = settings.repo_id or ""

    def writing() -> None:
        if before_write is not None:
            before_write()
        if registry is not None:
            registry.mark_incomplete(repo_id)

    def report(offset: int) -> Callable[[int, int], None] | None:
        if on_progress is None:
            return None
        return lambda done, _: on_progress(offset + done, total)

    code = run_index(
        settings,
        embedder,
        client,
        sources.files,
        sources.code,
        sources.root,
        recreate=recreate and settings.qdrant_collection not in recreated,
        with_graph=with_graph,
        allow_removal=allow_removal,
        on_progress=report(0),
        before_write=writing,
        on_recreated=on_recreated,
    )
    documents = None
    if _has_documents(client, settings, sources):
        documents = run_index(
            docs_settings(settings),
            embedder,
            client,
            [],
            sources.documents,
            sources.root,
            recreate=recreate and settings.docs_collection not in recreated,
            with_graph=False,
            allow_removal=allow_removal,
            on_progress=report(len(sources.code)),
            before_write=writing,
            on_recreated=on_recreated,
            readers=sources.document_readers,
        )
        documents = IndexOutcome(sources.document_files, documents.chunks, documents.result, None)
    record_coverage(settings, sources)
    # --no-docs leaves a documentation index as it is, so it cannot make that one whole again
    left_out = not sources.include_docs and client.collection_exists(settings.docs_collection)
    if registry is not None and not left_out:
        registry.clear_incomplete(repo_id)
    return RepositoryOutcome(code, documents)


def record_coverage(settings: Settings, sources: Sources) -> None:
    """Keep what became of every file. When the documentation was left as it is, what is recorded
    about it stays: that is what the documentation index holds."""
    if settings.repo_id is None:
        return
    registry = Registry.from_settings(settings)
    entries: Sequence[FileCoverage] = sources.coverage
    if not sources.include_docs:
        before = {e.path: e for e in registry.coverage(settings.repo_id) if e.tier is Tier.DOCS}
        entries = [
            entry
            if entry.tier is not Tier.DOCS
            else before.get(
                entry.path,
                replace(entry, tier=Tier.EXCLUDED, reason=Reason.NOT_INDEXED, adapter=None),
            )
            for entry in entries
        ]
    registry.save_coverage(settings.repo_id, list(entries))
