"""The service's one object: what the HTTP API calls, and nothing of HTTP in it (S16).

The Engine holds what a running service holds: the Qdrant client (local mode allows one process,
so the service opens it at startup and keeps it, see below), the embedder and generator (made
the first time a request needs them, so `/health` and a symbol lookup work without keys), and
the queue of index jobs. Every operation calls the same core functions the CLI calls.

Many repositories (S23)
-----------------------
Every operation names a repository and runs on that repository's settings (`settings_of`): its
collections, graph, manifests and caches. The client, the lock, the embedder and the job queue are
shared. Without a name an operation uses the Engine's own settings as they are.

The index and its jobs (S24)
----------------------------
Index jobs are queued in the database (`service.queue`). The client is used by one thread at a
time (`_lock`).

With a local Qdrant folder only one process can open it: the service owns it, so `rag index` in
another terminal is refused ("in use by another process") and the service runs the queued jobs
itself (`service.jobs`). A job sets `_indexing` first and then takes the lock, so the reads that
are running finish, the ones that arrive meanwhile are answered `indexing` (503), and nothing
reads a half-written index. A dry run changes nothing, so it only takes the lock.

With a Qdrant server the worker runs the jobs, and only the repository that is being written is
answered `indexing`; the others are read as usual.

A run that did not finish leaves the repository marked, and `warning` says so for every search and
answer of it until a run succeeds. Generation runs outside the lock; only the search and the
context building are inside it.
"""

import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException
from sqlalchemy.exc import SQLAlchemyError

from coderag.config import MissingSettingError, Settings
from coderag.context.build import ContextParams
from coderag.context.docs import SourceChoice, docs_mode
from coderag.context.expand import ExpandParams
from coderag.context.pack import Pack
from coderag.coverage import FileCoverage
from coderag.coverage import summary as coverage_summary
from coderag.embed.base import Embedder, EmbeddingError
from coderag.embed.cache import RememberingEmbedder
from coderag.generate.answer import AnswerParams, SpendLimitError, answer_question
from coderag.generate.base import GenerationError, Generator
from coderag.generate.cache import AnswerCache, WriteOnlyCache
from coderag.generate.ledger import Ledger, LedgerError
from coderag.generate.sources import source_blocks, source_citations
from coderag.generate.spend import use_guard
from coderag.graph.api_links import LinkedCall, linked_calls
from coderag.graph.query import SymbolDetails, describe, find_symbols, format_symbol
from coderag.graph.schema import SchemaVersionError, open_graph
from coderag.index.fusion import FusedHit, FusionParams
from coderag.index.manifest import Manifest, ManifestError
from coderag.index.store import ChunkStore, IndexMismatchError, connect
from coderag.observe.events import fill_answer, fill_trace, observed
from coderag.repos import (
    Registry,
    RegistryUnavailable,
    Repo,
    RepoError,
    UnknownRepo,
    default_id,
    index_warning,
    open_repo,
    settings_for,
)
from coderag.service.errors import ServiceError
from coderag.service.execute import run_job
from coderag.service.jobs import Jobs
from coderag.service.queue import Job, JobBusy, Queue
from coderag.service.retrieval import (
    Found,
    Mode,
    retrieve_context,
    retrieve_hits,
    search_all,
)
from coderag.service.source import SourceLines, read_lines
from coderag.service.stream import AnswerStream, Delta, Event, Finished, Started, Traced
from coderag.service.trace import NO_PIECES, PieceMap, piece_map, trace_of
from coderag.service.tracing import TraceFinished, TraceStarted, TraceStream
from coderag.tracer.chain import Chain, Seen
from coderag.tracer.edges import Edges
from coderag.tracer.files import RepoFiles
from coderag.tracer.loop import Limits, Tracer
from coderag.tracer.model import ClaudeTurns, PaidTurns, TurnModel
from coderag.tracer.render import written
from coderag.tracer.tools import Place, Search, Toolbox

Tier = Literal["dev", "final"]
EmbedderFactory = Callable[[Settings], Embedder]
GeneratorFactory = Callable[[Settings, str], Generator]
TurnsFactory = Callable[[Settings, str], TurnModel]


