import ipaddress
import json
import signal
import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import closing, suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, NoReturn, cast, get_args

import typer
import uvicorn
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException
from sqlalchemy.exc import SQLAlchemyError
from tree_sitter import Node

from coderag.adapters.contract import FileReading
from coderag.api.app import create_app
from coderag.api.examples import EXAMPLES_PATH, record_examples
from coderag.api.sse import trace_result
from coderag.chunking.chunker import chunk_source
from coderag.chunking.fixed import FIXED_CHUNK_TOKENS, fixed_chunks
from coderag.chunking.model import (
    Chunk,
    ChunkKind,
    Dependency,
    DependencyKind,
    DependencyVia,
    Route,
)
from coderag.config import MissingSettingError, Settings
from coderag.context.build import ContextParams
from coderag.context.docs import SourceChoice, docs_mode
from coderag.context.expand import ExpandParams
from coderag.context.pack import Pack
from coderag.coverage import Scope
from coderag.coverage import report as coverage_report
from coderag.coverage import summary as coverage_summary
from coderag.db import prepare
from coderag.embed.base import Embedder, EmbeddingError
from coderag.embed.cache import CachedQueryEmbedder, QueryCache, RememberingEmbedder
from coderag.embed.estimate import measure_embedding, render_embedding_report
from coderag.embed.limits import RateLimiter
from coderag.embed.pricing import estimate_cost, format_cost
from coderag.embed.text import embedding_text
from coderag.embed.tokens import budget_tokens
from coderag.embed.voyage import VoyageEmbedder
from coderag.eval.ablation import (
    CONFIG_KEYS,
    AblationConfig,
    Reranking,
    chosen_configs,
    context_params,
    pack_maker,
    ranked_search,
)
from coderag.eval.ablation_report import Measured, render_ablation, scores_of
from coderag.eval.answer_notes import AnswerNote, load_notes
from coderag.eval.answers import (
    AnswerSection,
    JudgeSpec,
    PackFor,
    Tools,
    evaluate_answers,
)
from coderag.eval.context_eval import SEEDS_GRID, context_report
from coderag.eval.diff import compare_runs, render_comparison
from coderag.eval.golden import GoldenQuestion, load_golden
from coderag.eval.heldout import HELDOUT_CONFIGS, decide, render_heldout
from coderag.eval.judge import JUDGE_VERSION
from coderag.eval.metrics import DEPTH
from coderag.eval.metrics import measure as measure_outcomes
from coderag.eval.phase1 import measure, measure_timings, render_report
from coderag.eval.queries import read_queries, render_side_by_side
from coderag.eval.reliability import means, render_reliability_report
from coderag.eval.retrieval import Search, evaluate
from coderag.eval.run import (
    EvalRun,
    RunError,
    find_run,
    load_run,
    measure_rows,
    new_run,
    render_run,
    save_run,
    to_json,
    with_free_id,
)
from coderag.eval.sweep import Axes, collect, outcomes_of, render_sweep, sweep
from coderag.generate.answer import Answer, AnswerParams, answer_question
from coderag.generate.base import GenerationError, Generator
from coderag.generate.cache import AnswerCache, WriteOnlyCache
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.prompt import PROMPT_VERSION
from coderag.generate.spend import SpendGuard, SpendLimitError, eval_guard, use_guard
from coderag.graph.api_links import LinkedCall, linked_calls, report_calls
from coderag.graph.build import (
    SourceFile,
    build_graph,
    graph_in_memory,
    read_repository,
    repository_revision,
)
from coderag.graph.query import format_callees, format_callers, format_symbol
from coderag.graph.report import measure_build, measure_graph, render_graph_report
from coderag.graph.schema import SchemaVersionError, open_graph
from coderag.graph.sync import GraphSync
from coderag.index.copy import (
    CopyError,
    Verification,
    copy_index,
    open_collection,
    verify_index,
)
from coderag.index.fusion import FusedHit, FusionParams, hybrid_search
from coderag.index.manifest import ManifestError
from coderag.index.migrate import MigrationError, migrate, open_source, verify_copy
from coderag.index.pipeline import select_chunks
from coderag.index.plan import Plan
from coderag.index.reencode import reencode_sparse
from coderag.index.store import ChunkStore, Hit, IndexMismatchError, connect
from coderag.linking import Reason, Status, Through
from coderag.observe.events import Event, fill_answer, observed
from coderag.observe.logs import configure as configure_logs
from coderag.parsing.python import ParseResult, line_range, parse
from coderag.repos import (
    Registry,
    RepoError,
    index_warning,
    new_repo,
    open_repo,
    settings_for,
)
from coderag.repos.remove import remove_repo
from coderag.rerank.base import Reranker, RerankError
from coderag.rerank.cache import CachedReranker, RerankCache
from coderag.rerank.documents import DocumentMode, document_reader
from coderag.rerank.pipeline import RerankedHit, rerank_hits
from coderag.rerank.summary import rerank_run_settings
from coderag.rerank.voyage import VoyageReranker
from coderag.scan import ScanResult, scan
from coderag.service.engine import Engine
from coderag.service.errors import ServiceError
from coderag.service.indexing import IndexRefused, code_files, plan_dry_run, run_index
from coderag.service.queue import Job, JobBusy, Lost, Queue
from coderag.service.repository import (
    Sources,
    docs_settings,
    index_repository,
    plan_repository,
    read_sources,
)
from coderag.service.retrieval import retrieve_pack
from coderag.service.stream import Failed
from coderag.service.tracing import TraceFinished, TraceStarted, TraceStream
from coderag.service.worker import check as check_worker
from coderag.service.worker import run as run_worker
from coderag.tracer.chain import TraceLink, Withdrawn
from coderag.tracer.loop import Step
from coderag.tracer.model import ClaudeTurns, TurnModel

app = typer.Typer(
    no_args_is_help=True,
    help="Code-aware RAG over Python repositories.",
)


RepoOption = Annotated[
    str | None,
    typer.Option(
        "--repo",
        help="Id of a registered repository (`rag repo list`); DEFAULT_REPO or the only one.",
    ),
]


def _repo_settings(repo: str | None = None, *, register: bool = False) -> Settings:
    """The settings of one repository (see `coderag.repos.open_repo`), or a one-line error."""
    try:
        return open_repo(Settings(), repo, register=register)
    except RepoError as error:
        _fail(str(error))


def _format_dirs(label: str, dirs: tuple[str, ...]) -> str:
    return f"{label} ({len(dirs)}): " + (", ".join(dirs) if dirs else "none")


def format_scan_report(result: ScanResult, max_file_size_bytes: int, elapsed_seconds: float) -> str:
    """Render a scan result as plain text. KB here means 1000 bytes, like the size limit."""
    lines = [
        f"Scan root: {result.root.as_posix()}",
        f"Max file size: {max_file_size_bytes} bytes",
        f"Included: {len(result.included)} (tests: {result.test_count})",
        f"Excluded: {len(result.excluded)}",
    ]
    lines += [f"  {reason.value}: {count}" for reason, count in result.exclusion_counts.items()]
    lines.append(_format_dirs("Pruned directories", result.pruned_dirs))
    lines.append(_format_dirs("Unreadable directories", result.unreadable_dirs))
    lines.append("Largest files:")
    largest = result.largest(5)
    if largest:
        lines += [f"  {size / 1000:>8.1f} KB  {path}" for path, size in largest]
    else:
        lines.append("  none")
    lines.append(f"Scan time: {elapsed_seconds:.2f} s")
    return "\n".join(lines)


@app.command("scan")
def scan_command(
    path: Annotated[
        Path | None,
        typer.Argument(help="Directory to scan. Defaults to REPO_PATH."),
    ] = None,
) -> None:
    """List the .py files that would be indexed, and why the others are excluded."""
    settings = Settings()
    root = path if path is not None else settings.repo_path
    started = time.perf_counter()
    try:
        result = scan(root, settings.max_file_size_bytes)
    except OSError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=2) from error
    elapsed = time.perf_counter() - started
    typer.echo(format_scan_report(result, settings.max_file_size_bytes, elapsed))


def _definition_name(node: Node, source: bytes) -> str | None:
    """Name of a function or class; a decorated definition reports the name it wraps."""
    if node.type == "decorated_definition":
        definition = node.child_by_field_name("definition")
        if definition is None:
            return None
        node = definition
    if node.type not in ("function_definition", "class_definition"):
        return None
    name = node.child_by_field_name("name")
    if name is None:
        return None
    return source[name.start_byte : name.end_byte].decode("utf-8", errors="replace")


def format_parse_debug(result: ParseResult) -> str:
    """Render the top-level named nodes of a parse as one line each, after a has_error line."""
    lines = [f"has_error: {result.has_error}"]
    nodes = result.tree.root_node.named_children
    if not nodes:
        lines.append("(no top-level nodes)")
    width = max((len(node.type) for node in nodes), default=0)
    for node in nodes:
        first, last = line_range(node)
        line = f"{node.type:<{width}}  L{first}-{last}"
        name = _definition_name(node, result.source)
        if name is not None:
            line += f"  name={name}"
        lines.append(line)
    return "\n".join(lines)


def _read_source(path: Path) -> bytes:
    """The bytes of a file, or a one-line error and exit code 2."""
    try:
        return path.read_bytes()
    except OSError as error:
        typer.echo(f"Error: cannot read {path}: {error.strerror or error}", err=True)
        raise typer.Exit(code=2) from error


@app.command("parse-debug")
def parse_debug(path: Annotated[Path, typer.Argument(help="Python file to parse.")]) -> None:
    """Print the top-level syntax nodes of a Python file with their line ranges."""
    source = _read_source(path)
    # A file with syntax errors is still reported (exit code 0): this tool describes, it
    # does not judge.
    typer.echo(format_parse_debug(parse(source)))


def _route_text(route: Route) -> str:
    return f"{route.method} {route.path}"


def _dependency_text(dependency: Dependency) -> str:
    target = dependency.target if dependency.target is not None else "?"
    if dependency.kind is DependencyKind.SECURITY:
        target = f"Security({target})"
    return f"{target} (alias)" if dependency.via is DependencyVia.ALIAS else target


def _chunk_summary(chunk: Chunk) -> list[str]:
    """What the chunk's metadata adds to its line; each item only when there is something."""
    items = []
    if chunk.imports:
        items.append(f"imports={len(chunk.imports)}")
    if chunk.calls:
        items.append(f"calls={len(chunk.calls)}")
    if chunk.routes:
        items.append("routes: " + ", ".join(_route_text(route) for route in chunk.routes))
    if chunk.dependencies:
        items.append("deps: " + ", ".join(_dependency_text(d) for d in chunk.dependencies))
    return items


def _chunk_details(chunk: Chunk) -> list[str]:
    """Every metadata field of a chunk that has a value, under the chunk's line."""
    indent = "    "
    lines = []
    if chunk.signature:
        lines.append(f"{indent}signature: {chunk.signature}")
    if chunk.decorators:
        lines.append(f"{indent}decorators: " + ", ".join(f"@{d}" for d in chunk.decorators))
    if chunk.docstring:
        lines.append(f"{indent}docstring:")
        lines += [f"{indent}  {line}".rstrip() for line in chunk.docstring.split("\n")]
    if chunk.imports:
        lines.append(f"{indent}imports:")
        lines += [f"{indent}  {line}" for line in chunk.imports]
    if chunk.calls:
        lines.append(f"{indent}calls: " + ", ".join(chunk.calls))
    if chunk.routes:
        lines.append(f"{indent}routes:")
        lines += [
            f"{indent}  {_route_text(r)} -> {r.handler} (on {r.receiver}, line {r.line})"
            for r in chunk.routes
        ]
    if chunk.dependencies:
        lines.append(f"{indent}dependencies:")
        lines += [
            f"{indent}  {d.kind.value} {d.target or '?'} [{d.via.value}] (line {d.line})"
            for d in chunk.dependencies
        ]
    return lines


def format_chunk_debug(
    chunks: tuple[Chunk, ...],
    has_error: bool,
    max_chunk_bytes: int,
    *,
    details: bool = False,
    embed_text: bool = False,
) -> str:
    """Render one line per chunk: kind, lines, size, name, part, what it uses and declares.

    details adds every metadata field under the line; embed_text adds the text that would go
    to the embedding model.
    """
    lines = [
        f"has_error: {has_error}",
        f"chunks: {len(chunks)} (max size: {max_chunk_bytes} bytes)",
    ]
    kind_width = max((len(chunk.kind) for chunk in chunks), default=0)
    ranges = [f"L{chunk.start_line}-{chunk.end_line}" for chunk in chunks]
    range_width = max((len(text) for text in ranges), default=0)
    size_width = max((len(str(chunk.size_bytes)) for chunk in chunks), default=0)
    for chunk, line_text in zip(chunks, ranges, strict=True):
        line = (
            f"{chunk.kind:<{kind_width}}  {line_text:<{range_width}}  "
            f"{chunk.size_bytes:>{size_width}} B"
        )
        if chunk.qualname is not None:
            line += f"  {chunk.qualname}"
        if chunk.part_count > 1:
            line += f"  [{chunk.part}/{chunk.part_count}]"
        for item in _chunk_summary(chunk):
            line += f"  {item}"
        if chunk.defined_names:
            line += f"  defines: {', '.join(chunk.defined_names)}"
        lines.append(line)
        if details:
            lines += _chunk_details(chunk)
        if embed_text:
            lines.append("    embedding text:")
            lines += [f"    | {text_line}" for text_line in embedding_text(chunk).split("\n")]
    return "\n".join(lines)


@app.command("chunk-debug")
def chunk_debug(
    path: Annotated[Path, typer.Argument(help="Python file to chunk.")],
    details: Annotated[
        bool, typer.Option("--details", help="Show every metadata field of each chunk.")
    ] = False,
    embed_text: Annotated[
        bool, typer.Option("--embed-text", help="Show the text that would be embedded.")
    ] = False,
) -> None:
    """Print the chunks of a Python file with their line ranges, sizes and metadata."""
    source = _read_source(path)
    max_chunk_bytes = Settings().max_chunk_bytes
    chunks = chunk_source(source, path.as_posix(), max_chunk_bytes)
    report = format_chunk_debug(
        chunks, parse(source).has_error, max_chunk_bytes, details=details, embed_text=embed_text
    )
    typer.echo(report)


