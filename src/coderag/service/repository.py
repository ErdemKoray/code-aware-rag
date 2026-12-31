"""Index everything of one repository: code, graph, documentation and the record of its files (S23).

`rag index` and `POST /index` both come through here. The code goes into the repository's code
collection as before (`service.indexing`), the sections of the Markdown documentation into its
documentation collection with a manifest of their own, and what became of every file is recorded
in the registry. The settings are those of the one repository (`coderag.repos`).

Of a repository of the scope `all` (S26) every text file is read, with its secrets masked first.
Code in a language without an adapter goes with the other code. Files that are neither code nor
documentation (YAML, JSON, SQL, ...) go into a third collection with its own manifest, so they do
not change how code or documentation is ranked. A file with a secret that cannot be masked is left
out, and recorded as such.

A repository over a size limit (`REPO_MAX_FILES`, `REPO_MAX_BYTES`, `REPO_MAX_TOKENS`, S24) is
refused while it is read, before anything is sent.
"""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.adapters.contract import ReadOptions
from coderag.adapters.registry import adapter_for
from coderag.adapters.versions import Reader, reader_of
from coderag.chunking.model import Chunk
from coderag.config import Settings
from coderag.coverage import FileCoverage, Tier, cover
from coderag.embed.base import Embedder
from coderag.embed.text import embedding_text
from coderag.embed.tokens import estimate_tokens
from coderag.graph.build import SourceFile, read_configs, read_masked, read_repository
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
from coderag.triage import Reason


@dataclass(frozen=True, slots=True)
class Sources:
    """What is read from the repository."""

    root: Path
    files: list[SourceFile]  # the files of code
    code: list[Chunk]
    documents: list[Chunk]  # the sections of the documentation
    coverage: list[FileCoverage]  # every file, with the number of chunks made of it
    include_docs: bool = True
    document_readers: Mapping[str, Reader] = field(default_factory=dict)  # path -> what read it
    sections: list[Chunk] = field(default_factory=list)  # of what is neither
    section_readers: Mapping[str, Reader] = field(default_factory=dict)

    @property
    def document_files(self) -> int:
        return sum(1 for entry in self.coverage if entry.tier is Tier.DOCS)

    @property
    def section_files(self) -> int:
        return sum(1 for entry in self.coverage if entry.tier is Tier.SECTIONS)


@dataclass(frozen=True, slots=True)
class RepositoryPlan:
    code: DryRun
    documents: DryRun | None  # None: the documentation is left as it is, or there is none
    sections: DryRun | None = None

    @property
    def estimated_tokens(self) -> int:
        planned = (self.code, self.documents, self.sections)
        return sum(part.plan.estimated_tokens for part in planned if part is not None)


@dataclass(frozen=True, slots=True)
class RepositoryOutcome:
    code: IndexOutcome
    documents: IndexOutcome | None
    sections: IndexOutcome | None = None


def docs_settings(settings: Settings) -> Settings:
    """The same repository with its documentation where code usually is."""
    return settings.model_copy(
        update={
            "qdrant_collection": settings.docs_collection,
            "manifest_path": settings.docs_manifest_path,
        }
    )