@dataclass(frozen=True, slots=True)
class Health:
    status: str  # "ok", "indexing", or "degraded" (the database or Qdrant cannot be reached)
    indexing: bool
    index_exists: bool
    points: int | None  # None while an index job holds the index
    graph_exists: bool
    voyage_configured: bool  # whether a key is set, never the key
    anthropic_configured: bool
    embedding_model: str
    answer_model: str
    answer_final_model: str
    spent_today_usd: float | None  # on asking; the evaluation's spending is counted apart
    daily_limit_usd: float
    spent_month_usd: float | None  # None when the database cannot be read
    monthly_limit_usd: float
    database: bool  # whether the database of events and spending answers
    qdrant: str  # "local" or "server"


@dataclass(frozen=True, slots=True)
class RepoStatus:
    id: str
    indexing: bool
    index_exists: bool
    points: int | None  # of the code; None while an index job holds the index
    docs_points: int | None
    sections_points: int | None  # of files that are neither code nor documentation
    scope: str  # what is read of it: adapters or all
    graph_exists: bool
    files: dict[str, int]  # how many files are code, documentation or excluded for each reason
    warning: str | None = None  # set when a run did not finish


@dataclass(frozen=True, slots=True)
class SymbolLookup:
    matches: list[SymbolDetails]
    text: str  # what `rag symbol` prints


@dataclass(frozen=True, slots=True)
class AskOptions:
    tier: Tier = "dev"
    context: ContextParams | None = None
    include_tests: bool = True
    use_cache: bool = True
    max_tokens: int | None = None
    sources: SourceChoice = "auto"


def open_client(settings: Settings) -> QdrantClient:
    try:
        return connect(settings)
    except RuntimeError as error:
        if "already accessed" in str(error):
            raise ServiceError(
                "index_locked",
                f"the index at {settings.qdrant_path.as_posix()} is in use by another process "
                "(local Qdrant allows one at a time); stop it, or set QDRANT_URL for a server",
            ) from error
        raise