@app.command("phase1-report")
def phase1_report(
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Write the report to this file instead of printing it."
        ),
    ] = None,
    repo: RepoOption = None,
    timings: Annotated[
        bool, typer.Option("--timings/--no-timings", help="Measure times (takes longer).")
    ] = True,
) -> None:
    """Measure scanning, parsing and chunking, compare with Python's ast, and write the report."""
    settings = _repo_settings(repo)
    root = settings.repo_path
    if not root.is_dir():
        typer.echo(f"Error: {root} is not a directory", err=True)
        raise typer.Exit(code=2)
    sizes = {
        "max_file_size_bytes": settings.max_file_size_bytes,
        "max_chunk_bytes": settings.max_chunk_bytes,
    }
    result = measure(root, tag=settings.fastapi_tag, sha=settings.fastapi_sha, **sizes)
    report = render_report(result, measure_timings(root, **sizes) if timings else None)
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}")


def _open_graph(db: Path | None, repo: str | None) -> sqlite3.Connection:
    """The graph database of a repository, or a one-line error and exit code 2."""
    path = db if db is not None else _repo_settings(repo).graph_db_path
    try:
        return open_graph(path)
    except FileNotFoundError as error:
        typer.echo(
            f"Error: no graph at {path.as_posix()}; build it with: rag graph-build", err=True
        )
        raise typer.Exit(code=2) from error
    except SchemaVersionError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=2) from error


DbOption = Annotated[
    Path | None,
    typer.Option("--db", help="Graph database. Defaults to the configured GRAPH_DB_PATH."),
]
LimitOption = Annotated[
    int, typer.Option("--limit", "-n", help="Lines shown per list; 0 shows all.")
]


@app.command("graph-build")
def graph_build(
    repo: RepoOption = None,
    db: DbOption = None,
) -> None:
    """Build the symbol graph (files, symbols, imports, calls, inheritance, dependencies)."""
    settings = _repo_settings(repo, register=True)
    root = settings.repo_path
    if not root.is_dir():
        typer.echo(f"Error: {root} is not a directory", err=True)
        raise typer.Exit(code=2)
    path = db if db is not None else settings.graph_db_path
    started = time.perf_counter()
    files = read_repository(
        root, settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope
    )
    counts = build_graph(files, path, source=repository_revision(root))
    elapsed = time.perf_counter() - started
    typer.echo(f"Graph written to {path.as_posix()}")
    for table, count in counts.items():
        typer.echo(f"  {table}: {count}")
    typer.echo(f"Build time: {elapsed:.2f} s")


@app.command("graph-report")
def graph_report(
    repo: RepoOption = None,
    db: DbOption = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Write the report to this file instead of printing it."
        ),
    ] = None,
    timings: Annotated[
        bool, typer.Option("--timings/--no-timings", help="Measure build times (takes longer).")
    ] = True,
) -> None:
    """Build the symbol graph, measure it and write the report (reports/graph.md)."""
    settings = _repo_settings(repo)
    root = settings.repo_path
    if not root.is_dir():
        typer.echo(f"Error: {root} is not a directory", err=True)
        raise typer.Exit(code=2)
    path = db if db is not None else settings.graph_db_path
    sizes = (settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope)
    build_graph(read_repository(root, *sizes), path, source=repository_revision(root))
    connection = open_graph(path)
    try:
        stats = measure_graph(connection)
    finally:
        connection.close()
    report = render_graph_report(stats, measure_build(root, path, sizes) if timings else None)
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}")


@app.command("embed-estimate")
def embed_estimate(
    repo: RepoOption = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Write the report to this file instead of printing it."
        ),
    ] = None,
) -> None:
    """Estimate the tokens and the cost of embedding every chunk (no API call is made)."""
    settings = _repo_settings(repo)
    root = settings.repo_path
    if not root.is_dir():
        typer.echo(f"Error: {root} is not a directory", err=True)
        raise typer.Exit(code=2)
    files = read_repository(
        root, settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope
    )
    report = render_embedding_report(
        measure_embedding(files, settings.voyage_model, repository_revision(root))
    )
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}")


def _answer(connection: sqlite3.Connection, text: str | None, name: str) -> None:
    connection.close()
    if text is None:
        typer.echo(f"No symbol matches {name!r}.", err=True)
        raise typer.Exit(code=1)
    typer.echo(text)


@app.command("symbol")
def symbol_command(
    name: Annotated[str, typer.Argument(help="Name, Qualified.name or path.py::Qualified.name.")],
    db: DbOption = None,
    limit: LimitOption = 50,
    repo: RepoOption = None,
) -> None:
    """Show a symbol: where it is, its signature, bases, routes and dependencies."""
    connection = _open_graph(db, repo)
    _answer(connection, format_symbol(connection, name, limit), name)


@app.command("callers")
def callers_command(
    name: Annotated[str, typer.Argument(help="Name, Qualified.name or path.py::Qualified.name.")],
    db: DbOption = None,
    limit: LimitOption = 50,
    repo: RepoOption = None,
) -> None:
    """List what calls a symbol, resolved calls apart from candidates found by name only."""
    connection = _open_graph(db, repo)
    _answer(connection, format_callers(connection, name, limit), name)


@app.command("callees")
def callees_command(
    name: Annotated[str, typer.Argument(help="Name, Qualified.name or path.py::Qualified.name.")],
    db: DbOption = None,
    limit: LimitOption = 50,
    repo: RepoOption = None,
) -> None:
    """List what a symbol calls, and what each call was resolved to."""
    connection = _open_graph(db, repo)
    _answer(connection, format_callees(connection, name, limit), name)


def make_embedder(settings: Settings, rate_limiter: RateLimiter | None = None) -> Embedder:
    """The embedder the index and search commands use (tests replace it with a fake)."""
    return VoyageEmbedder.from_settings(settings, rate_limiter=rate_limiter)


def make_generator(settings: Settings, model: str) -> Generator:
    """The generator `rag ask` uses (tests replace it with a fake)."""
    return AnthropicGenerator.from_settings(settings, model)


def make_turns(settings: Settings, model: str) -> TurnModel:
    """The model `rag trace` uses (tests replace it with a fake)."""
    return ClaudeTurns.from_settings(settings, model)


def make_reranker(settings: Settings) -> Reranker:
    """The reranker the search and eval commands use (tests replace it with a fake)."""
    return VoyageReranker.from_settings(settings)


def _fail(message: str, code: int = 2) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(code=code)


def _open_embedder(settings: Settings) -> Embedder:
    try:
        return make_embedder(settings)
    except MissingSettingError as error:
        _fail(str(error))


def _open_asking_embedder(settings: Settings) -> Embedder:
    """The embedder for a question: asked before, it gets the same vector and so the same order."""
    return RememberingEmbedder(_open_embedder(settings), settings.query_cache_path)


def _open_reranker(settings: Settings) -> Reranker:
    try:
        return make_reranker(settings)
    except MissingSettingError as error:
        _fail(str(error))


def _open_client(settings: Settings) -> QdrantClient:
    try:
        client = connect(settings)
        if settings.qdrant_url:
            try:
                client.get_collections()  # a server is asked once, so its absence is said plainly
            except ResponseHandlingException:
                client.close()
                _fail(f"cannot reach the Qdrant server at {settings.qdrant_url}")
        return client
    except RuntimeError as error:
        if "already accessed" in str(error):
            _fail(
                f"the index at {settings.qdrant_path.as_posix()} is in use by another process "
                "(local Qdrant allows one at a time); wait for it, or set QDRANT_URL for a server"
            )
        raise


DRIFT_HINT_RATIO = 0.10  # the sparse weights are worth recomputing past this much drift


def _plan_lines(plan: Plan) -> list[str]:
    return [
        f"  files:   {plan.files_added} added, {plan.files_changed} changed, "
        f"{plan.files_deleted} deleted",
        f"  chunks:  {plan.added} to add, {plan.updated} to update, {len(plan.moved)} moved "
        f"(payload only), {plan.deleted} to delete, {plan.unchanged} unchanged",
    ]


def _dry_run(settings: Settings, sources: Sources, recreate: bool) -> None:
    """Say what `rag index` would do. Nothing is sent, written or created."""
    client: QdrantClient | None = None
    if not recreate and (settings.qdrant_url or settings.qdrant_path.is_dir()):
        client = _open_client(settings)
    try:
        planned = plan_repository(settings, sources, client, recreate=recreate)
    except (ManifestError, IndexMismatchError) as error:
        _fail(str(error))
    finally:
        if client is not None:
            client.close()
    report = planned.code
    plan, reconciled = report.plan, report.reconciled
    files, chunks = sources.files, sources.code
    typer.echo(
        f"Dry run: {len(chunks)} chunks from {code_files(files)} files; nothing was changed."
    )
    for line in _plan_lines(plan):
        typer.echo(line)
    adopted = len(reconciled.adopt)
    if adopted or reconciled.drop:
        typer.echo(
            f"  manifest: {adopted} points to take in, {len(reconciled.drop)} rows to drop "
            "(the manifest is brought in line with the index at the next run)"
        )
    tokens = plan.estimated_tokens
    typer.echo(f"  to embed: about {tokens} tokens in {len(plan.embed)} chunks")
    typer.echo(
        f"  cost at list price: about {format_cost(estimate_cost(settings.voyage_model, tokens))}"
    )
    if report.graph is not None:
        typer.echo(_graph_line(report.graph, dry=True))
    for what, part, count in (
        ("documentation", planned.documents, sources.document_files),
        ("other files", planned.sections, sources.section_files),
    ):
        if part is None:
            continue
        beside = part.plan
        typer.echo(
            f"  {what}: {part.chunks} sections from "
            f"{count} files; {beside.added} to add, "
            f"{beside.updated} to update, {beside.deleted} to delete, "
            f"{beside.unchanged} unchanged"
        )
        typer.echo(
            f"  to embed for the {what}: about {beside.estimated_tokens} tokens in "
            f"{len(beside.embed)} sections"
        )
    if planned.documents is not None or planned.sections is not None:
        total = planned.estimated_tokens
        typer.echo(
            f"  in all: about {total} tokens, "
            f"{format_cost(estimate_cost(settings.voyage_model, total))} at list price"
        )


def _graph_line(difference: GraphSync, dry: bool) -> str:
    if difference.status == "unchanged":
        return "  graph:   up to date"
    verb = "would be " if dry else "was "
    what = "made" if difference.status == "created" else "built again"
    return (
        f"  graph:   {verb}{what} ({difference.files_added} files added, "
        f"{difference.files_changed} changed, {difference.files_removed} removed"
        + (
            f", {difference.files_outdated} read again by another version of their reader"
            if difference.files_outdated
            else ""
        )
        + (", linked by another version" if difference.links_outdated else "")
        + ")"
    )


@app.command()
def index(
    repo: RepoOption = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="Leave the test files out of the index.")
    ] = False,
    recreate: Annotated[
        bool,
        typer.Option("--recreate", help="Drop the collection first (needed after a model change)."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Print what would be added, updated and deleted. Sends and changes nothing.",
        ),
    ] = False,
    no_graph: Annotated[
        bool, typer.Option("--no-graph", help="Leave the symbol graph as it is.")
    ] = False,
    allow_removal: Annotated[
        bool,
        typer.Option(
            "--allow-removal",
            help="Let the run remove most of the index (refused without it).",
        ),
    ] = False,
    no_docs: Annotated[
        bool,
        typer.Option(
            "--no-docs", help="Leave the indexes of documentation and other files as they are."
        ),
    ] = False,
    max_tokens: Annotated[
        int | None,
        typer.Option(
            "--max-tokens",
            min=0,
            help="Refuse, before anything is sent, a run that would embed more than this.",
        ),
    ] = None,
    to_worker: Annotated[
        bool,
        typer.Option(
            "--queue",
            help="Queue the run for `rag worker` instead of doing it here (needs QDRANT_URL).",
        ),
    ] = False,
) -> None:
    """Bring the vector indexes (and the symbol graph) to the state of the repository.

    Code, Markdown documentation and the sections of other files (YAML, JSON, SQL, ...; only of
    repositories of the scope `all`) go into a collection each, and what became of every file is
    recorded (`rag repo coverage`). Only new and changed chunks are embedded; chunks of
    deleted code are removed. A run that would remove more than half of an index, or all of it,
    is refused without --allow-removal. A repository over a size limit (REPO_MAX_*) is refused
    before anything is sent, and so is one that has a queued or running job.
    """
    settings = _repo_settings(repo, register=not dry_run)
    root = settings.repo_path
    if not root.is_dir():
        _fail(f"{root} is not a directory")
    options = {
        "include_tests": not no_tests,
        "docs": not no_docs,
        "recreate": recreate,
        "dry_run": False,
        "graph": not no_graph,
        "max_tokens": max_tokens,
        "allow_removal": allow_removal,
    }
    if to_worker:
        _queue_run(settings, options, dry_run)
        return
    try:
        sources = read_sources(settings, include_tests=not no_tests, include_docs=not no_docs)
    except IndexRefused as error:  # over a limit of size: nothing is opened or sent
        _fail(str(error))
    files, chunks = sources.files, sources.code
    if dry_run:
        _dry_run(settings, sources, recreate)
        return
    embedder = _open_embedder(settings)
    typer.echo(
        f"{len(chunks)} chunks from {code_files(files)} files"
        f"{' (tests left out)' if no_tests else ''}; model {embedder.model}"
    )
    if sources.documents:
        typer.echo(
            f"{len(sources.documents)} sections from {sources.document_files} documentation files"
        )
    if sources.sections:
        typer.echo(f"{len(sources.sections)} sections from {sources.section_files} other files")
    client = _open_client(settings)
    store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
    queue = _job_queue(settings)

    try:
        # the run holds its repository, so no job of it can be queued meanwhile
        with queue.held(settings.repo_id or "", options) as job:

            def progress(done: int, total: int) -> None:
                typer.echo(f"  {done}/{total} chunks stored")
                try:
                    queue.keep(job, done=done, total=total)
                except Lost:  # only the record of the run: it goes on
                    pass

            made = index_repository(
                settings,
                sources,
                embedder,
                client,
                recreate=recreate,
                with_graph=not no_graph,
                max_tokens=max_tokens,
                allow_removal=allow_removal,
                on_progress=progress,
            )
    except JobBusy as error:
        _fail(f"{error}; see `rag jobs list`")
    except (ManifestError, IndexMismatchError, IndexRefused) as error:
        _fail(str(error))
    except EmbeddingError as error:
        _fail(
            f"{error}\nWhat was embedded is stored ({store.count()} points); "
            "run the command again to continue.",
            code=1,
        )
    except KeyboardInterrupt:
        typer.echo(
            f"\nInterrupted. {store.count()} points are stored; run the command again to continue.",
            err=True,
        )
        raise typer.Exit(code=130) from None
    finally:
        client.close()
    outcome = made.code
    result = outcome.result
    typer.echo(f"Indexed {result.chunks} chunks into {settings.qdrant_collection!r}")
    typer.echo(f"  already stored: {result.already_done}")
    typer.echo(
        f"  embedded now:   {result.embedded} ({result.added} new, {result.updated} changed)"
    )
    typer.echo(f"  payload only:   {result.moved} (moved to other lines)")
    typer.echo(f"  removed:        {result.deleted}")
    typer.echo(f"  points stored:  {result.stored}")
    typer.echo(f"  tokens:         {result.tokens} in {result.requests} requests")
    typer.echo(f"  cost at list price: {format_cost(estimate_cost(embedder.model, result.tokens))}")
    typer.echo(f"  time:           {result.elapsed_seconds:.1f} s")
    stored_length, now_length = result.average_length_stored, result.average_length_now
    if stored_length > 0 and abs(now_length - stored_length) / stored_length > DRIFT_HINT_RATIO:
        typer.echo(
            f"  note: the chunks now average {now_length:.1f} tokens, the sparse weights were made "
            f"for {stored_length:.1f}; `rag reencode-sparse` brings them up to date (no embedding)"
        )
    if outcome.graph is not None:
        typer.echo(_graph_line(outcome.graph, dry=False))
    for part, name in (
        (made.documents, settings.docs_collection),
        (made.sections, settings.sections_collection),
    ):
        if part is not None:
            beside = part.result
            typer.echo(
                f"Indexed {beside.chunks} sections into {name!r}: "
                f"{beside.embedded} embedded now ({beside.tokens} tokens, "
                f"{format_cost(estimate_cost(embedder.model, beside.tokens))}), "
                f"{beside.deleted} removed"
            )


