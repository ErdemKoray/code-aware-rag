"""The service's one object: what the HTTP API calls, and nothing of HTTP in it (S16).

The Engine holds what a running service holds: the Qdrant client (local mode allows one process,
so the service opens it at startup and keeps it, see below), the embedder and generator (made
the first time a request needs them, so `/health` and `/symbols` work without keys), and the
index jobs. Every operation calls the same core functions the CLI calls.

Qdrant local mode and the index
-------------------------------
Only one process can open a local Qdrant folder. While the service runs it owns the folder, so
`rag index` in another terminal is refused ("in use by another process"); indexing is done
through the service (`POST /index`), with the client it already holds. The client is used by one
thread at a time (`_lock`). An index job sets `_indexing` first and then takes the lock, so the
reads that are running finish, the ones that arrive meanwhile are answered `indexing` (503), and
nothing reads a half-written index. A dry run changes nothing, so it only takes the lock.
Generation runs outside the lock; only the search and the context building are inside it.
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException

from coderag.chunking.model import Chunk
from coderag.config import MissingSettingError, Settings
from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.context.pack import Pack
from coderag.embed.base import Embedder, EmbeddingError
from coderag.generate.answer import AnswerParams, SpendLimitError, answer_question
from coderag.generate.base import GenerationError, Generator
from coderag.generate.cache import AnswerCache, WriteOnlyCache
from coderag.generate.ledger import Ledger, LedgerError
from coderag.generate.sources import source_blocks, source_citations
from coderag.generate.spend import use_guard
from coderag.graph.build import read_repository
from coderag.graph.query import SymbolDetails, describe, find_symbols, format_symbol
from coderag.graph.schema import SchemaVersionError, open_graph
from coderag.index.fusion import FusedHit, FusionParams
from coderag.index.manifest import Manifest, ManifestError
from coderag.index.pipeline import select_chunks
from coderag.index.store import ChunkStore, IndexMismatchError, connect
from coderag.observe.events import fill_answer, observed
from coderag.service.errors import ServiceError
from coderag.service.indexing import IndexOutcome, IndexRefused, plan_dry_run, run_index
from coderag.service.jobs import Job, JobRunner
from coderag.service.retrieval import Found, Mode, retrieve_context, retrieve_hits
from coderag.service.source import SourceLines, read_lines
from coderag.service.stream import AnswerStream, Delta, Event, Finished, Started, Traced
from coderag.service.trace import NO_PIECES, PieceMap, piece_map, trace_of

Tier = Literal["dev", "final"]
EmbedderFactory = Callable[[Settings], Embedder]
GeneratorFactory = Callable[[Settings, str], Generator]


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
    ) -> None:
        self.settings = settings
        self._embedder_factory = embedder_factory
        self._generator_factory = generator_factory
        self._client = client if client is not None else open_client(settings)
        self._owns_client = client is None
        self._embedder: Embedder | None = None
        self._embedder_lock = threading.Lock()
        self._lock = threading.Lock()  # one thread at a time on the Qdrant client
        self._indexing = False
        self._files: tuple[tuple[int, int], dict[str, str]] | None = None  # see `_indexed_files`
        self.jobs = JobRunner()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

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

    @contextmanager
    def _reading(self) -> Iterator[None]:
        """The Qdrant client for one read; refused while an index job writes."""
        refusal = ServiceError("indexing", "an index job is running; try again when it is done")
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

    def _store(self, embedder: Embedder | None) -> ChunkStore:
        collection = self.settings.qdrant_collection
        if not self._client.collection_exists(collection):
            raise ServiceError("no_index", "there is no index yet; start an index job")
        if embedder is None:
            return ChunkStore.reader(self._client, collection)
        return ChunkStore(self._client, collection, embedder.dim, embedder.model)

    def _graph(self) -> sqlite3.Connection:
        path = self.settings.graph_db_path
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

    def _embed_query(self, embedder: Embedder, query: str) -> list[float]:
        """The vector of a query, made without the lock: a slow or rate limited embedding service
        must not stall the requests that need no embedding."""
        with self._reading():
            self._store(embedder)  # an index to search, before anything is sent
        try:
            return embedder.embed_query(query)
        except EmbeddingError as error:
            raise ServiceError("embedding_failed", str(error)) from error

    # --- reading -----------------------------------------------------------------------------

    def health(self) -> Health:
        settings = self.settings
        indexing = self._indexing
        exists, points, reachable = False, None, True
        if not indexing:
            try:
                with self._reading():
                    exists = self._client.collection_exists(settings.qdrant_collection)
                    points = self._store(None).count() if exists else 0
            except ServiceError as error:
                if error.code == "index_unavailable":
                    reachable = False
                else:
                    indexing = True  # a job started while this waited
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

    def search(
        self,
        query: str,
        *,
        limit: int,
        mode: Mode = "hybrid",
        kinds: Sequence[str] | None = None,
        include_tests: bool = True,
    ) -> list[FusedHit]:
        with observed(self.settings, "search", source="api", mode=mode) as event:
            embedder = None if mode == "sparse" else self.embedder()
            vector = None if embedder is None else self._embed_query(embedder, query)
            try:
                with self._reading():
                    found = retrieve_hits(
                        self._store(embedder),
                        embedder,
                        query,
                        limit=limit,
                        fusion=FusionParams.from_settings(self.settings),
                        mode=mode,
                        kinds=kinds,
                        include_tests=include_tests,
                        vector=vector,
                    )
            except IndexMismatchError as error:
                raise ServiceError("index_mismatch", str(error)) from error
            event.results = len(found)
            event.not_found = not found
        return found

    def context(self, query: str, chosen: ContextParams, *, include_tests: bool = True) -> Pack:
        """The pack for a question; `no_results` when nothing is found or nothing fits."""
        with observed(self.settings, "context", source="api", mode="hybrid") as event:
            try:
                pack = self.found_context(query, chosen, include_tests=include_tests)[0].pack
            except ServiceError as error:
                event.not_found = error.code == "no_results"
                raise
            event.results = len(pack.parts)
            event.context_tokens = pack.tokens
            event.not_found = False
        return pack

    def found_context(
        self, query: str, chosen: ContextParams, *, include_tests: bool = True
    ) -> tuple[Found, PieceMap]:
        """The pack with the results it was made from, and the list of the index's chunks."""
        embedder = self.embedder()
        vector = self._embed_query(embedder, query)
        try:
            with self._reading():
                store = self._store(embedder)
                graph = self._graph()
                try:
                    found = retrieve_context(
                        store,
                        embedder,
                        graph,
                        query,
                        chosen,
                        FusionParams.from_settings(self.settings),
                        include_tests=include_tests,
                        vector=vector,
                    )
                finally:
                    graph.close()
                pieces = self._pieces()
        except IndexMismatchError as error:
            raise ServiceError("index_mismatch", str(error)) from error
        if found is None:
            raise ServiceError("no_results", "nothing was found for the question")
        return found, pieces

    def _pieces(self) -> PieceMap:
        """Where every chunk of the index stands in the list of them. Only the trace shows it, so
        an index without a usable manifest gives an empty list and not an error."""
        settings = self.settings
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

    def symbol(self, name: str, limit: int = 50) -> SymbolLookup:
        with self._reading():
            connection = self._graph()
            try:
                found = find_symbols(connection, name)
                text = format_symbol(connection, name, limit)
                if not found or text is None:
                    raise ServiceError("not_found", f"no symbol matches {name!r}")
                return SymbolLookup([describe(connection, symbol) for symbol in found], text)
            finally:
                connection.close()

    def code(self, path: str, start: int, end: int) -> SourceLines:
        """Lines of a file of the index (see `service.source` for what is refused)."""
        return read_lines(self.settings.repo_path, self._indexed_files(), path, start, end)

    def _indexed_files(self) -> dict[str, str]:
        """{path: sha256} of the graph's files, read again only when the graph was replaced. While
        an index job runs the last list serves, so the notes of an answer can still be opened."""
        kept = self._files
        if kept is not None and self._indexing:
            return kept[1]
        try:
            stat = self.settings.graph_db_path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        if kept is not None and kept[0] == stamp:
            return kept[1]
        with self._reading():
            graph = self._graph()
            try:
                files = dict(graph.execute("SELECT path, sha256 FROM files").fetchall())
            finally:
                graph.close()
        if stamp is not None:
            self._files = (stamp, files)
        return files

    # --- answering ---------------------------------------------------------------------------

    def ask(self, question: str, options: AskOptions | None = None) -> AnswerStream:
        """Start an answer; the generator is made here, so a missing key fails before any work."""
        options = options or AskOptions()
        settings = self.settings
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
                        question, chosen, include_tests=options.include_tests
                    )
                except ServiceError as error:
                    event.not_found = error.code == "no_results"
                    raise
                pack = found.pack
                event.results = len(pack.parts)
                event.context_tokens = pack.tokens
                emit(
                    Started(
                        generator.model, question, len(pack.parts), len(pack.files), pack.tokens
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

    # --- indexing ----------------------------------------------------------------------------

    def start_index(
        self,
        *,
        include_tests: bool = True,
        recreate: bool = False,
        dry_run: bool = False,
        with_graph: bool = True,
        max_tokens: int | None = None,
    ) -> Job:
        """Start a job that brings the index to the state of the configured repository.

        What it may embed is capped by `API_INDEX_MAX_TOKENS`: a larger run is refused before
        anything is sent (a full index is run from the CLI, with the owner's approval).
        """
        settings = self.settings
        if not settings.api_index_enabled:
            raise ServiceError(
                "not_allowed",
                "indexing through the service is off; set API_INDEX_ENABLED=true, or stop the "
                "service and run `rag index`",
            )
        root = settings.repo_path
        if not root.is_dir():
            raise ServiceError("invalid", "the configured repository is not a directory")
        ceiling = settings.api_index_max_tokens
        allowed = ceiling if max_tokens is None else min(max_tokens, ceiling)
        embedder = None if dry_run else self.embedder()
        options: dict[str, Any] = {
            "include_tests": include_tests,
            "recreate": recreate,
            "dry_run": dry_run,
            "graph": with_graph,
            "max_tokens": allowed,
        }

        def function(job: Job) -> dict[str, Any]:
            files = read_repository(root, settings.max_file_size_bytes, settings.max_chunk_bytes)
            chunks = select_chunks(files, include_tests=include_tests)
            if dry_run:
                return self._dry_run(files, chunks, recreate)
            assert embedder is not None
            self._indexing = True
            try:
                with self._lock:
                    outcome = run_index(
                        settings,
                        embedder,
                        self._client,
                        files,
                        chunks,
                        root,
                        recreate=recreate,
                        with_graph=with_graph,
                        max_tokens=allowed,
                        on_progress=job.progress,
                    )
            except IndexRefused as error:
                raise ServiceError("index_refused", str(error)) from error
            except (ManifestError, IndexMismatchError) as error:
                raise ServiceError("index_mismatch", str(error)) from error
            except EmbeddingError as error:
                raise ServiceError(
                    "embedding_failed", f"{error}; what was embedded is stored, run the job again"
                ) from error
            finally:
                self._indexing = False
            return _summary(outcome)

        return self.jobs.start(options, function)

    def _dry_run(self, files: Sequence[Any], chunks: Sequence[Chunk], recreate: bool) -> dict:
        settings = self.settings
        with self._lock:
            store = None
            if not recreate and self._client.collection_exists(settings.qdrant_collection):
                store = ChunkStore(
                    self._client,
                    settings.qdrant_collection,
                    settings.embedding_dim,
                    settings.voyage_model,
                )
            try:
                report = plan_dry_run(settings, files, chunks, store, recreate)
            except (ManifestError, IndexMismatchError) as error:
                raise ServiceError("index_mismatch", str(error)) from error
        plan = report.plan
        return {
            "dry_run": True,
            "files": report.files,
            "chunks": report.chunks,
            "files_added": plan.files_added,
            "files_changed": plan.files_changed,
            "files_deleted": plan.files_deleted,
            "to_add": plan.added,
            "to_update": plan.updated,
            "to_move": len(plan.moved),
            "to_delete": plan.deleted,
            "unchanged": plan.unchanged,
            "to_embed": len(plan.embed),
            "estimated_tokens": plan.estimated_tokens,
            "graph": report.graph.status,
        }


def _summary(outcome: IndexOutcome) -> dict[str, Any]:
    result = outcome.result
    return {
        "dry_run": False,
        "files": outcome.files,
        "chunks": outcome.chunks,
        "already_stored": result.already_done,
        "embedded": result.embedded,
        "added": result.added,
        "updated": result.updated,
        "moved": result.moved,
        "removed": result.deleted,
        "points_stored": result.stored,
        "tokens": result.tokens,
        "requests": result.requests,
        "seconds": round(result.elapsed_seconds, 2),
        "graph": outcome.graph.status if outcome.graph is not None else None,
    }