class Engine:
    def __init__(
        self,
        settings: Settings,
        embedder_factory: EmbedderFactory,
        generator_factory: GeneratorFactory,
        client: QdrantClient | None = None,
        turns_factory: TurnsFactory = ClaudeTurns.from_settings,
    ) -> None:
        self.settings = settings
        self._embedder_factory = embedder_factory
        self._generator_factory = generator_factory
        self._turns_factory = turns_factory
        self._traces: dict[str, TraceStream] = {}  # those that are running, by their id
        self._client = client if client is not None else open_client(settings)
        self._owns_client = client is None
        self._embedder: Embedder | None = None
        self._embedder_lock = threading.Lock()
        self._lock = threading.Lock()  # one thread at a time on the Qdrant client
        self._indexing = False
        # {graph file: (its stamp, indexed files)}, see `_indexed_files`
        self._files: dict[Path, tuple[tuple[int, int] | None, dict[str, str]]] = {}
        self.jobs = Jobs(settings, None if settings.qdrant_url else self._execute)
        if settings.repo_id is None:
            # An installation from before the registry: its repository is taken in, so it can be
            # named. What is wrong with the registry is said by the requests that need it.
            try:
                open_repo(settings, register=True)
            except RepoError:
                pass

    def close(self) -> None:
        for stream in list(self._traces.values()):
            stream.cancel()
        self.jobs.close()
        if self._owns_client:
            self._client.close()

    # --- the repositories ----------------------------------------------------------------------

    @contextmanager
    def _registry(self) -> Iterator[Registry]:
        try:
            yield Registry.from_settings(self.settings)
        except UnknownRepo as error:
            raise ServiceError("not_found", str(error)) from error
        except RegistryUnavailable as error:
            raise ServiceError("registry_unavailable", str(error)) from error

    def repositories(self) -> list[tuple[Repo, bool]]:
        """The registered repositories, each with whether it is the default one."""
        with self._registry() as registry:
            found = registry.all()
        chosen = default_id(self.settings, found)
        return [(repo, repo.id == chosen) for repo in found]

    def settings_of(self, repo_id: str | None) -> Settings:
        """The settings an operation on this repository runs on."""
        if repo_id is None:
            return self.settings
        with self._registry() as registry:
            return settings_for(self.settings, registry.get(repo_id))

    # --- what the requests share -------------------------------------------------------------

    @property
    def indexing(self) -> bool:
        return self._indexing

    def embedder(self) -> Embedder:
        with self._embedder_lock:
            if self._embedder is None:
                try:
                    self._embedder = self._embedder_factory(self.settings)
                except MissingSettingError as error:
                    raise ServiceError("not_configured", str(error)) from error
            return self._embedder

    def _busy(self, repo: str | None) -> bool:
        """Whether the worker is writing this repository (None: any). With a local folder the
        service writes itself and `_indexing` says so."""
        if self.jobs.runner != "worker":
            return False
        try:
            return self.jobs.queue.running(repo)
        except SQLAlchemyError:  # the database says itself that it is away, where it is needed
            return False

    @contextmanager
    def _reading(self, settings: Settings | None = None) -> Iterator[None]:
        """The Qdrant client for one read; refused while an index job writes what is read: the
        repository of `settings` with a server, anything with a local folder."""
        refusal = ServiceError("indexing", "an index job is running; try again when it is done")
        if settings is not None and settings.repo_id and self._busy(settings.repo_id):
            raise refusal
        if self._indexing:
            raise refusal
        with self._lock:
            if self._indexing:  # the job set the flag while this read waited
                raise refusal
            try:
                yield
            except ResponseHandlingException as error:  # a Qdrant server that does not answer
                raise ServiceError("index_unavailable", "the index server is not reachable") from (
                    error
                )

    def _store(self, settings: Settings, embedder: Embedder | None) -> ChunkStore:
        collection = settings.qdrant_collection
        if not self._client.collection_exists(collection):
            raise ServiceError("no_index", "there is no index yet; start an index job")
        if embedder is None:
            return ChunkStore.reader(self._client, collection)
        return ChunkStore(self._client, collection, embedder.dim, embedder.model)

    def _docs_store(
        self, settings: Settings, embedder: Embedder | None, sources: SourceChoice
    ) -> ChunkStore | None:
        """The store of the documentation, or of the sections when they are asked for; None when
        the repository has none indexed."""
        sections = sources == "sections"
        collection = settings.sections_collection if sections else settings.docs_collection
        if not self._client.collection_exists(collection):
            return None
        if embedder is None:
            return ChunkStore.reader(self._client, collection)
        return ChunkStore(self._client, collection, embedder.dim, embedder.model)

    def _graph(self, settings: Settings) -> sqlite3.Connection:
        path = settings.graph_db_path
        if not path.is_file():
            raise ServiceError("no_graph", "there is no symbol graph yet; start an index job")
        try:
            return open_graph(path)
        except SchemaVersionError as error:
            raise ServiceError("no_graph", str(error)) from error

    def context_params(
        self,
        seeds: int | None = None,
        per_result: int | None = None,
        budget: int | None = None,
        expand: bool = True,
        fill: int | None = None,
    ) -> ContextParams:
        """The context settings of a request: its options over the settings."""
        settings = self.settings
        self._within(
            ("seeds", seeds, settings.context_seed_results),
            ("per_result", per_result if expand else None, settings.context_expand_per_result),
            ("budget", budget, settings.context_token_budget),
            ("fill", fill, settings.context_fill_results),
        )
        try:
            return ContextParams(
                expand=ExpandParams(
                    seeds=seeds if seeds is not None else settings.context_seed_results,
                    per_result=0
                    if not expand
                    else (
                        per_result if per_result is not None else settings.context_expand_per_result
                    ),
                    fill_to=fill if fill is not None else settings.context_fill_results,
                    links=settings.context_links,
                ),
                budget=budget if budget is not None else settings.context_token_budget,
            )
        except ValueError as error:
            raise ServiceError("invalid", str(error)) from error

    def _within(self, *options: tuple[str, int | None, int]) -> None:
        """Refuse an option that asks for more than the settings give (`not_allowed`)."""
        if self.settings.api_allow_costly_options:
            return
        for name, value, most in options:
            if value is not None and value > most:
                raise ServiceError(
                    "not_allowed",
                    f"{name} may be at most {most} here (API_ALLOW_COSTLY_OPTIONS)",
                )

    def _embed_query(self, settings: Settings, embedder: Embedder, query: str) -> list[float]:
        """The vector of a query, made without the lock: a slow or rate limited embedding service
        must not stall the requests that need no embedding. A question that was asked before
        keeps its vector (the query cache of the repository)."""
        with self._reading(settings):
            self._store(settings, embedder)  # an index to search, before anything is sent
        try:
            return RememberingEmbedder(embedder, settings.query_cache_path).embed_query(query)
        except EmbeddingError as error:
            raise ServiceError("embedding_failed", str(error)) from error

    # --- reading -----------------------------------------------------------------------------

    def status(self, repo_id: str) -> RepoStatus:
        settings = self.settings_of(repo_id)
        indexing = self._indexing or self._busy(repo_id)
        exists, points = False, None
        beside: list[int | None] = [None, None]
        if not indexing:
            with self._reading():
                exists = self._client.collection_exists(settings.qdrant_collection)
                points = self._store(settings, None).count() if exists else 0
                beside = [
                    self._client.count(name, exact=True).count
                    if self._client.collection_exists(name)
                    else 0
                    for name in (settings.docs_collection, settings.sections_collection)
                ]
        with self._registry() as registry:
            files = coverage_summary(registry.coverage(repo_id))
        return RepoStatus(
            id=repo_id,
            indexing=indexing,
            index_exists=exists,
            points=points,
            docs_points=beside[0],
            sections_points=beside[1],
            scope=settings.repo_scope,
            graph_exists=settings.graph_db_path.is_file(),
            files=files,
            warning=self.warning(repo_id),
        )

    def coverage(self, repo_id: str) -> list[FileCoverage]:
        """What became of every file at the last index run."""
        with self._registry() as registry:
            registry.get(repo_id)
            return registry.coverage(repo_id)

    def api_calls(self, repo_id: str) -> list[LinkedCall]:
        """The calls to an API in the code, each with what answers it or why nothing does."""
        settings = self.settings_of(repo_id)
        with self._reading(settings):
            connection = self._graph(settings)
            try:
                found = linked_calls(connection)
            finally:
                connection.close()
        if found is None:
            raise ServiceError(
                "no_graph", "the symbol graph is from before calls were linked; start an index job"
            )
        return found

    def health(self) -> Health:
        settings = self.settings
        indexing = self._indexing
        exists, points, reachable = False, None, True
        if not indexing:  # a server is read while the worker writes to it
            try:
                with self._reading():
                    exists = self._client.collection_exists(settings.qdrant_collection)
                    points = self._store(settings, None).count() if exists else 0
            except ServiceError as error:
                if error.code == "index_unavailable":
                    reachable = False
                else:
                    indexing = True  # a job started while this waited
        indexing = indexing or self._busy(None)
        guard = use_guard(settings)
        try:
            spent = guard.spent()
        except LedgerError:
            spent = None
        healthy = reachable and spent is not None
        return Health(
            status="indexing" if indexing else "ok" if healthy else "degraded",
            indexing=indexing,
            index_exists=exists,
            points=points,
            graph_exists=settings.graph_db_path.is_file(),
            voyage_configured=settings.voyage_api_key is not None,
            anthropic_configured=settings.anthropic_api_key is not None,
            embedding_model=settings.voyage_model,
            answer_model=settings.answer_model,
            answer_final_model=settings.answer_final_model,
            spent_today_usd=spent.today_usd if spent else None,
            daily_limit_usd=guard.daily_usd,
            spent_month_usd=spent.month_usd if spent else None,
            monthly_limit_usd=guard.monthly_usd,
            database=spent is not None,
            qdrant="server" if settings.qdrant_url else "local",
        )

    def warning(self, repo: str | None = None) -> str | None:
        """What a search or answer of a repository must say about its index (None: nothing). Ask
        after reading, so a run that began meanwhile is told."""
        settings = self.settings_of(repo)
        try:
            return index_warning(settings)
        except SQLAlchemyError as error:
            raise ServiceError("registry_unavailable", "the database cannot be reached") from error

    def search(
        self,
        query: str,
        *,
        limit: int,
        mode: Mode = "hybrid",
        kinds: Sequence[str] | None = None,
        include_tests: bool = True,
        repo: str | None = None,
        sources: SourceChoice = "auto",
    ) -> list[FusedHit]:
        settings = self.settings_of(repo)
        with observed(settings, "search", source="api", mode=mode) as event:
            embedder = None if mode == "sparse" else self.embedder()
            vector = None if embedder is None else self._embed_query(settings, embedder, query)
            try:
                with self._reading(settings):

                    def in_store(store: ChunkStore | None) -> list[FusedHit]:
                        if store is None:
                            return []
                        return retrieve_hits(
                            store,
                            embedder,
                            query,
                            limit=limit,
                            fusion=FusionParams.from_settings(settings),
                            mode=mode,
                            kinds=kinds,
                            include_tests=include_tests,
                            vector=vector,
                        )

                    code = self._store(settings, embedder)  # an index there must be
                    found = [] if sources in ("docs", "sections") else in_store(code)
                    if sources in ("docs", "all", "sections"):
                        documentation = in_store(self._docs_store(settings, embedder, sources))
                        found = search_all(found, documentation, limit)
            except IndexMismatchError as error:
                raise ServiceError("index_mismatch", str(error)) from error
            event.results = len(found)
            event.not_found = not found
        return found

    def context(
        self,
        query: str,
        chosen: ContextParams,
        *,
        include_tests: bool = True,
        repo: str | None = None,
        sources: SourceChoice = "auto",
    ) -> Pack:
        """The pack for a question; `no_results` when nothing is found or nothing fits."""
        with observed(self.settings_of(repo), "context", source="api", mode="hybrid") as event:
            try:
                found, _ = self.found_context(
                    query, chosen, include_tests=include_tests, repo=repo, sources=sources
                )
                pack = found.pack
            except ServiceError as error:
                event.not_found = error.code == "no_results"
                raise
            event.results = len(pack.parts)
            event.context_tokens = pack.tokens
            event.not_found = False
        return pack

    def found_context(
        self,
        query: str,
        chosen: ContextParams,
        *,
        include_tests: bool = True,
        repo: str | None = None,
        sources: SourceChoice = "auto",
    ) -> tuple[Found, PieceMap]:
        """The pack with the results it was made from, and the list of the index's chunks."""
        settings = self.settings_of(repo)
        embedder = self.embedder()
        vector = self._embed_query(settings, embedder, query)
        try:
            with self._reading(settings):
                store = self._store(settings, embedder)
                graph = self._graph(settings)
                try:
                    found = retrieve_context(
                        store,
                        embedder,
                        graph,
                        query,
                        chosen,
                        FusionParams.from_settings(settings),
                        include_tests=include_tests,
                        vector=vector,
                        docs=self._docs_store(settings, embedder, sources),
                        docs_mode=docs_mode(sources, settings.context_docs),
                        docs_margin=settings.context_docs_margin,
                    )
                finally:
                    graph.close()
                pieces = self._pieces(settings)
        except IndexMismatchError as error:
            raise ServiceError("index_mismatch", str(error)) from error
        if found is None:
            raise ServiceError("no_results", "nothing was found for the question")
        return found, pieces

    def _pieces(self, settings: Settings) -> PieceMap:
        """Where every chunk of the index stands in the list of them. Only the trace shows it, so
        an index without a usable manifest gives an empty list and not an error."""
        try:
            manifest = Manifest.open(
                settings.manifest_path, settings.qdrant_collection, create=False
            )
        except (FileNotFoundError, ManifestError):
            return NO_PIECES
        try:
            return piece_map(list(manifest.entries().values()))
        finally:
            manifest.close()

    def symbol(self, name: str, limit: int = 50, repo: str | None = None) -> SymbolLookup:
        settings = self.settings_of(repo)
        with self._reading(settings):
            connection = self._graph(settings)
            try:
                found = find_symbols(connection, name)
                text = format_symbol(connection, name, limit)
                if not found or text is None:
                    raise ServiceError("not_found", f"no symbol matches {name!r}")
                return SymbolLookup([describe(connection, symbol) for symbol in found], text)
            finally:
                connection.close()

    def code(self, path: str, start: int, end: int, repo: str | None = None) -> SourceLines:
        """Lines of a file of the index (see `service.source` for what is refused)."""
        settings = self.settings_of(repo)
        return read_lines(
            settings.repo_path,
            self._indexed_files(settings),
            path,
            start,
            end,
            masked=settings.repo_scope == "all",
        )

    def _indexed_files(self, settings: Settings) -> dict[str, str]:
        """{path: sha256} of the graph's files and of what is indexed beside them, read again only
        when the graph was replaced or the record of the documentation changed. While an index job
        runs the last list serves, so the notes of an answer can still be opened."""
        kept = self._files.get(settings.graph_db_path)
        if kept is not None and self._indexing:
            return kept[1]
        try:
            stat = settings.graph_db_path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        documents: dict[str, str] = {}
        if settings.repo_id is not None:
            with self._registry() as registry:
                documents = registry.docs_files(settings.repo_id)
        if kept is not None and kept[0] == stamp:
            return kept[1] | documents
        with self._reading():
            graph = self._graph(settings)
            try:
                files = dict(graph.execute("SELECT path, sha256 FROM files").fetchall())
            finally:
                graph.close()
        if stamp is not None:
            self._files[settings.graph_db_path] = (stamp, files)
        return files | documents

    # --- answering ---------------------------------------------------------------------------

    def ask(
        self, question: str, options: AskOptions | None = None, repo: str | None = None
    ) -> AnswerStream:
        """Start an answer; the generator is made here, so a missing key fails before any work."""
        options = options or AskOptions()
        settings = self.settings_of(repo)
        if not settings.api_allow_costly_options:
            if options.tier == "final" or not options.use_cache:
                raise ServiceError(
                    "not_allowed",
                    "the final model and a bypass of the answer cache are not offered here "
                    "(API_ALLOW_COSTLY_OPTIONS)",
                )
            self._within(("max_tokens", options.max_tokens, settings.answer_max_tokens))
        model = settings.answer_final_model if options.tier == "final" else settings.answer_model
        try:
            generator = self._generator_factory(settings, model)
        except MissingSettingError as error:
            raise ServiceError("not_configured", str(error)) from error
        params = AnswerParams(
            max_tokens=options.max_tokens
            if options.max_tokens is not None
            else settings.answer_max_tokens,
            effort=settings.answer_effort,
        )
        chosen = options.context or self.context_params()

        def work(emit: Callable[[Event], None]) -> Finished:
            with observed(settings, "answer", source="api", mode="hybrid") as event:
                event.model = generator.model
                try:
                    found, pieces = self.found_context(
                        question,
                        chosen,
                        include_tests=options.include_tests,
                        repo=repo,
                        sources=options.sources,
                    )
                except ServiceError as error:
                    event.not_found = error.code == "no_results"
                    raise
                pack = found.pack
                event.results = len(pack.parts)
                event.context_tokens = pack.tokens
                emit(
                    Started(
                        generator.model,
                        question,
                        len(pack.parts),
                        len(pack.files),
                        pack.tokens,
                        self.warning(repo),
                    )
                )
                emit(Traced(trace_of(pack, found.hits, chosen.expand.seeds, pieces)))
                # sqlite connections belong to the thread that made them: open them here
                cache = AnswerCache.open(settings.answer_cache_path)
                log = Ledger.from_settings(settings).log("use")
                guard = use_guard(settings)
                try:
                    answer = answer_question(
                        question,
                        pack,
                        generator,
                        params=params,
                        cache=cache if options.use_cache else WriteOnlyCache(cache),
                        log=log,
                        guard=guard,
                        on_text=lambda piece: emit(Delta(piece)) if piece else None,
                    )
                    fill_answer(event, answer)
                    spent = guard.spent()
                except SpendLimitError as error:
                    raise ServiceError("spend_limit", str(error)) from error
                except LedgerError as error:
                    raise ServiceError("ledger_unavailable", str(error)) from error
                except GenerationError as error:
                    raise ServiceError("generation_failed", str(error)) from error
                finally:
                    cache.close()
            return Finished(
                answer,
                source_blocks(pack, answer.citations),
                source_citations(answer.citations),
                spent.today_usd,
                guard.daily_usd,
                spent.month_usd,
                guard.monthly_usd,
            )

        return AnswerStream(work)

    # --- tracing -----------------------------------------------------------------------------

    def trace_limits(self, max_steps: int | None = None, max_usd: float | None = None) -> Limits:
        """The limits of a trace; a request can only make them narrower."""
        limits = Limits.from_settings(self.settings)
        for name, value, most in (
            ("max_steps", max_steps, limits.steps),
            ("max_usd", max_usd, limits.cost_usd),
        ):
            if value is not None and value > most:
                raise ServiceError("not_allowed", f"{name} may be at most {most}")
        try:
            return replace(
                limits,
                steps=limits.steps if max_steps is None else max_steps,
                cost_usd=limits.cost_usd if max_usd is None else max_usd,
            )
        except ValueError as error:
            raise ServiceError("invalid", str(error)) from error

    def trace(
        self,
        question: str,
        limits: Limits | None = None,
        repo: str | None = None,
        source: str = "api",
    ) -> TraceStream:
        """Start a trace; it is made here, so a missing key fails before any work."""
        settings = self.settings_of(repo)
        chosen = limits or self.trace_limits()
        try:
            turns = self._turns_factory(settings, settings.answer_model)
        except MissingSettingError as error:
            raise ServiceError("not_configured", str(error)) from error

        def work(stream: TraceStream) -> TraceFinished:
            return self._trace(stream, question, chosen, settings, repo, turns, source)

        stream = TraceStream(repo or "", work, lambda one: self._traces.pop(one.id, None))
        self._traces[stream.id] = stream
        stream.start()
        return stream

    def cancel_trace(self, trace_id: str, repo: str | None = None) -> None:
        """Ask a running trace to stop; it ends with the links it has."""
        self.settings_of(repo)
        stream = self._traces.get(trace_id)
        if stream is None or stream.repo != (repo or ""):
            raise ServiceError("not_found", "no trace with this id is running")
        stream.cancel()

    def _trace(
        self,
        stream: TraceStream,
        question: str,
        limits: Limits,
        settings: Settings,
        repo: str | None,
        turns: TurnModel,
        source: str,
    ) -> TraceFinished:
        started = time.monotonic()
        with observed(settings, "trace", source=source, mode="hybrid") as event:
            event.model = turns.model
            try:
                found, _ = self.found_context(question, self.context_params(), repo=repo)
            except ServiceError as error:
                event.not_found = error.code == "no_results"
                raise
            pack = found.pack
            event.context_tokens = pack.tokens
            stream.emit(
                TraceStarted(
                    stream.id,
                    turns.model,
                    question,
                    len(pack.parts),
                    len(pack.files),
                    pack.tokens,
                    limits,
                    self.warning(repo),
                )
            )
            guard = use_guard(settings)
            files = RepoFiles(settings.repo_path, self._indexed_files(settings))
            graph = self._graph_copy(settings)
            try:
                chain = Chain(Seen(pack.parts), Edges(graph))
                trace = Tracer(
                    question,
                    pack.render(numbered=True),
                    Toolbox(files, graph, self._trace_search(settings), chain),
                    PaidTurns(turns, guard, Ledger.from_settings(settings).log("use")),
                    limits,
                    settings.trace_effort,
                    cancelled=lambda: stream.cancelled,
                    on_step=stream.emit,
                    elapsed=time.monotonic() - started,
                ).run()
                fill_trace(event, trace)
                spent = guard.spent()
            except SpendLimitError as error:
                raise ServiceError("spend_limit", str(error)) from error
            except LedgerError as error:
                raise ServiceError("ledger_unavailable", str(error)) from error
            except GenerationError as error:
                raise ServiceError("generation_failed", str(error)) from error
            finally:
                graph.close()
        return TraceFinished(
            trace,
            written(trace),
            spent.today_usd,
            guard.daily_usd,
            spent.month_usd,
            guard.monthly_usd,
        )

    def _graph_copy(self, settings: Settings) -> sqlite3.Connection:
        """The symbol graph in memory. A trace takes long, and an index job must be able to put
        another file in its place meanwhile."""
        with self._reading(settings):
            graph = self._graph(settings)
            try:
                copy = sqlite3.connect(":memory:")
                graph.backup(copy)
            finally:
                graph.close()
        return copy

    def _trace_search(self, settings: Settings) -> Search:
        """The search a trace uses: code, and beside it what is neither code nor documentation (a
        schema, a configuration). Code of tests is no step of a chain."""

        def search(query: str) -> list[Place]:
            embedder = self.embedder()
            vector = self._embed_query(settings, embedder, query)
            with self._reading(settings):
                sections = self._docs_store(settings, embedder, "sections")
                found = [
                    retrieve_hits(
                        store,
                        embedder,
                        query,
                        limit=limit,
                        fusion=FusionParams.from_settings(settings),
                        include_tests=False,
                        vector=vector,
                    )
                    for store, limit in ((self._store(settings, embedder), 6), (sections, 2))
                    if store is not None
                ]
            return [
                Place(
                    one.hit.path,
                    one.hit.start_line,
                    one.hit.end_line,
                    one.hit.qualified_name or "",
                )
                for hits in found
                for one in hits
            ]

        return search

    # --- indexing ----------------------------------------------------------------------------

    def start_index(
        self,
        *,
        include_tests: bool = True,
        include_docs: bool = True,
        recreate: bool = False,
        dry_run: bool = False,
        with_graph: bool = True,
        max_tokens: int | None = None,
        repo: str | None = None,
    ) -> Job:
        """Queue a job that brings the indexes of a repository to the state of its source.

        What it may embed is capped by `API_INDEX_MAX_TOKENS`: a larger run is refused before
        anything is sent (a full index is run from the CLI, with the owner's approval).
        """
        settings = self._indexable(repo)
        if not settings.repo_path.is_dir():
            raise ServiceError("invalid", "the configured repository is not a directory")
        ceiling = settings.api_index_max_tokens
        allowed = ceiling if max_tokens is None else min(max_tokens, ceiling)
        if not dry_run and self.jobs.runner == "api":
            self.embedder()  # a missing key is said now, not by the job
        options: dict[str, Any] = {
            "include_tests": include_tests,
            "docs": include_docs,
            "recreate": recreate,
            "dry_run": dry_run,
            "graph": with_graph,
            "max_tokens": allowed,
        }
        try:
            return self.jobs.submit(settings.repo_id or "", options)
        except JobBusy as error:
            raise ServiceError("index_busy", str(error)) from error
        except SQLAlchemyError as error:
            raise ServiceError("registry_unavailable", "the database cannot be reached") from error

    def cancel_index(self, job_id: str, repo: str | None = None) -> Job:
        """Ask a job to stop; one that waits is cancelled at once, one that is over stays."""
        job = self.index_job(job_id, repo)
        self._indexable(repo)
        if job.runner == "cli" and job.state == "running":
            raise ServiceError("not_allowed", "a command runs this job; stop it where it runs")
        cancelled = self.jobs.queue.cancel(job_id)
        assert cancelled is not None
        return cancelled

    def index_job(self, job_id: str, repo: str | None = None) -> Job:
        settings = self.settings_of(repo)
        job = self.jobs.get(job_id)
        if job is None or job.repo != (settings.repo_id or ""):
            raise ServiceError("not_found", f"no index job {job_id!r}")
        return job

    def latest_index_job(self, repo: str | None = None) -> Job:
        settings = self.settings_of(repo)
        job = self.jobs.latest(settings.repo_id or "")
        if job is None:
            raise ServiceError("not_found", "no index job has been started")
        return job

    def _indexable(self, repo: str | None) -> Settings:
        settings = self.settings_of(repo)
        if not settings.api_index_enabled:
            raise ServiceError(
                "not_allowed",
                "indexing through the service is off; set API_INDEX_ENABLED=true, or stop the "
                "service and run `rag index`",
            )
        return settings

    @contextmanager
    def _holding(self, writes: bool) -> Iterator[None]:
        """The client for a job of this service; `_indexing` while it writes."""
        if not writes:
            with self._lock:
                yield
            return
        self._indexing = True
        try:
            with self._lock:
                yield
        finally:
            self._indexing = False

    def _execute(self, queue: Queue, job: Job, stop: threading.Event) -> None:
        run_job(
            queue,
            job,
            self.settings,
            embedder_factory=lambda _: self.embedder(),
            client_factory=lambda _: self._client,
            owns_client=False,
            holding=self._holding,
            stop=stop,
        )