def _job_queue(settings: Settings) -> Queue:
    try:
        return Queue.from_settings(settings)
    except SQLAlchemyError:
        _fail("the database cannot be reached (DATABASE_URL)")


def _queue_run(settings: Settings, options: dict[str, object], dry_run: bool) -> None:
    if dry_run:
        _fail("--dry-run runs here; leave out --queue")
    if not settings.qdrant_url:
        _fail(
            "no worker takes the jobs of a local index folder; leave out --queue, or set QDRANT_URL"
        )
    try:
        job = _job_queue(settings).submit(settings.repo_id or "", options, "worker")
    except JobBusy as error:
        _fail(f"{error}; see `rag jobs list`")
    typer.echo(f"Queued job {job.id}; follow it with `rag jobs show {job.id}`.")


def format_hits(hits: Sequence[Hit]) -> str:
    """Search results, one line each: rank, score, file:lines, qualified name and kind."""
    lines = []
    for rank, hit in enumerate(hits, start=1):
        place = f"{hit.path}:{hit.start_line}-{hit.end_line}"
        name = hit.qualified_name or "<module>"
        lines.append(f"{rank:>3}  {hit.score:.4f}  {place}  {name}  [{hit.kind}]")
    return "\n".join(lines)


def _channel(rank: int | None, score: float | None, spec: str) -> str:
    return "-" if rank is None or score is None else f"{rank} ({score:{spec}})"


def format_fused(hits: Sequence[FusedHit], debug: bool = False) -> str:
    """Hybrid results. With `debug`, the rank (and score) each channel gave every result."""
    if not debug:
        return format_hits([fused.hit for fused in hits])
    lines = [f"{'':>3}  {'fused':>8}  {'dense':<14}  {'sparse':<14}  result"]
    for rank, fused in enumerate(hits, start=1):
        hit = fused.hit
        place = f"{hit.path}:{hit.start_line}-{hit.end_line}"
        name = hit.qualified_name or "<module>"
        dense = _channel(fused.dense_rank, fused.dense_score, ".4f")
        sparse = _channel(fused.sparse_rank, fused.sparse_score, ".2f")
        lines.append(
            f"{rank:>3}  {fused.score:>8.5f}  {dense:<14}  {sparse:<14}  "
            f"{place}  {name}  [{hit.kind}]"
        )
    return "\n".join(lines)


def format_reranked(
    ranked: Sequence[RerankedHit], fused: dict[str, FusedHit], debug: bool = False
) -> str:
    """Reranked results. With `debug`, where the hybrid search had each result and why."""
    if not debug:
        return format_hits([item.hit for item in ranked])
    lines = [f"{'':>3}  {'rerank':>7}  {'before':<16}  {'dense':<14}  {'sparse':<14}  result"]
    for rank, item in enumerate(ranked, start=1):
        hit = item.hit
        place = f"{hit.path}:{hit.start_line}-{hit.end_line}"
        name = hit.qualified_name or "<module>"
        before = f"{item.before_rank} ({item.before_score:.5f})"
        channels = fused.get(hit.chunk_id)
        dense = _channel(channels.dense_rank, channels.dense_score, ".4f") if channels else "-"
        sparse = _channel(channels.sparse_rank, channels.sparse_score, ".2f") if channels else "-"
        lines.append(
            f"{rank:>3}  {item.score:>7.4f}  {before:<16}  {dense:<14}  {sparse:<14}  "
            f"{place}  {name}  [{hit.kind}]"
        )
    return "\n".join(lines)


RerankOption = Annotated[
    bool | None,
    typer.Option(
        "--rerank/--no-rerank",
        help="Let the reranking model reorder the hybrid results (default: RERANK_ENABLED).",
    ),
]
CandidatesOption = Annotated[
    int | None,
    typer.Option(
        "--candidates",
        help="How many hybrid results the reranker reads (default: RERANK_CANDIDATES).",
    ),
]


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="The question or the words to look for.")],
    dense_only: Annotated[
        bool, typer.Option("--dense-only", help="Search by vector similarity only.")
    ] = False,
    sparse_only: Annotated[
        bool,
        typer.Option(
            "--sparse-only", help="Search by the words of the chunks only (no embedding)."
        ),
    ] = False,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug", help="Hybrid search: show the rank each channel gave every result."
        ),
    ] = False,
    kind: Annotated[
        list[str] | None,
        typer.Option("--kind", "-k", help="Only this kind of chunk; repeat for several."),
    ] = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="Leave the chunks of test files out.")
    ] = False,
    limit: Annotated[int, typer.Option("--limit", "-n", help="How many results.")] = 10,
    rerank: RerankOption = None,
    candidates: CandidatesOption = None,
    repo: RepoOption = None,
    sources: Annotated[
        str, typer.Option("--sources", help="code, or docs to search the documentation.")
    ] = "code",
) -> None:
    """Search the index without generating an answer.

    By default both channels are asked and their rankings fused (reciprocal rank fusion);
    --dense-only and --sparse-only ask one of them. --rerank lets a reranking model read the
    best fused results with the question and put them in a better order.
    """
    if dense_only and sparse_only:
        _fail("choose at most one channel: --dense-only or --sparse-only")
    if debug and (dense_only or sparse_only):
        _fail("--debug shows the channels of a hybrid search; leave out --dense-only/--sparse-only")
    kinds = list(kind) if kind else None
    known = {item.value for item in ChunkKind}
    for item in kinds or []:
        if item not in known:
            _fail(f"unknown kind {item!r}; choose from {', '.join(sorted(known))}")
    if limit < 1:
        _fail("--limit must be at least 1")
    if sources not in ("code", "docs"):
        _fail("--sources must be code or docs")
    settings = _repo_settings(repo)
    if sources == "docs":
        settings = docs_settings(settings)
    hybrid = not (dense_only or sparse_only)
    if rerank and not hybrid:
        _fail("--rerank reorders the hybrid search; leave out --dense-only/--sparse-only")
    reranking = hybrid and (settings.rerank_enabled if rerank is None else rerank)
    depth = candidates if candidates is not None else settings.rerank_candidates
    if reranking and depth < limit:
        _fail(f"--candidates ({depth}) must be at least --limit ({limit})")
    mode = "dense" if dense_only else "sparse" if sparse_only else "hybrid"
    with observed(settings, "search", source="cli", mode=mode) as event:
        # The reranker is made first: a missing key must not cost a query embedding.
        reranker = _open_reranker(settings) if reranking else None
        # A sparse search needs no embedder, so it needs no API key and sends nothing anywhere.
        embedder = _open_asking_embedder(settings) if not sparse_only else None
        client = _open_client(settings)
        output: str
        try:
            if not client.collection_exists(settings.qdrant_collection):
                _fail("there is no index yet; run `rag index` first")
            _warn_if_incomplete(settings)
            if embedder is None:
                store = ChunkStore.reader(client, settings.qdrant_collection)
                hits = store.search_sparse(
                    query, limit=limit, kinds=kinds, include_tests=not no_tests
                )
                output = format_hits(hits)
            else:
                store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
                vector = embedder.embed_query(query)
                if dense_only:
                    hits = store.search(
                        vector, limit=limit, kinds=kinds, include_tests=not no_tests
                    )
                    output = format_hits(hits)
                else:
                    fused = hybrid_search(
                        store,
                        vector,
                        query,
                        limit=depth if reranker is not None else limit,
                        params=FusionParams.from_settings(settings),
                        kinds=kinds or (),
                        include_tests=not no_tests,
                    )
                    if reranker is None:
                        hits = [item.hit for item in fused]
                        output = format_fused(fused[:limit], debug=debug)
                    else:
                        document_of = document_reader(
                            DocumentMode(settings.rerank_document), settings.repo_path, settings
                        )
                        ranked, _ = rerank_hits(
                            reranker, query, [item.hit for item in fused], document_of, limit
                        )
                        hits = [item.hit for item in ranked]
                        output = format_reranked(
                            ranked, {item.hit.chunk_id: item for item in fused}, debug=debug
                        )
        except (EmbeddingError, RerankError) as error:
            _fail(str(error), code=1)
        except IndexMismatchError as error:
            _fail(str(error))
        finally:
            client.close()
        event.results = len(hits)
        event.not_found = not hits
        if not hits:
            event.status = "no_results"
            typer.echo("No results.", err=True)
            raise typer.Exit(code=1)
        typer.echo(output)


SourcesOption = Annotated[
    str,
    typer.Option(
        "--sources",
        help="code, docs (the documentation), all (both), or auto: what CONTEXT_DOCS says.",
    ),
]


FillOption = Annotated[
    int | None,
    typer.Option(
        "--fill",
        help="Further results up to this place fill the budget that is left "
        "(CONTEXT_FILL_RESULTS; 0: none).",
    ),
]


@app.command()
def context(
    query: Annotated[str, typer.Argument(help="The question to build the context for.")],
    budget: Annotated[
        int | None,
        typer.Option("--budget", help="Token budget of the context (CONTEXT_TOKEN_BUDGET)."),
    ] = None,
    seeds: Annotated[
        int | None,
        typer.Option("--seeds", help="Search results put in the context (CONTEXT_SEED_RESULTS)."),
    ] = None,
    per_result: Annotated[
        int | None,
        typer.Option(
            "--per-result",
            help="Chunks the graph adds for each result (CONTEXT_EXPAND_PER_RESULT).",
        ),
    ] = None,
    no_expand: Annotated[
        bool, typer.Option("--no-expand", help="Only the search results, nothing from the graph.")
    ] = False,
    fill: FillOption = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="Leave the chunks of test files out of the search.")
    ] = False,
    numbered: Annotated[
        bool,
        typer.Option(
            "--numbered/--no-numbered",
            help="The line number of the file before every line, as the model gets it (default).",
        ),
    ] = True,
    repo: RepoOption = None,
    sources: SourcesOption = "auto",
) -> None:
    """Print the context a language model would be given for a question.

    The best hybrid search results, the chunks the symbol graph adds to them (the class of a
    method, the dependencies of an endpoint, what it calls, who calls it) and, in the room that is
    left, further search results (--fill), packed into the token budget: overlapping ranges are
    one block, every block has a `file:lines` header, and the order is fixed. The context goes to
    the output exactly as `rag ask` sends it (every line has its line number; `--no-numbered`
    leaves them off, which is the text the token budget counts); what was packed is written to the
    error output.
    """
    settings = _repo_settings(repo)
    chosen = _context_params(settings, seeds, per_result, budget, no_expand, fill)
    with observed(settings, "context", source="cli", mode="hybrid") as event:
        pack = _search_pack(settings, query, chosen, no_tests, sources)
        _found(event, pack)
    typer.echo(pack.render(numbered=numbered))
    typer.echo(_pack_summary(pack), err=True)


def _context_params(
    settings: Settings,
    seeds: int | None,
    per_result: int | None,
    budget: int | None,
    no_expand: bool,
    fill: int | None,
) -> ContextParams:
    """The context settings of a command: its options over the settings, checked."""
    try:
        chosen = ContextParams(
            expand=ExpandParams(
                seeds=seeds if seeds is not None else settings.context_seed_results,
                per_result=0
                if no_expand
                else (per_result if per_result is not None else settings.context_expand_per_result),
                fill_to=fill if fill is not None else settings.context_fill_results,
                links=settings.context_links,
            ),
            budget=budget if budget is not None else settings.context_token_budget,
        )
    except ValueError as error:
        _fail(str(error))
    if chosen.expand.seeds < 1:
        _fail("--seeds must be at least 1")
    return chosen