def sections_settings(settings: Settings) -> Settings:
    """The same repository with its sections where code usually is."""
    return settings.model_copy(
        update={
            "qdrant_collection": settings.sections_collection,
            "manifest_path": settings.sections_manifest_path,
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
    a file is parsed. `include_docs` is about everything that is not code."""
    root = settings.repo_path if root is None else root
    entries = cover(root, settings.max_file_size_bytes, settings.repo_scope)
    _check_size(settings, entries, include_docs)
    if settings.repo_scope == "all":
        return _read_all(settings, root, entries, include_tests, include_docs)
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


def _read_all(
    settings: Settings,
    root: Path,
    entries: Sequence[FileCoverage],
    include_tests: bool,
    include_docs: bool,
) -> Sources:
    wanted = {Tier.CODE, Tier.BASIC}
    if include_docs:
        wanted |= {Tier.DOCS, Tier.SECTIONS}
    paths = [entry.path for entry in entries if entry.tier in wanted]
    read = read_masked(root, paths, settings.max_chunk_bytes)
    coverage: list[FileCoverage] = []
    of_tier: dict[Tier, list[SourceFile]] = {tier: [] for tier in Tier}
    for entry in entries:
        file = read.get(entry.path)
        if entry.path in read and file is None:
            coverage.append(_left_out(entry, Reason.SECRET))
            continue
        if file is None:
            coverage.append(entry)
            continue
        of_tier[entry.tier].append(file)
        if entry.tier in (Tier.CODE, Tier.BASIC) and file.is_test and not include_tests:
            coverage.append(_left_out(entry, Reason.TESTS_LEFT_OUT))
        else:
            coverage.append(replace(entry, chunks=len(file.chunks), masked=file.masked))

    def chunks(files: Iterable[SourceFile]) -> list[Chunk]:
        return [chunk for file in files for chunk in file.chunks]

    code = sorted([*of_tier[Tier.CODE], *of_tier[Tier.BASIC]], key=lambda file: file.path)
    sources = Sources(
        root,
        code + read_configs(root, entries),
        select_chunks(code, include_tests=include_tests),
        chunks(of_tier[Tier.DOCS]),
        coverage,
        include_docs,
        {file.path: file.reader for file in of_tier[Tier.DOCS]},
        chunks(of_tier[Tier.SECTIONS]),
        {file.path: file.reader for file in of_tier[Tier.SECTIONS]},
    )
    _check_estimate(settings, [*sources.code, *sources.documents, *sources.sections])
    return sources


def _left_out(entry: FileCoverage, reason: Reason) -> FileCoverage:
    return replace(entry, tier=Tier.EXCLUDED, reason=reason, adapter=None, sha256=None)


def _check_size(settings: Settings, entries: Sequence[FileCoverage], include_docs: bool) -> None:
    code = (Tier.CODE, Tier.BASIC)
    wanted = (*code, Tier.DOCS, Tier.SECTIONS) if include_docs else code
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


@dataclass(frozen=True, slots=True)
class _Part:
    """What goes into a collection beside that of the code."""

    settings: Settings  # with that collection and manifest
    chunks: list[Chunk]
    readers: Mapping[str, Reader]
    files: int

    def wanted(self, client: QdrantClient | None) -> bool:
        """Whether there is anything to do: a repository without Markdown gets no collection for
        it."""
        return bool(self.chunks) or (
            client is not None and client.collection_exists(self.settings.qdrant_collection)
        )


def _parts(settings: Settings, sources: Sources) -> tuple[_Part, _Part]:
    """The documentation and the sections."""
    return (
        _Part(
            docs_settings(settings),
            sources.documents,
            sources.document_readers,
            sources.document_files,
        ),
        _Part(
            sections_settings(settings),
            sources.sections,
            sources.section_readers,
            sources.section_files,
        ),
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

    def planned(part: _Part) -> DryRun | None:
        if not sources.include_docs or not part.wanted(client):
            return None
        anew = recreate and part.settings.qdrant_collection not in recreated
        store = None if anew or client is None else _store(client, part.settings, dim, model)
        return plan_dry_run(part.settings, [], part.chunks, store, anew, graph=False)

    documents, sections = _parts(settings, sources)
    return RepositoryPlan(code, planned(documents), planned(sections))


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
    """Bring the code index, the graph and the indexes beside it to the state of `sources`.

    `max_tokens` caps what all together may embed; a run that needs more is refused before
    anything is sent. Raises what `run_index` raises.

    The repository is marked incomplete before the first write and unmarked when all indexes are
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
    total = len(sources.code) + len(sources.documents) + len(sources.sections)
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

    def indexed(part: _Part, offset: int) -> IndexOutcome | None:
        if not sources.include_docs or not part.wanted(client):
            return None
        done = run_index(
            part.settings,
            embedder,
            client,
            [],
            part.chunks,
            sources.root,
            recreate=recreate and part.settings.qdrant_collection not in recreated,
            with_graph=False,
            allow_removal=allow_removal,
            on_progress=report(offset),
            before_write=writing,
            on_recreated=on_recreated,
            readers=part.readers,
        )
        return IndexOutcome(part.files, done.chunks, done.result, None)

    parts = _parts(settings, sources)
    documents = indexed(parts[0], len(sources.code))
    sections = indexed(parts[1], len(sources.code) + len(sources.documents))
    record_coverage(settings, sources)
    # --no-docs leaves these indexes as they are, so it cannot make them whole again
    left_out = not sources.include_docs and any(
        client.collection_exists(part.settings.qdrant_collection) for part in parts
    )
    if registry is not None and not left_out:
        registry.clear_incomplete(repo_id)
    return RepositoryOutcome(code, documents, sections)


def record_coverage(settings: Settings, sources: Sources) -> None:
    """Keep what became of every file. When the documentation was left as it is, what is recorded
    about it stays: that is what the documentation index holds."""
    if settings.repo_id is None:
        return
    registry = Registry.from_settings(settings)
    entries: Sequence[FileCoverage] = sources.coverage
    if not sources.include_docs:
        beside = (Tier.DOCS, Tier.SECTIONS)
        before = {e.path: e for e in registry.coverage(settings.repo_id) if e.tier in beside}
        entries = [
            entry
            if entry.tier not in beside
            else before.get(entry.path, _left_out(entry, Reason.NOT_INDEXED))
            for entry in entries
        ]
    registry.save_coverage(settings.repo_id, list(entries))