def _warn_if_incomplete(settings: Settings) -> None:
    """Say, beside what was found, that the index lacks part of the repository."""
    warning = index_warning(settings)
    if warning:
        typer.echo(f"Warning: {warning}", err=True)


def _found(event: Event, pack: Pack | None) -> None:
    """Note what was packed on the event, and leave the command when nothing was found."""
    event.not_found = pack is None
    if pack is None:
        event.status = "no_results"
        typer.echo("No results.", err=True)
        raise typer.Exit(code=1)
    event.results = len(pack.parts)
    event.context_tokens = pack.tokens


def _search_pack(
    settings: Settings, query: str, chosen: ContextParams, no_tests: bool, sources: str
) -> Pack | None:
    """Search the index for the question and pack what it finds (None: nothing found)."""
    if sources not in get_args(SourceChoice):
        _fail(f"--sources must be one of {', '.join(get_args(SourceChoice))}")
    if not settings.graph_db_path.is_file():
        _fail(f"there is no graph at {settings.graph_db_path.as_posix()}; run `rag index` first")
    embedder = _open_asking_embedder(settings)
    client = _open_client(settings)
    graph = open_graph(settings.graph_db_path)
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` first")
        _warn_if_incomplete(settings)
        store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
        documentation = None
        beside = settings.sections_collection if sources == "sections" else settings.docs_collection
        if client.collection_exists(beside):
            documentation = ChunkStore(client, beside, embedder.dim, embedder.model)
        pack = retrieve_pack(
            store,
            embedder,
            graph,
            query,
            chosen,
            FusionParams.from_settings(settings),
            include_tests=not no_tests,
            docs=documentation,
            docs_mode=docs_mode(cast(SourceChoice, sources), settings.context_docs),
            docs_margin=settings.context_docs_margin,
        )
    except EmbeddingError as error:
        _fail(str(error), code=1)
    except IndexMismatchError as error:
        _fail(str(error))
    finally:
        graph.close()
        client.close()
    return pack


def _pack_summary(pack: Pack) -> str:
    numbered = budget_tokens(pack.render(numbered=True))
    return (
        f"[{len(pack.parts)} blocks from {len(pack.files)} files, {pack.tokens} of "
        f"{pack.budget} tokens ({numbered} with line numbers), "
        f"{len(pack.left_out)} chunks left out]"
    )


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="The question to answer.")],
    final: Annotated[
        bool,
        typer.Option(
            "--final", help="Use the model of the final measurements (ANSWER_FINAL_MODEL)."
        ),
    ] = False,
    model: Annotated[
        str | None, typer.Option("--model", help="Use this model instead (it needs a list price).")
    ] = None,
    budget: Annotated[
        int | None, typer.Option("--budget", help="Token budget of the context.")
    ] = None,
    seeds: Annotated[int | None, typer.Option("--seeds", help="Search results used.")] = None,
    per_result: Annotated[
        int | None, typer.Option("--per-result", help="Chunks the graph adds per result.")
    ] = None,
    no_expand: Annotated[
        bool, typer.Option("--no-expand", help="Only the search results, nothing from the graph.")
    ] = False,
    fill: FillOption = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="Leave the chunks of test files out of the search.")
    ] = False,
    no_cache: Annotated[
        bool,
        typer.Option("--no-cache", help="Do not read the answer cache (the answer is still kept)."),
    ] = False,
    show_context: Annotated[
        bool, typer.Option("--show-context", help="Print the context that is sent, first.")
    ] = False,
    max_tokens: Annotated[
        int | None, typer.Option("--max-tokens", help="The most the answer may write.")
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="low, medium, high, xhigh or max.")
    ] = None,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict", help="Exit with 3 when a citation is not valid or an answer cites nothing."
        ),
    ] = False,
    repo: RepoOption = None,
    sources: SourcesOption = "auto",
) -> None:
    """Answer a question about the code, with a citation (file:Lx-y) for every claim.

    The context is the one `rag context` prints (written with line numbers, so the model can
    cite exact lines), the answer is streamed, every citation is checked against the blocks of the
    context and the invalid ones are listed. An answer asked for before comes from the local
    cache and costs nothing. Tokens and cost go to the error output and to the answer log.
    """
    settings = _repo_settings(repo)
    chosen = _context_params(settings, seeds, per_result, budget, no_expand, fill)
    params = AnswerParams(
        max_tokens=max_tokens if max_tokens is not None else settings.answer_max_tokens,
        effort=effort if effort is not None else settings.answer_effort,
    )
    if params.max_tokens < 1 or params.effort not in ("low", "medium", "high", "xhigh", "max"):
        _fail("--max-tokens must be at least 1 and --effort one of low, medium, high, xhigh, max")
    chosen_model = model or (settings.answer_final_model if final else settings.answer_model)
    with observed(settings, "answer", source="cli", mode="hybrid") as event:
        event.model = chosen_model
        pack = _search_pack(settings, question, chosen, no_tests, sources)
        _found(event, pack)
        typer.echo(_pack_summary(pack), err=True)
        if show_context:
            typer.echo(pack.render(numbered=True), err=True)
        try:
            generator = make_generator(settings, chosen_model)
        except MissingSettingError as error:
            _fail(str(error))
        cache = AnswerCache.open(settings.answer_cache_path)
        log = Ledger.from_settings(settings).log("use")
        guard = use_guard(settings)
        try:
            answer = answer_question(
                question,
                pack,
                generator,
                params=params,
                cache=WriteOnlyCache(cache) if no_cache else cache,
                log=log,
                guard=guard,
                on_text=lambda piece: typer.echo(piece, nl=False),
            )
        except GenerationError as error:
            event.status = (
                "spend_limit" if isinstance(error, SpendLimitError) else "generation_failed"
            )
            typer.echo("", err=False)
            _fail(str(error), code=1)
        finally:
            cache.close()
        fill_answer(event, answer)
    typer.echo("")
    for line in _answer_summary(answer, guard):
        typer.echo(line, err=True)
    if strict and (answer.invalid_citations or answer.uncited):
        raise typer.Exit(code=3)


@app.command()
def trace(
    question: Annotated[str, typer.Argument(help="The flow to follow.")],
    repo: RepoOption = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the links as JSON instead of text.")
    ] = False,
    max_steps: Annotated[
        int | None, typer.Option("--max-steps", min=1, help="Fewer requests than TRACE_MAX_STEPS.")
    ] = None,
    max_usd: Annotated[
        float | None, typer.Option("--max-usd", help="Less money than TRACE_MAX_USD.")
    ] = None,
) -> None:
    """Follow a flow from the front end to the data, link by link, with read-only tools.

    The model starts from the context `rag ask` would send and looks only for the links that are
    missing. Every link names lines it was shown, and says how sure its connection to the one
    before is. At a limit, or on Ctrl+C, the links found so far are the answer. What happens
    goes to the error output as it happens.
    """
    settings = _repo_settings(repo)
    try:
        engine = Engine(
            settings,
            _open_asking_embedder,
            lambda chosen, model: make_generator(chosen, model),
            turns_factory=lambda chosen, model: make_turns(chosen, model),
        )
    except ServiceError as error:
        _fail(error.detail)
    try:
        stream = engine.trace(
            question, engine.trace_limits(max_steps, max_usd), settings.repo_id, source="cli"
        )
        finished = _follow_trace(stream)
    except ServiceError as error:
        _fail(error.detail, code=1)
    finally:
        engine.close()
    if as_json:
        typer.echo(trace_result(finished).model_dump_json(indent=2))
    else:
        typer.echo(finished.text)
    for line in _trace_summary(finished):
        typer.echo(line, err=True)


def _follow_trace(stream: TraceStream) -> TraceFinished:
    """Say what happens until the trace is over. The first Ctrl+C asks it to stop, which gives the
    links it has; a second one leaves."""
    while True:
        try:
            event = stream.poll()
        except KeyboardInterrupt:
            if stream.cancelled:
                raise
            typer.echo("[stopping; what was found so far follows]", err=True)
            stream.cancel()
            continue
        if isinstance(event, TraceFinished):
            return event
        if isinstance(event, Failed):
            raise event.error
        if event is not None:
            typer.echo(_trace_line(event), err=True)


def _trace_line(event: TraceStarted | Step | TraceLink | Withdrawn) -> str:
    if isinstance(event, TraceStarted):
        line = f"[{event.model}: {event.blocks} blocks from {event.files} files to start from]"
        return f"{line}\nWarning: {event.warning}" if event.warning else line
    if isinstance(event, TraceLink):
        return f"  link {event.id}: {event.layer} {event.citation}"
    if isinstance(event, Withdrawn):
        return f"  link {event.id} withdrawn"
    looked = "; ".join(event.looked) or "wrote down what it has"
    return f"step {event.number}: {looked} ({event.seconds:.1f} s, ${event.cost_usd:.4f})"


def _trace_summary(finished: TraceFinished) -> list[str]:
    made, usage = finished.trace, finished.trace.usage
    lines = [
        f"[{made.status}, {made.ending}: {len(made.links)} links, {len(made.missing)} not found, "
        f"{made.refused} refused; {len(made.steps)} requests, {made.calls} tool calls]",
        f"[tokens: {usage.input_tokens} input, {usage.cache_write_tokens} written to and "
        f"{usage.cache_read_tokens} read from the prompt cache, {usage.output_tokens} output]",
        f"[${made.cost_usd:.4f}, {made.seconds:.1f} s; spent today ${finished.spent_today_usd:.4f} "
        f"of ${finished.daily_limit_usd:.2f}]",
    ]
    if made.detail:
        lines.append(f"[{made.detail}]")
    return lines


def _answer_summary(answer: Answer, guard: SpendGuard) -> list[str]:
    usage = answer.usage
    price = "no list price" if answer.cost_usd is None else f"${answer.cost_usd:.4f}"
    lines = []
    if answer.from_cache:
        lines.append(f"[{answer.model}: from the answer cache, nothing was sent, $0 paid]")
        lines.append(f"[the first call cost {price}]")
    else:
        lines.append(f"[{answer.model}: {price}, {answer.seconds:.1f} s]")
    which = "tokens of the first call" if answer.from_cache else "tokens"
    lines.append(
        f"[{which}: {usage.input_tokens} input, {usage.cache_write_tokens} written to and "
        f"{usage.cache_read_tokens} read from the prompt cache, {usage.output_tokens} output]"
    )
    cited = len(answer.citations)
    lines.append(
        f"[status {answer.status}, stopped on {answer.stop_reason}; {cited} citations, "
        f"{len(answer.invalid_citations)} invalid]"
    )
    for bad in answer.invalid_citations:
        lines.append(f"  invalid citation {bad.citation.text}: {bad.reason}")
    if answer.uncited:
        lines.append("  the answer is marked ANSWERED but cites nothing")
    spent = guard.spent()
    lines.append(
        f"[spent on asking (UTC): today ${spent.today_usd:.4f} of ${guard.daily_usd:.2f}, "
        f"this month ${spent.month_usd:.4f} of ${guard.monthly_usd:.2f}]"
    )
    return lines


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


@app.command()
def serve(
    host: Annotated[
        str | None, typer.Option("--host", help="Address to listen on (default: API_HOST).")
    ] = None,
    port: Annotated[
        int | None, typer.Option("--port", min=1, max=65535, help="Port (default: API_PORT).")
    ] = None,
    allow_remote: Annotated[
        bool,
        typer.Option(
            "--allow-remote",
            help="Listen on an address other than localhost. There is no authentication.",
        ),
    ] = False,
) -> None:
    """Run the web page (at /) and the HTTP API (docs at /docs), on localhost unless told otherwise.

    The service holds the local index while it runs, so `rag index` cannot run next to it: index
    through the service (POST /index) instead, or stop the service first.
    """
    settings = Settings()
    chosen_host = host if host is not None else settings.api_host
    chosen_port = port if port is not None else settings.api_port
    if not _is_loopback(chosen_host):
        if not allow_remote:
            _fail(
                f"{chosen_host} is not a local address, and the API has no authentication (every "
                "request can spend the Voyage and Anthropic budget); add --allow-remote to listen "
                "there anyway"
            )
        typer.echo(f"Warning: listening on {chosen_host} with no authentication.", err=True)
    if chosen_host in ("0.0.0.0", "::"):
        typer.echo(
            "Only requests for these host names are answered (API_ALLOWED_HOSTS): "
            + ", ".join(settings.api_allowed_hosts),
            err=True,
        )
    else:  # the address it was told to listen on is a name it answers to
        name = f"[{chosen_host}]" if ":" in chosen_host else chosen_host
        if name not in settings.api_allowed_hosts:
            settings = settings.model_copy(
                update={"api_allowed_hosts": [*settings.api_allowed_hosts, name]}
            )
    try:
        engine = Engine(
            settings,
            lambda chosen: make_embedder(chosen),
            lambda chosen, model: make_generator(chosen, model),
            turns_factory=lambda chosen, model: make_turns(chosen, model),
        )
    except ServiceError as error:
        _fail(error.detail)
    configure_logs(settings.log_format, settings.log_level)
    engine.jobs.resume()  # jobs a stopped service left behind (local index only)
    try:
        uvicorn.run(create_app(engine), host=chosen_host, port=chosen_port, log_config=None)
    finally:
        engine.close()


@app.command()
def worker(
    once: Annotated[
        bool,
        typer.Option(
            "--check", help="Say what the worker can reach and exit (1 when something is missing)."
        ),
    ] = False,
) -> None:
    """Run the worker: it takes index jobs from the queue, WORKER_CONCURRENCY at a time.

    It needs a Qdrant server (QDRANT_URL); with a local index folder the API runs the jobs itself
    and the worker only waits. It stops on Ctrl+C or when the container is stopped, and gives back
    the jobs it was running.
    """
    settings = Settings()
    if once:
        reach = check_worker(settings)
        qdrant = {None: "local mode, not opened", True: "ok", False: "unreachable"}[reach.qdrant]
        typer.echo(f"database: {'ok' if reach.database else 'unreachable'}")
        typer.echo(f"qdrant: {qdrant}")
        raise typer.Exit(code=0 if reach.ok else 1)
    configure_logs(settings.log_format, settings.log_level)
    stop = threading.Event()
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: stop.set())
    # one limiter for every job: what the account may send a minute is the same for all of them
    limiter = RateLimiter(settings.voyage_requests_per_minute, settings.voyage_tokens_per_minute)
    run_worker(settings, stop, lambda of: make_embedder(of, rate_limiter=limiter))


@app.command("record-examples")
def record_examples_command(
    output: Annotated[
        Path, typer.Option("--output", "-o", help="The file to write.")
    ] = EXAMPLES_PATH,
    golden: Annotated[
        Path, typer.Option("--golden", help="The golden questions (JSON lines).")
    ] = Path("eval/golden.jsonl"),
    repo: RepoOption = None,
) -> None:
    """Answer the example questions of the web page again and keep the answers for it.

    An answer in the cache costs nothing; the others are asked, under the spend limits.
    """
    settings = _repo_settings(repo)
    questions = {q.id: (q.type, q.question) for q in load_golden(golden)}
    try:
        engine = Engine(settings, make_embedder, make_generator)
    except ServiceError as error:
        _fail(error.detail)
    try:
        recorded = record_examples(
            engine.ask,
            questions,
            {
                "repository": settings.repo_path.name,
                "revision": repository_revision(settings.repo_path),
                "prompt_version": PROMPT_VERSION,
                "embedding_model": settings.voyage_model,
            },
        )
    except ServiceError as error:
        _fail(error.detail, code=1)
    finally:
        engine.close()
    text = json.dumps(recorded, ensure_ascii=False, indent=1) + "\n"
    output.write_text(text, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {len(recorded['examples'])} answers to {output}")


@app.command("copy-index")
def copy_index_command(
    url: Annotated[
        str | None,
        typer.Option("--url", help="The server to copy to (default: QDRANT_URL, else localhost)."),
    ] = None,
    collection: Annotated[
        str | None,
        typer.Option("--collection", help="The local collection (QDRANT_COLLECTION)."),
    ] = None,
    target_name: Annotated[
        str | None,
        typer.Option("--as", help="Its name on the server (default: the same name)."),
    ] = None,
    recreate: Annotated[
        bool, typer.Option("--recreate", help="Drop the server's collection first.")
    ] = False,
    samples: Annotated[
        int, typer.Option("--samples", min=1, help="Points whose vectors are compared.")
    ] = 500,
    verify_only: Annotated[
        bool, typer.Option("--verify-only", help="Only compare the two; write nothing.")
    ] = False,
    repo: RepoOption = None,
) -> None:
    """Copy a repository's local index to a Qdrant server without embedding anything, and check
    the copy: its code and its documentation, or the one collection named with --collection.

    The source is the folder of local mode (QDRANT_PATH, so INDEX_DIR chooses the repository),
    whatever QDRANT_URL says. Points are written as they are. Then the two are compared: the
    number of points, every payload, the vectors of a random sample and a few searches in both
    channels. Exit code 1 when they differ.
    """
    settings = _repo_settings(repo)
    name = collection or settings.qdrant_collection
    address = url or settings.qdrant_url or "http://127.0.0.1:6333"
    if not settings.qdrant_path.is_dir():
        _fail(f"there is no local index at {settings.qdrant_path.as_posix()}")
    local = _open_client(settings.model_copy(update={"qdrant_url": None}))
    server: QdrantClient | None = None

    def progress(done: int, total: int) -> None:
        typer.echo(f"  {done}/{total} points copied", err=True)

    results: list[tuple[str, Verification]] = []
    try:
        server = _open_client(settings.model_copy(update={"qdrant_url": address}))
        pairs = [(name, target_name or name)]
        if collection is None and target_name is None:
            for beside in (settings.docs_collection, settings.sections_collection):
                if local.collection_exists(beside) and local.count(beside).count:
                    pairs.append((beside, beside))
        for here, there in pairs:
            source = open_collection(local, here)
            target = ChunkStore(server, there, source.dim, source.model)
            if not verify_only:
                copy_index(source, target, recreate=recreate, on_progress=progress)
            elif not server.collection_exists(there):
                _fail(f"the server has no collection {there!r}")
            results.append((there, verify_index(source, target, samples=samples)))
    except (CopyError, IndexMismatchError) as error:
        _fail(str(error))
    finally:
        local.close()
        if server is not None:
            server.close()
    for there, result in results:
        typer.echo(
            f"Points: {result.source_points} local, {result.target_points} on the server "
            f"({there}). Vectors compared: {result.sampled} (largest dense difference "
            f"{result.max_dense_difference:.1e}). Searches compared: {result.searches}."
        )
        for problem in result.problems[:20]:
            typer.echo(f"  {problem}")
    problems = sum(len(result.problems) for _, result in results)
    if problems:
        _fail(f"the copy differs from the local index ({problems} problems)", code=1)
    typer.echo("The server holds the same index.")


repo_app = typer.Typer(no_args_is_help=True, help="The registered repositories.")
app.add_typer(repo_app, name="repo")
RepoArgument = Annotated[str, typer.Argument(help="Id of the repository.")]


def _registry(settings: Settings) -> Registry:
    try:
        return Registry.from_settings(settings)
    except RepoError as error:
        _fail(str(error))


@repo_app.command("add")
def repo_add(
    repo_id: RepoArgument,
    path: Annotated[Path, typer.Argument(help="The folder of its source.")],
    collection: Annotated[
        str | None,
        typer.Option("--collection", help="Qdrant collection of its code (default repo_<id>)."),
    ] = None,
    data_dir: Annotated[
        Path | None,
        typer.Option("--data-dir", help="Folder of its manifests, graph and caches."),
    ] = None,
    scope: Annotated[
        str,
        typer.Option(
            "--scope",
            help="What is read: every text file, its secrets masked (all), or only Python and "
            "Markdown as they are (adapters).",
        ),
    ] = "all",
) -> None:
    """Register a repository; `rag index --repo <id>` then indexes it.

    Nothing is read, sent or changed in the source folder. --collection and --data-dir take over
    an index made before the registry without embedding it again.
    """
    settings = Settings()
    if scope not in get_args(Scope):
        _fail(f"--scope must be one of {', '.join(get_args(Scope))}")
    if not path.is_dir():
        _fail(f"{path} is not a directory")
    try:
        open_repo(settings)  # an index from before the registry is taken in first
    except RepoError:
        pass  # the registry has repositories already, or the default is another one
    registry = _registry(settings)
    try:
        repo = new_repo(
            settings,
            repo_id,
            path,
            collection=collection,
            data_dir=data_dir,
            scope=cast(Scope, scope),
        )
        registry.add(repo)
    except RepoError as error:
        _fail(str(error))
    typer.echo(f"Registered {repo.id!r}: {repo.root}")
    typer.echo(f"  collections: {', '.join(repo.collections)}")
    typer.echo(f"  data:        {repo.data_dir}")
    typer.echo(f"  scope:       {repo.scope}")
    typer.echo(f"Index it with `rag index --repo {repo.id}`.")


@repo_app.command("list")
def repo_list() -> None:
    """The registered repositories."""
    try:
        found = _registry(Settings()).all()
    except RepoError as error:
        _fail(str(error))
    if not found:
        typer.echo("No repository is registered (`rag repo add`).")
    for repo in found:
        typer.echo(f"{repo.id}  {repo.root}")
        typer.echo(f"  collections: {', '.join(repo.collections)}")
        typer.echo(f"  data:        {repo.data_dir}")
        typer.echo(f"  scope:       {repo.scope}")


@repo_app.command("coverage")
def repo_coverage(
    repo_id: RepoArgument,
    reason: Annotated[
        str | None,
        typer.Option(
            "--reason",
            help="List the files left out for this reason (translation, ...); with --calls the "
            "calls of this status or reason (ambiguous, no_endpoints, ...).",
        ),
    ] = None,
    files: Annotated[
        bool, typer.Option("--files", help="List every file with its tier or reason.")
    ] = False,
    calls: Annotated[
        bool,
        typer.Option(
            "--calls", help="List every call to an API with the endpoint that answers it."
        ),
    ] = False,
    scan: Annotated[
        bool,
        typer.Option(
            "--scan",
            help="Read the source now instead (free: nothing is indexed, sent or recorded).",
        ),
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
) -> None:
    """How the files of a repository were read, by language, and why others were left out (from
    the last index run).

    adapter: by an adapter that knows the language. basic: cut at the definitions by rules many
    languages share. sections: configuration, SQL, Dockerfiles and other text.

    Where the code calls an API, the report also says how many calls have their endpoint in the
    repository (matched), how many may have it (ambiguous), and why the others have none.
    """
    settings = Settings()
    registry = _registry(settings)
    try:
        repo = registry.get(repo_id)
    except RepoError as error:
        _fail(str(error))
    linked: list[LinkedCall] | None = None
    if scan:
        if not Path(repo.root).is_dir():
            _fail(f"{repo.root} is not a directory")
        try:
            sources = read_sources(settings_for(settings, repo))
        except IndexRefused as error:
            _fail(str(error))
        entries = sources.coverage
        with closing(graph_in_memory(sources.files)) as graph:
            linked = linked_calls(graph)
    else:
        entries = registry.coverage(repo_id)
        with suppress(FileNotFoundError, SchemaVersionError):  # there may be no graph
            with closing(open_graph(settings_for(settings, repo).graph_db_path)) as graph:
                linked = linked_calls(graph)
    if not entries:
        _fail(
            f"nothing is recorded yet; run `rag index --repo {repo_id}`, or look with --scan",
            code=1,
        )
    if calls:
        if linked is None:
            _fail(f"no calls are linked yet; run `rag index --repo {repo_id}`", code=1)
        shown = [c for c in linked if reason is None or reason in (c.status, c.reason)]
        if as_json:
            typer.echo(json.dumps([asdict(call) for call in shown], indent=2))
        for call in shown if not as_json else ():
            typer.echo(_call_line(call))
        return
    if reason is not None or files:
        for entry in entries:
            if reason is None or (entry.reason is not None and entry.reason.value == reason):
                label = entry.reason.value if entry.reason else entry.tier.value
                typer.echo(f"{label:<22}{entry.path}")
        return
    made = coverage_report(entries)
    linking = report_calls(linked) if linked is not None else None
    if as_json:
        about_calls = asdict(linking) if linking is not None else None
        typer.echo(json.dumps({**asdict(made), "calls": about_calls}, indent=2))
        return
    columns = ("files", "adapter", "basic", "sections", "excluded", "chunks", "masked")
    typer.echo(f"{'language':<18}" + "".join(f"{name:>10}" for name in columns))
    for row in made.languages:
        numbers = "".join(f"{getattr(row, name):>10}" for name in columns)
        typer.echo(f"{row.language:<18}{numbers}")
    totals = "".join(f"{made.total(name):>10}" for name in columns)
    typer.echo(f"{'in all':<18}{totals}")
    if made.folders:
        typer.echo(f"({made.folders} folders left out as a whole are not counted above)")
    typer.echo("")
    for label, count in coverage_summary(entries).items():
        typer.echo(f"{label:<32}{count}")
    if linking is not None and linked:
        typer.echo("")
        typer.echo(f"{'calls to an API':<32}{linking.calls}")
        for status in (Status.MATCHED, Status.AMBIGUOUS):
            typer.echo(f"{status.value:<32}{getattr(linking, status.value)}")
        for why, count in linking.reasons.items():
            typer.echo(f"{f'unmatched:{why}':<32}{count}")
        if linking.wrappers or linking.in_tests:
            typer.echo(
                f"(not counted above: {linking.wrappers} whose path is a parameter of the function "
                f"around them, {linking.in_tests} in tests)"
            )


def _call_line(call: LinkedCall) -> str:
    """A call and what answers it, or why nothing does."""
    label = call.status.value + (f":{call.reason.value}" if call.reason is not None else "")
    asked = f"{call.method or '?'} {call.host or ''}{call.url or '?'}"
    answers = [f"{one.method} {one.url} {one.path}:{one.line}" for one in call.endpoints]
    answered = f" -> {' | '.join(answers)}" if answers else ""
    why = call.open if call.reason is Reason.OPEN else call.through
    note = f" ({why})" if why is not None and why is not Through.PATH else ""
    return f"{label:<24}{call.path}:{call.line}  {asked}{answered}{note}"


@repo_app.command("remove")
def repo_remove(
    repo_id: RepoArgument,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation.")] = False,
) -> None:
    """Delete everything made of a repository: its collections, manifests, graph, caches,
    coverage and events. The source folder is not touched; what was spent stays on record."""
    settings = Settings()
    try:
        repo = _registry(settings).get(repo_id)
    except RepoError as error:
        _fail(str(error))
    if not yes:
        typer.confirm(
            f"Remove {repo.id!r} with its index, graph and caches? (the source {repo.root} stays)",
            abort=True,
        )
    client = _open_client(settings)
    try:
        with _job_queue(settings).held(repo_id, {"remove": True}):
            removed = remove_repo(settings, repo_id, client)
    except JobBusy as error:
        _fail(f"{error}; cancel it first (`rag jobs list`, `rag jobs cancel`)")
    except RepoError as error:
        _fail(str(error))
    finally:
        client.close()
    typer.echo(f"Removed {repo.id!r}.")
    typer.echo(f"  collections: {', '.join(removed.collections) or 'none'}")
    typer.echo(f"  files:       {len(removed.files)}")
    typer.echo(f"  events:      {removed.events}")


jobs_app = typer.Typer(no_args_is_help=True, help="The index jobs (queued, running and past).")
app.add_typer(jobs_app, name="jobs")
JobArgument = Annotated[str, typer.Argument(help="Id of the job.")]


def _moment(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%d %H:%M:%S")


def _job_line(job: Job) -> str:
    return (
        f"{job.id}  {job.repo or '-'}  {job.state}  {job.done}/{job.total}  "
        f"attempts {job.attempts}  {_moment(job.created)}"
    )


def _known_job(queue: Queue, job_id: str) -> Job:
    job = queue.get(job_id)
    if job is None:
        _fail(f"there is no job {job_id!r}")
    return job


@jobs_app.command("list")
def jobs_list(
    repo: RepoOption = None,
    limit: Annotated[int, typer.Option("--limit", min=1, help="How many, newest first.")] = 20,
) -> None:
    """The newest jobs first. Times are UTC."""
    for job in _job_queue(Settings()).listed(repo, limit):
        typer.echo(_job_line(job))


@jobs_app.command("show")
def jobs_show(job_id: JobArgument) -> None:
    """One job: how far it is, what it did and why it failed."""
    job = _known_job(_job_queue(Settings()), job_id)
    typer.echo(_job_line(job))
    typer.echo(f"  run by:   {job.runner}{f' ({job.phase})' if job.phase else ''}")
    typer.echo(f"  started:  {_moment(job.started)}")
    typer.echo(f"  finished: {_moment(job.finished)}")
    typer.echo(f"  tokens:   {job.tokens}")
    if job.cancel_requested and job.state == "running":
        typer.echo("  cancel:   asked for; it stops after the group in hand")
    if job.error_code:
        typer.echo(f"  error:    {job.error_code}: {job.error_detail}")
    for name, value in (job.result or {}).items():
        typer.echo(f"  {name}: {value}")


@jobs_app.command("cancel")
def jobs_cancel(job_id: JobArgument) -> None:
    """Cancel a job: at once when it waits; a running one stops after the group in hand."""
    queue = _job_queue(Settings())
    job = _known_job(queue, job_id)
    if job.runner == "cli" and job.state == "running":
        _fail("a command runs this job; stop it where it runs (Ctrl+C)")
    cancelled = queue.cancel(job_id)
    assert cancelled is not None
    typer.echo(_job_line(cancelled))
    if cancelled.state == "running":
        typer.echo("Asked to stop.")


db_app = typer.Typer(no_args_is_help=True, help="The database of events and spending.")
app.add_typer(db_app, name="db")


@db_app.command("upgrade")
def db_upgrade_command() -> None:
    """Make or update the tables, and take in the cost logs of before the database.

    The database is the one of DATABASE_URL (PostgreSQL), else the file DATABASE_PATH (SQLite,
    which needs no upgrade by hand). The old logs (ANSWER_LOG_PATH, JUDGE_LOG_PATH) are read and
    left as they are; only lines the database does not have yet are added.
    """
    settings = Settings()
    try:
        imported = prepare(settings)
    except SQLAlchemyError as error:
        cause = getattr(error, "orig", None) or error
        _fail(f"the database cannot be upgraded ({type(cause).__name__}); check DATABASE_URL")
    typer.echo("The tables are up to date.")
    typer.echo(
        f"Old cost logs: {imported.lines} lines read, {imported.added} added "
        f"(${imported.paid_usd:.4f} paid)."
    )


@app.command("migrate-sparse")
def migrate_sparse(
    source: Annotated[
        str, typer.Option("--source", help="The dense-only collection to copy (sprint 08).")
    ] = "chunks",
    target: Annotated[
        str | None,
        typer.Option("--target", help="The new collection. Defaults to the configured one."),
    ] = None,
    repo: RepoOption = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="The source was made without the test files.")
    ] = False,
    recreate: Annotated[
        bool, typer.Option("--recreate", help="Drop the target first if it exists.")
    ] = False,
    samples: Annotated[
        int, typer.Option("--samples", help="Points compared one by one (all if fewer exist).")
    ] = 500,
    verify_only: Annotated[
        bool, typer.Option("--verify-only", help="Do not copy, only check an existing copy.")
    ] = False,
) -> None:
    """Copy the dense vectors into a dense + sparse collection and check the copy.

    Nothing is embedded and nothing is sent to the embedding service: the dense vectors are read
    from the source collection and the sparse ones are made here from the text of the chunks.
    """
    settings = _repo_settings(repo)
    target_name = target if target is not None else settings.qdrant_collection
    if source == target_name:
        _fail("the source and the target are the same collection")
    if samples < 0:
        _fail("--samples must not be negative")
    root = settings.repo_path
    if not root.is_dir():
        _fail(f"{root} is not a directory")
    files = read_repository(
        root, settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope
    )
    chunks = select_chunks(files, include_tests=not no_tests)
    client = _open_client(settings)
    try:
        old = open_source(client, source)
        new = ChunkStore(client, target_name, old.dim, old.model)
        typer.echo(
            f"{len(chunks)} chunks from {code_files(files)} files; {source!r} -> {target_name!r}"
        )
        if not verify_only:

            def progress(done: int, total: int) -> None:
                typer.echo(f"  {done}/{total} points copied")

            copied = migrate(old, new, chunks, recreate=recreate, on_progress=progress)
            typer.echo(f"Copied {copied} points; the dense vectors were not embedded again.")
        elif not client.collection_exists(target_name):
            _fail(f"there is no collection {target_name!r} to check")
        result = verify_copy(old, new, chunks, samples=samples)
    except (MigrationError, IndexMismatchError) as error:
        _fail(str(error), code=1)
    finally:
        client.close()
    typer.echo(f"Points: source {result.source_points}, target {result.target_points}")
    typer.echo(
        f"Compared {result.sampled} points (payload, dense and sparse vector) and "
        f"{result.searches} nearest-chunk searches; largest dense difference "
        f"{result.max_dense_difference:.2e}"
    )
    if not result.ok:
        for problem in result.problems[:20]:
            typer.echo(f"  PROBLEM: {problem}", err=True)
        _fail(f"the copy is not faithful ({len(result.problems)} problems)", code=1)
    typer.echo("The copy is faithful.")


@app.command("reencode-sparse")
def reencode_sparse_command(
    collection: Annotated[
        str | None,
        typer.Option("--collection", help="The collection. Defaults to the configured one."),
    ] = None,
    repo: RepoOption = None,
    no_tests: Annotated[
        bool, typer.Option("--no-tests", help="The index was made without the test files.")
    ] = False,
) -> None:
    """Make the sparse vectors again, in place, leaving the dense vectors and payloads alone.

    Nothing is embedded and nothing is sent to the embedding service. The collection must be
    exactly the chunks of the repository. Afterwards the command checks that every dense vector
    and payload is unchanged and that every sparse vector is the one its chunk's text gives.
    """
    settings = _repo_settings(repo)
    name = collection if collection is not None else settings.qdrant_collection
    root = settings.repo_path
    if not root.is_dir():
        _fail(f"{root} is not a directory")
    files = read_repository(
        root, settings.max_file_size_bytes, settings.max_chunk_bytes, settings.repo_scope
    )
    chunks = select_chunks(files, include_tests=not no_tests)
    client = _open_client(settings)
    try:
        store = open_source(client, name)

        def progress(done: int, total: int) -> None:
            typer.echo(f"  {done}/{total} sparse vectors made")

        result = reencode_sparse(store, chunks, on_progress=progress)
    except (MigrationError, IndexMismatchError) as error:
        _fail(str(error), code=1)
    finally:
        client.close()
    typer.echo(
        f"Average length: {result.average_length_before:.2f} -> {result.average_length_after:.2f}"
    )
    typer.echo(
        f"{result.points} points; sparse vectors that changed: {result.sparse_changed}; "
        f"dense vectors and payloads {'unchanged' if result.dense_unchanged else 'CHANGED'}"
    )
    if not result.ok:
        for problem in result.problems[:20]:
            typer.echo(f"  PROBLEM: {problem}", err=True)
        _fail(f"the re-encoding is not faithful ({len(result.problems)} problems)", code=1)
    typer.echo("Done; nothing was sent to the embedding service.")


class EvalMode(StrEnum):
    DENSE = "dense"  # the nearest chunks to the embedded question
    SPARSE = "sparse"  # the words of the question against the words of the chunks
    HYBRID = "hybrid"  # the two fused by reciprocal rank fusion


GoldenOption = Annotated[Path, typer.Option("--golden", help="The golden questions (JSON lines).")]
RunsOption = Annotated[
    Path, typer.Option("--runs", help="The folder the evaluation runs are kept in.")
]


@app.command("eval")
def eval_command(
    mode: Annotated[EvalMode, typer.Option("--mode", help="The search to measure.")],
    golden: GoldenOption = Path("eval/golden.jsonl"),
    repo: RepoOption = None,
    runs: RunsOption = Path("reports/eval"),
    no_save: Annotated[
        bool,
        typer.Option("--no-save", help="Print the report and keep nothing."),
    ] = False,
    rerank: RerankOption = None,
    candidates: CandidatesOption = None,
    answers: Annotated[
        bool,
        typer.Option(
            "--answers",
            help="Also answer every question (as `rag ask`) and score the answers with the judge.",
        ),
    ] = False,
    final: Annotated[
        bool, typer.Option("--final", help="With --answers: the final model answers and judges.")
    ] = False,
    judge_model: Annotated[
        str | None, typer.Option("--judge-model", help="With --answers: the judge's model.")
    ] = None,
    judge_repeats: Annotated[
        int, typer.Option("--judge-repeats", min=1, help="Independent scorings by the judge.")
    ] = 1,
    also_judge: Annotated[
        list[str] | None,
        typer.Option("--also-judge", help="Another judge model that scores the same answers once."),
    ] = None,
    only: Annotated[
        str | None, typer.Option("--only", help="Only these question ids, comma separated.")
    ] = None,
    notes: Annotated[
        Path, typer.Option("--notes", help="The key points of the questions (JSON lines).")
    ] = Path("eval/answer_notes.jsonl"),
) -> None:
    """Ask the golden questions of one way of searching the index and measure where answers rank.

    The run (JSON and a markdown report) is kept in reports/eval with the git commit, the settings
    and the mode. A dense run embeds each question once: the vector is kept in a local cache
    (QUERY_CACHE_PATH), so a question is never sent to the embedding service twice and a second
    run gives the same numbers without a request. Nothing is sent in a sparse run. A hybrid run
    fuses the two channels with the RRF_* settings, which the run record keeps. With --rerank
    a hybrid run lets the reranking model reorder the best fused results (the RERANK_*
    settings): its answers are kept in a local cache (RERANK_CACHE_PATH) too, so a second run
    sends nothing.

    With --answers (hybrid search, no reranking) every question is also answered from the context
    of `rag ask` and the answer is scored by the judge (correctness, groundedness, citations),
    next to the signals that need no model; the retrieval and the answer measures are in one
    report. Answers and judgements are cached, so a second run costs nothing; both count against
    the evaluation's spend limits (EVAL_DAILY_LIMIT_USD, EVAL_MONTHLY_LIMIT_USD).
    """
    settings = _repo_settings(repo)
    if answers and (mode is not EvalMode.HYBRID or rerank):
        _fail("--answers measures `rag ask`, which is the hybrid search without reranking")
    if rerank and mode is not EvalMode.HYBRID:
        _fail("--rerank reorders the hybrid search; use --mode hybrid")
    reranking = mode is EvalMode.HYBRID and (settings.rerank_enabled if rerank is None else rerank)
    depth = candidates if candidates is not None else settings.rerank_candidates
    if reranking and depth < DEPTH:
        _fail(f"--candidates ({depth}) must be at least {DEPTH}, the results a run keeps")
    if not golden.is_file():
        _fail(f"{golden} is not a file")
    try:
        questions = load_golden(golden)
    except ValueError as error:
        _fail(str(error))
    if only:
        wanted = [name.strip() for name in only.split(",") if name.strip()]
        unknown = sorted(set(wanted) - {q.id for q in questions})
        if unknown:
            _fail(f"--only names no question of the set: {', '.join(unknown)}")
        questions = [q for q in questions if q.id in wanted]
    key_points: dict[str, AnswerNote] = {}
    if answers:
        try:
            key_points = load_notes(notes)
        except (OSError, ValueError) as error:
            _fail(f"the key points cannot be read: {error}")
        missing = [q.id for q in questions if q.id not in key_points]
        if missing:
            _fail(f"{notes} has no key points for {', '.join(missing)}")
    answer_section: AnswerSection | None = None
    root = settings.repo_path
    cache: QueryCache | None = None
    embedder: CachedQueryEmbedder | None = None
    rerank_cache: RerankCache | None = None
    cached_reranker: CachedReranker | None = None
    client = _open_client(settings)
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` first")
        run_settings: dict[str, str | int | float] = {
            "collection": settings.qdrant_collection,
            "qdrant": "server" if settings.qdrant_url else "local",
        }
        search: Search
        if mode is not EvalMode.SPARSE:
            cache = QueryCache.open(settings.query_cache_path)
            embedder = CachedQueryEmbedder(
                cache,
                settings.voyage_model,
                settings.embedding_dim,
                lambda: _open_embedder(settings),
            )
            dense_store = ChunkStore(
                client, settings.qdrant_collection, embedder.dim, embedder.model
            )
            query_embedder = embedder

            params = FusionParams.from_settings(settings)
            document_of = None
            if reranking:
                rerank_cache = RerankCache.open(settings.rerank_cache_path)
                cached_reranker = CachedReranker(
                    rerank_cache, settings.rerank_model, lambda: _open_reranker(settings)
                )
                document_of = document_reader(
                    DocumentMode(settings.rerank_document), root, settings
                )
            reranker_in_use = cached_reranker

            def search(question: str) -> Sequence[Hit]:
                vector = query_embedder.embed_query(question)
                if mode is EvalMode.DENSE:
                    return dense_store.search(vector, limit=DEPTH)
                limit = depth if reranker_in_use is not None else DEPTH
                fused = hybrid_search(dense_store, vector, question, limit=limit, params=params)
                hits = [item.hit for item in fused]
                if reranker_in_use is None or document_of is None:
                    return hits
                ranked, _ = rerank_hits(reranker_in_use, question, hits, document_of, DEPTH)
                return [item.hit for item in ranked]

            if mode is EvalMode.HYBRID:
                run_settings["sparse_average_length"] = dense_store.encoder.average_length
                run_settings.update(
                    {
                        "rrf_k": params.k,
                        "rrf_dense_weight": params.dense_weight,
                        "rrf_sparse_weight": params.sparse_weight,
                        "rrf_test_weight": params.test_weight,
                        "rrf_depth": params.depth,
                    }
                )
            if reranking:
                run_settings.update(
                    {
                        "rerank_model": settings.rerank_model,
                        "rerank_candidates": depth,
                        "rerank_document": settings.rerank_document,
                    }
                )
            run_settings["embedding_model"] = embedder.model
            run_settings["embedding_dim"] = embedder.dim
            run_settings["points"] = dense_store.count()
        else:
            sparse_store = ChunkStore.reader(client, settings.qdrant_collection)

            def search(question: str) -> Sequence[Hit]:
                return sparse_store.search_sparse(question, limit=DEPTH)

            run_settings["points"] = sparse_store.count()
            run_settings["sparse_average_length"] = sparse_store.encoder.average_length

        def progress(number: int, total: int) -> None:
            typer.echo(f"  question {number}/{total}", err=True)

        results = evaluate(questions, search, on_question=progress)
        if answers:
            context = ContextParams.from_settings(settings)
            fusion = FusionParams.from_settings(settings)
            answer_section = _evaluate_answers(
                settings,
                questions,
                key_points,
                lambda graph: (
                    lambda question: retrieve_pack(
                        dense_store, query_embedder, graph, question, context, fusion
                    )
                ),
                context,
                final=final,
                judge_model=judge_model,
                judge_repeats=judge_repeats,
                also_judge=also_judge or [],
            )
    except IndexMismatchError as error:
        _fail(str(error))
    except (EmbeddingError, RerankError) as error:
        _fail(str(error), code=1)
    finally:
        client.close()
        if cache is not None:
            cache.close()
        if rerank_cache is not None:
            rerank_cache.close()
    if cached_reranker is not None:
        run_settings.update(rerank_run_settings(cached_reranker))
    query_cache = None
    if embedder is not None:
        query_cache = {
            "queries": len(questions),
            "cached": embedder.cached,
            "sent": embedder.sent,
            "tokens": embedder.stats.tokens,
        }
    run = new_run(
        results,
        mode=f"{mode.value}-rerank" if reranking else mode.value,
        repository=repository_revision(root),
        golden=golden,
        settings=run_settings,
        query_cache=query_cache,
        project_root=Path.cwd(),
    )
    if answer_section is not None:
        run = replace(run, answers=answer_section)
    if no_save:
        typer.echo(render_run(run), nl=False)
        return
    json_path, report_path = save_run(with_free_id(run, runs), runs)
    typer.echo(f"Run {json_path.stem}: {len(questions)} questions, {run.mode}")
    for label, value in measure_rows(run.metrics):
        typer.echo(f"  {label:<14}{value}")
    if query_cache is not None:
        typer.echo(
            f"  query vectors: {query_cache['cached']} from the cache, {query_cache['sent']} "
            f"sent ({query_cache['tokens']} tokens)"
        )
    if cached_reranker is not None:
        typer.echo(
            f"  rerank calls: {cached_reranker.cached} from the cache, {cached_reranker.sent} "
            f"sent ({cached_reranker.stats.tokens} tokens)"
        )
    if answer_section is not None:
        for line in _answer_lines(answer_section):
            typer.echo(line)
    typer.echo(f"Saved {json_path.as_posix()} and {report_path.as_posix()}")


def _answer_lines(section: AnswerSection) -> list[str]:
    lines = [f"  answers by {section.model}, judged by {', '.join(section.judges)}"]
    for criterion, value in means(section).items():
        lines.append(f"  {criterion:<14}{'n/a' if value is None else f'{value:.2f}'} / 5")
    lines.append(
        f"  spent: ${section.paid_usd:.4f} (answers ${section.paid_for_answers_usd:.4f}, "
        f"judging ${section.paid_for_judging_usd:.4f})"
    )
    return lines


def _evaluate_answers(
    settings: Settings,
    questions: Sequence[GoldenQuestion],
    key_points: dict[str, AnswerNote],
    make_pack_for: Callable[[sqlite3.Connection], PackFor],
    chosen: ContextParams,
    *,
    final: bool,
    judge_model: str | None,
    judge_repeats: int,
    also_judge: Sequence[str],
) -> AnswerSection:
    """Answer and judge the questions; the caches and logs of `rag ask` are the same."""
    if not settings.graph_db_path.is_file():
        _fail(f"there is no graph at {settings.graph_db_path.as_posix()}; run `rag index` first")
    model = settings.answer_final_model if final else settings.answer_model
    params = AnswerParams(settings.answer_max_tokens, settings.answer_effort)
    try:
        generator = make_generator(settings, model)
        specs = [JudgeSpec(make_generator(settings, judge_model or model), judge_repeats)]
        specs += [JudgeSpec(make_generator(settings, name)) for name in also_judge]
    except MissingSettingError as error:
        _fail(str(error))
    graph = open_graph(settings.graph_db_path)
    answer_cache = AnswerCache.open(settings.answer_cache_path)
    judge_cache = AnswerCache.open(settings.judge_cache_path)
    guard = eval_guard(settings)
    ledger = Ledger.from_settings(settings)
    tools = Tools(
        answer_cache,
        ledger.log("eval", event="answer"),
        judge_cache,
        ledger.log("eval", event="judge"),
        guard,
        settings.project_name,
    )

    pack_for = make_pack_for(graph)

    def progress(number: int, total: int) -> None:
        typer.echo(
            f"  answer {number}/{total} (eval today ${guard.spent().today_usd:.4f})", err=True
        )

    try:
        records = evaluate_answers(
            questions, key_points, pack_for, generator, params, specs, tools, progress
        )
    except GenerationError as error:
        _fail(f"{error}\nWhat was done is cached; run the command again to go on.", code=1)
    finally:
        graph.close()
        answer_cache.close()
        judge_cache.close()
    return AnswerSection(
        model=model,
        judges=tuple(spec.generator.model for spec in specs),
        repeats=judge_repeats,
        settings={
            "context_seeds": chosen.expand.seeds,
            "context_per_result": chosen.expand.per_result,
            "context_budget": chosen.budget,
            "context_fill": chosen.expand.fill_to,
            "answer_max_tokens": params.max_tokens,
            "answer_effort": params.effort,
            "prompt_version": PROMPT_VERSION,
            "judge_version": JUDGE_VERSION,
        },
        records=tuple(records),
    )


@app.command("eval-context")
def eval_context(
    golden: GoldenOption = Path("eval/golden.jsonl"),
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the report to this file instead of printing."),
    ] = None,
    seeds: Annotated[int | None, typer.Option("--seeds", help="Results per context.")] = None,
    per_result: Annotated[
        int | None, typer.Option("--per-result", help="Chunks the graph adds per result.")
    ] = None,
    budget: Annotated[int | None, typer.Option("--budget", help="Token budget.")] = None,
    no_grids: Annotated[
        bool, typer.Option("--no-grids", help="Leave out the tables of other settings.")
    ] = False,
    repo: RepoOption = None,
) -> None:
    """Measure how much of the answer the context holds, with and without the graph.

    The first hybrid search results of every golden question (the query vectors come from the
    cache) are put in a context, once alone and once with what the symbol graph adds, and the
    share of the expected files that have a block in it is measured: context recall. The budget is
    not filled with further results here, so what the graph adds can be told apart. The report
    also lists the questions the graph helped, those it only added noise to, and the files that
    are still missing.
    """
    settings = _repo_settings(repo)
    if not golden.is_file():
        _fail(f"{golden} is not a file")
    try:
        questions = load_golden(golden)
        chosen = ContextParams(
            expand=ExpandParams(
                seeds=seeds if seeds is not None else settings.context_seed_results,
                per_result=per_result
                if per_result is not None
                else settings.context_expand_per_result,
                links=settings.context_links,
            ),
            budget=budget if budget is not None else settings.context_token_budget,
        )
    except ValueError as error:
        _fail(str(error))
    if chosen.expand.seeds < 1:
        _fail("--seeds must be at least 1")
    if not settings.graph_db_path.is_file():
        _fail(f"there is no graph at {settings.graph_db_path.as_posix()}; run `rag index` first")
    cache = QueryCache.open(settings.query_cache_path)
    embedder = CachedQueryEmbedder(
        cache, settings.voyage_model, settings.embedding_dim, lambda: _open_embedder(settings)
    )
    client = _open_client(settings)
    graph = open_graph(settings.graph_db_path)
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` first")
        store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
        params = FusionParams.from_settings(settings)
        depth = max(50, chosen.expand.seeds, *SEEDS_GRID)
        results = {}
        for number, question in enumerate(questions, start=1):
            found = hybrid_search(
                store,
                embedder.embed_query(question.question),
                question.question,
                limit=depth,
                params=params,
            )
            results[question.id] = [item.hit for item in found]
            typer.echo(f"  question {number}/{len(questions)}", err=True)
        report = context_report(questions, results, graph, store, chosen, with_grids=not no_grids)
    except EmbeddingError as error:
        _fail(str(error), code=1)
    except IndexMismatchError as error:
        _fail(str(error))
    finally:
        graph.close()
        client.close()
        cache.close()
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}")


@app.command("eval-sweep")
def eval_sweep(
    golden: GoldenOption = Path("eval/golden.jsonl"),
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the report to this file instead of printing."),
    ] = None,
    depth: Annotated[
        int, typer.Option("--depth", help="Results asked of each channel before fusing.")
    ] = 50,
    repo: RepoOption = None,
) -> None:
    """Try a grid of fusion settings (k, sparse weight, test weight) on the golden questions.

    The candidates of each channel are fetched once; the query vectors come from the cache, so
    after one `rag eval --mode dense` the sweep sends nothing. Prints how each setting does, the
    shape of every axis and whether the best setting of one half of the questions also does well
    on the other.
    """
    settings = _repo_settings(repo)
    if not golden.is_file():
        _fail(f"{golden} is not a file")
    try:
        questions = load_golden(golden)
    except ValueError as error:
        _fail(str(error))
    cache = QueryCache.open(settings.query_cache_path)
    embedder = CachedQueryEmbedder(
        cache, settings.voyage_model, settings.embedding_dim, lambda: _open_embedder(settings)
    )
    client = _open_client(settings)
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` first")
        store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)

        def progress(number: int, total: int) -> None:
            typer.echo(f"  question {number}/{total}", err=True)

        candidates = collect(
            questions,
            lambda text, limit: store.search(embedder.embed_query(text), limit=limit),
            lambda text, limit: store.search_sparse(text, limit=limit),
            depth=depth,
            on_question=progress,
        )
    except IndexMismatchError as error:
        _fail(str(error))
    except EmbeddingError as error:
        _fail(str(error), code=1)
    finally:
        client.close()
        cache.close()
    axes = Axes(depth=depth)

    def first_half(question: GoldenQuestion) -> bool:
        return int(question.id[1:]) <= len(questions) // 2

    scored = sweep(candidates, axes, first_half)
    references = {
        "dense only": measure_outcomes(
            outcomes_of(candidates, FusionParams(sparse_weight=0.0, depth=depth))
        ),
        "sparse only": measure_outcomes(
            outcomes_of(candidates, FusionParams(dense_weight=0.0, depth=depth))
        ),
        "RRF k=60, equal weights": measure_outcomes(
            outcomes_of(candidates, FusionParams(depth=depth))
        ),
    }
    report = render_sweep(
        candidates,
        scored,
        axes,
        references,
        first_label=f"{questions[0].id}-{questions[len(questions) // 2 - 1].id}",
        second_label=f"{questions[len(questions) // 2].id}-{questions[-1].id}",
    )
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}: {len(scored)} settings on {len(questions)} questions")


@app.command("eval-compare")
def eval_compare(
    a: Annotated[
        str, typer.Argument(help="Run A: a file, a name in --runs, or the start of an id.")
    ],
    b: Annotated[str, typer.Argument(help="Run B, the same way.")],
    runs: RunsOption = Path("reports/eval"),
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Write the comparison to this file instead of printing."
        ),
    ] = None,
) -> None:
    """Compare two saved runs: which questions B won and lost against A."""
    try:
        run_a = load_run(find_run(a, runs))
        run_b = load_run(find_run(b, runs))
    except RunError as error:
        _fail(str(error))
    comparison = compare_runs(run_a, run_b)
    report = render_comparison(comparison)
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    won, lost = len(comparison.with_status("won")), len(comparison.with_status("lost"))
    typer.echo(
        f"Wrote {output.as_posix()}: B won {won} and lost {lost} of {len(comparison.changes)}"
    )


@app.command("eval-judge")
def eval_judge(
    names: Annotated[
        list[str],
        typer.Argument(
            help="Saved runs made with --answers: a file, a name or the start of an id."
        ),
    ],
    runs: RunsOption = Path("reports/eval"),
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the report to this file instead of printing."),
    ] = None,
) -> None:
    """How far the judge can be trusted: its consistency, the agreement of two judges, and its
    scores against the signals that need no model (key points, citation check, context)."""
    sections = []
    try:
        for name in names:
            run = load_run(find_run(name, runs))
            if run.answers is None:
                _fail(f"{name} was not made with --answers")
            sections.append((f"Run {run.run_id}", run.answers))
    except RunError as error:
        _fail(str(error))
    report = render_reliability_report(sections)
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}")


def _bring_fixed_index(
    settings: Settings, client: QdrantClient, root: Path, max_tokens: int
) -> None:
    """Build or update the index of the fixed-size chunks (`settings` point at its folder).

    Nothing is sent when it already holds the chunks of the repository.
    """
    files = [
        SourceFile(
            found.path,
            (root / found.path).read_bytes(),
            found.is_test,
            FileReading(
                path=found.path,
                adapter="fixed-size",
                chunks=fixed_chunks((root / found.path).read_bytes(), found.path),
            ),
        )
        for found in scan(root, settings.max_file_size_bytes).included
    ]
    chunks = select_chunks(files)
    store = None
    if client.collection_exists(settings.qdrant_collection):
        store = ChunkStore(
            client, settings.qdrant_collection, settings.embedding_dim, settings.voyage_model
        )
    plan = plan_dry_run(settings, files, chunks, store, recreate=False).plan
    if store is not None and not (plan.embed or plan.stale or plan.moved):
        return
    if plan.estimated_tokens > max_tokens:
        _fail(
            f"indexing the fixed-size chunks would embed about {plan.estimated_tokens} tokens, "
            f"more than --max-embed-tokens ({max_tokens})"
        )
    typer.echo(
        f"Indexing {len(plan.embed)} of {len(chunks)} fixed-size chunks "
        f"(about {plan.estimated_tokens} tokens) into {settings.qdrant_collection}",
        err=True,
    )
    embedder = _open_embedder(settings)

    def progress(done: int, total: int) -> None:
        typer.echo(f"  chunk {done}/{total}", err=True)

    outcome = run_index(
        settings,
        embedder,
        client,
        files,
        chunks,
        root,
        with_graph=False,
        max_tokens=max_tokens,
        on_progress=progress,
    )
    typer.echo(f"  indexed: {outcome.result.tokens} tokens sent", err=True)


@app.command("ablation")
def ablation_command(
    configs: Annotated[
        str | None,
        typer.Option(
            "--configs",
            help=f"Only these configurations, comma separated ({', '.join(CONFIG_KEYS)}).",
        ),
    ] = None,
    golden: GoldenOption = Path("eval/golden.jsonl"),
    notes: Annotated[
        Path, typer.Option("--notes", help="The key points of the questions (JSON lines).")
    ] = Path("eval/answer_notes.jsonl"),
    repo: RepoOption = None,
    runs: Annotated[
        Path, typer.Option("--runs", help="The folder a run per configuration is written to.")
    ] = Path("reports/eval/ablation"),
    output: Annotated[Path, typer.Option("--output", "-o", help="The report.")] = Path(
        "reports/ablation.md"
    ),
    commentary: Annotated[
        Path,
        typer.Option("--commentary", help="Findings written by hand, added to the report."),
    ] = Path("eval/ablation_commentary.md"),
    max_embed_tokens: Annotated[
        int,
        typer.Option(
            "--max-embed-tokens",
            min=0,
            help="The most the index of the fixed-size chunks may embed.",
        ),
    ] = 1_000_000,
) -> None:
    """Compare the configurations of the ablation on the golden questions.

    Fixed-size chunks against AST chunks, dense against hybrid search, with and without the graph
    and the reranker: every configuration gets the retrieval measures, the context measures and
    answers scored by the judge (both `ANSWER_MODEL`). The fixed-size chunks have an index of
    their own (ABLATION_QDRANT_PATH), built on the first run; the main index is only read. Query
    vectors, rerank calls, answers and judgements are cached, so a second run sends nothing and
    writes the same report. The evaluation's spend limits (EVAL_*_LIMIT_USD) hold for the answers.
    """
    settings = _repo_settings(repo)
    try:
        chosen = chosen_configs(configs)
    except ValueError as error:
        _fail(str(error))
    measured, embedder, cached_reranker = _measure_configs(
        settings, chosen, golden, notes, max_embed_tokens=max_embed_tokens
    )
    _save_runs(measured, runs)
    text = commentary.read_text(encoding="utf-8") if commentary.is_file() else None
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_ablation(measured, text), encoding="utf-8", newline="\n")
    _measured_summary(measured, embedder, cached_reranker, output, runs)


@app.command("heldout")
def heldout_command(
    golden: Annotated[
        Path, typer.Option("--questions", help="The held-out questions (JSON lines).")
    ] = Path("eval/heldout.jsonl"),
    notes: Annotated[
        Path, typer.Option("--notes", help="The key points of the questions (JSON lines).")
    ] = Path("eval/heldout_notes.jsonl"),
    repo: RepoOption = None,
    runs: Annotated[
        Path, typer.Option("--runs", help="The folder a run per configuration is written to.")
    ] = Path("reports/eval/heldout"),
    output: Annotated[Path, typer.Option("--output", "-o", help="The report.")] = Path(
        "reports/heldout.md"
    ),
    commentary: Annotated[
        Path,
        typer.Option("--commentary", help="Findings written by hand, added to the report."),
    ] = Path("eval/heldout_commentary.md"),
    judge_repeats: Annotated[
        int, typer.Option("--judge-repeats", min=1, help="Independent scorings by the judge.")
    ] = 2,
) -> None:
    """Measure the candidate defaults on the held-out questions and apply the rule to them.

    Four configurations: the default, the context budget filled, the reranker, and both. The
    rule that chooses between them was written before the measurement (`coderag.eval.heldout`).
    The held-out questions are never used to choose a setting by looking: see eval/README.md.
    Answers, judgements, query vectors and rerank calls are cached, so a second run sends nothing
    and writes the same report.
    """
    settings = _repo_settings(repo)
    measured, embedder, cached_reranker = _measure_configs(
        settings, HELDOUT_CONFIGS, golden, notes, judge_repeats=judge_repeats
    )
    if cached_reranker is not None:
        # The numbers of one call, the same on a cached run; the counts of this run are not.
        costs = {
            name: value
            for name, value in rerank_run_settings(cached_reranker).items()
            if name.startswith(("rerank_latency", "rerank_call_tokens_mean"))
        }
        measured = [
            Measured(item.config, replace(item.run, settings={**item.run.settings, **costs}))
            if item.config.rerank
            else item
            for item in measured
        ]
    _save_runs(measured, runs)
    text = commentary.read_text(encoding="utf-8") if commentary.is_file() else None
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_heldout(measured, text), encoding="utf-8", newline="\n")
    _measured_summary(measured, embedder, cached_reranker, output, runs)
    decision = decide({m.config.key: scores_of(m.run, "correctness") for m in measured})
    typer.echo(f"  chosen by the rule: {decision.chosen}")


def _measure_configs(
    settings: Settings,
    chosen: Sequence[AblationConfig],
    golden: Path,
    notes: Path,
    *,
    max_embed_tokens: int = 0,
    judge_repeats: int = 1,
) -> tuple[list[Measured], CachedQueryEmbedder, CachedReranker | None]:
    """Every configuration measured on the questions of a file, and what was asked for it."""
    try:
        questions = load_golden(golden)
        key_points = load_notes(notes)
    except (OSError, ValueError) as error:
        _fail(str(error))
    missing = [q.id for q in questions if q.id not in key_points]
    if missing:
        _fail(f"{notes} has no key points for {', '.join(missing)}")
    if not settings.graph_db_path.is_file():
        _fail(f"there is no graph at {settings.graph_db_path.as_posix()}; run `rag index` first")
    root = settings.repo_path
    fixed = settings.model_copy(
        update={
            "qdrant_path": settings.ablation_qdrant_path,
            "qdrant_collection": settings.ablation_collection,
            "manifest_path": settings.ablation_manifest_path,
        }
    )
    base = ContextParams.from_settings(settings)
    fusion = FusionParams.from_settings(settings)
    measured: list[Measured] = []
    cache = QueryCache.open(settings.query_cache_path)
    embedder = CachedQueryEmbedder(
        cache, settings.voyage_model, settings.embedding_dim, lambda: _open_embedder(settings)
    )
    client = _open_client(settings)
    fixed_client: QdrantClient | None = None
    rerank_cache: RerankCache | None = None
    cached_reranker: CachedReranker | None = None
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` first")
        stores = {
            "ast": ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
        }
        if any(config.chunks == "fixed" for config in chosen):
            fixed_client = _open_client(fixed)
            _bring_fixed_index(fixed, fixed_client, root, max_embed_tokens)
            stores["fixed"] = ChunkStore(
                fixed_client, fixed.qdrant_collection, embedder.dim, embedder.model
            )
        reranking = None
        if any(config.rerank for config in chosen):
            rerank_cache = RerankCache.open(settings.rerank_cache_path)
            cached_reranker = CachedReranker(
                rerank_cache, settings.rerank_model, lambda: _open_reranker(settings)
            )
            reranking = Reranking(
                cached_reranker,
                document_reader(DocumentMode(settings.rerank_document), root, settings),
                settings.rerank_candidates,
            )
        for config in chosen:
            typer.echo(f"Configuration {config.key}: {config.name}", err=True)
            run = _ablation_run(
                settings,
                config,
                stores[config.chunks],
                embedder,
                fusion,
                base,
                reranking,
                questions,
                key_points,
                golden,
                root,
                judge_repeats,
            )
            measured.append(Measured(config, run))
    except (IndexMismatchError, ManifestError) as error:
        _fail(str(error))
    except (EmbeddingError, RerankError) as error:
        _fail(str(error), code=1)
    finally:
        client.close()
        if fixed_client is not None:
            fixed_client.close()
        cache.close()
        if rerank_cache is not None:
            rerank_cache.close()
    return measured, embedder, cached_reranker


def _save_runs(measured: Sequence[Measured], runs: Path) -> None:
    """Written only when all are measured, so a run record never sees a tree the command itself
    has changed, and a run that stops half way leaves the records of the last one."""
    runs.mkdir(parents=True, exist_ok=True)
    for item in measured:
        path = runs / f"{item.config.key}.json"
        path.write_text(to_json(item.run), encoding="utf-8", newline="\n")


def _measured_summary(
    measured: Sequence[Measured],
    embedder: CachedQueryEmbedder,
    cached_reranker: CachedReranker | None,
    output: Path,
    runs: Path,
) -> None:
    paid = sum(m.run.answers.paid_usd for m in measured if m.run.answers is not None)
    typer.echo(f"Wrote {output.as_posix()}; runs in {runs.as_posix()}")
    typer.echo(f"  query vectors sent: {embedder.sent} ({embedder.stats.tokens} tokens)")
    if cached_reranker is not None:
        typer.echo(
            f"  rerank calls: {cached_reranker.cached} from the cache, {cached_reranker.sent} "
            f"sent ({cached_reranker.stats.tokens} tokens)"
        )
    typer.echo(f"  paid for answers and judging: ${paid:.4f}")


def _ablation_run(
    settings: Settings,
    config: AblationConfig,
    store: ChunkStore,
    embedder: Embedder,
    fusion: FusionParams,
    base: ContextParams,
    reranking: Reranking | None,
    questions: Sequence[GoldenQuestion],
    key_points: dict[str, AnswerNote],
    golden: Path,
    root: Path,
    judge_repeats: int = 1,
) -> EvalRun:
    """One configuration measured: its search, its contexts, its answers."""
    search = ranked_search(config, store, embedder, fusion, reranking)
    params = context_params(config, base)
    results = evaluate(questions, lambda question: search(question, DEPTH))
    section = _evaluate_answers(
        settings,
        questions,
        key_points,
        lambda graph: pack_maker(search, store, graph, params),
        params,
        final=False,
        judge_model=None,
        judge_repeats=judge_repeats,
        also_judge=[],
    )
    run_settings: dict[str, str | int | float] = {
        "configuration": config.name,
        "collection": store.collection,
        "points": store.count(),
        "search": config.mode,
        "graph": int(config.graph),
        "rerank": int(config.rerank),
        "embedding_model": embedder.model,
        "embedding_dim": embedder.dim,
    }
    if config.chunks == "fixed":
        run_settings["fixed_chunk_tokens"] = FIXED_CHUNK_TOKENS
    if config.mode == "hybrid":
        run_settings.update(
            {
                "rrf_k": fusion.k,
                "rrf_dense_weight": fusion.dense_weight,
                "rrf_sparse_weight": fusion.sparse_weight,
                "rrf_test_weight": fusion.test_weight,
                "rrf_depth": fusion.depth,
            }
        )
    if config.rerank and reranking is not None:
        run_settings["rerank_model"] = settings.rerank_model
        run_settings["rerank_candidates"] = reranking.candidates
        run_settings["rerank_document"] = settings.rerank_document
    run = new_run(
        results,
        mode=f"ablation-{config.key}",
        repository=repository_revision(root),
        golden=golden,
        settings=run_settings,
        query_cache=None,
        project_root=Path.cwd(),
    )
    return replace(run, answers=section)


@app.command("compare-queries")
def compare_queries(
    queries: Annotated[Path, typer.Option("--queries", help="The queries, one per line.")] = Path(
        "eval/identifier_queries.txt"
    ),
    limit: Annotated[int, typer.Option("--limit", "-n", help="Results per channel.")] = 5,
    with_dense: Annotated[
        bool,
        typer.Option(
            "--with-dense",
            help="Also ask the dense index (embeds the queries: one request to the service).",
        ),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Write the comparison to this file instead of printing it."
        ),
    ] = None,
    repo: RepoOption = None,
) -> None:
    """Show the first results of the dense and the sparse search for each query, side by side.

    Without --with-dense only the sparse column is filled in and no request is made.
    """
    if not queries.is_file():
        _fail(f"{queries} is not a file")
    if limit < 1:
        _fail("--limit must be at least 1")
    texts = read_queries(queries.read_text(encoding="utf-8"))
    if not texts:
        _fail(f"{queries} has no queries")
    settings = _repo_settings(repo)
    embedder = _open_embedder(settings) if with_dense else None
    client = _open_client(settings)
    try:
        if not client.collection_exists(settings.qdrant_collection):
            _fail("there is no index yet; run `rag index` or `rag migrate-sparse` first")
        store = ChunkStore.reader(client, settings.qdrant_collection)
        sparse = [store.search_sparse(text, limit=limit) for text in texts]
        dense = None
        if embedder is not None:
            store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
            dense = [store.search(embedder.embed_query(text), limit=limit) for text in texts]
    except IndexMismatchError as error:
        _fail(str(error))
    except EmbeddingError as error:
        _fail(str(error), code=1)
    finally:
        client.close()
    report = render_side_by_side(texts, sparse, dense, limit=limit)
    if output is None:
        typer.echo(report, nl=False)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {output.as_posix()}: {len(texts)} queries")
