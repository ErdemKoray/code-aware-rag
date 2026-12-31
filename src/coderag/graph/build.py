"""Build the symbol graph of a repository from what its adapters read (decisions D2 to D12).

Nothing here knows a language. The adapters say what is defined in each file and what its names lead
to (`coderag.adapters`); this module gives the records their rows. The one trace of a framework is
the `depends` table of schema 1, which holds FastAPI's bindings only (`_DEPENDS_KIND`).
"""

import hashlib
import json
import sqlite3
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag import linking, redact
from coderag.adapters.contract import FileReading, ReadOptions
from coderag.adapters.records import (
    ApiCall,
    Binding,
    DataAccess,
    Endpoint,
    Fact,
    Import,
    Mount,
    Proxy,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
    UiRoute,
    UiUnit,
    final_calls,
    final_endpoints,
)
from coderag.adapters.registry import (
    BY_NAME,
    CONFIG,
    adapter_for,
    config_reading,
    is_config,
    link_all,
    link_by_name,
    reader_for,
)
from coderag.adapters.versions import Reader, reader_of
from coderag.chunking.model import Chunk
from coderag.coverage import FileCoverage, Scope, Tier, cover
from coderag.graph.schema import create
from coderag.scan import is_test_path, scan

# The `depends` table of schema 1 holds the bindings of FastAPI: mechanism -> its kind. Bindings of
# another mechanism get a table of their own with the first adapter that finds them.
_DEPENDS_KIND = {"fastapi.Depends": "Depends", "fastapi.Security": "Security"}
_IN_SCHEMA_1 = "fastapi"  # its routes, as they are written, are in `routes`
# Of these tables nothing is said when they are empty.
_MAY_BE_EMPTY = (
    "api_calls",
    "proxies",
    "ui_units",
    "ui_routes",
    "endpoints",
    "bindings",
    "data_access",
    "api_links",
)


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file of the repository as the graph is built from it. One that `is_config` holds no code:
    the names in the code cannot be resolved without it."""

    path: str  # relative to the repository root, "/" separated
    source: bytes
    is_test: bool
    reading: FileReading
    reader: Reader = Reader("", "")  # what read it, in which version
    # Of the file as it is on the disk; `source` is what was read, without its secrets.
    sha256: str = ""
    masked: int = 0  # how many secrets were taken out

    def __post_init__(self) -> None:
        if not self.sha256:
            object.__setattr__(self, "sha256", hashlib.sha256(self.source).hexdigest())

    @property
    def chunks(self) -> tuple[Chunk, ...]:
        return self.reading.chunks

    @property
    def is_config(self) -> bool:
        return self.reading.adapter == CONFIG


def repository_revision(root: Path) -> str:
    """What a graph is built from: the folder name and, for a git clone, its commit."""
    name = root.resolve().name  # "." has no name of its own
    if not (root / ".git").exists():
        return name
    try:
        done = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return name
    return f"{name}@{done.stdout.strip()}" if done.returncode == 0 else name


def read_masked(
    root: Path, paths: Iterable[str], max_chunk_bytes: int
) -> dict[str, SourceFile | None]:
    """Read files of the scope `all`, whatever they are, without the secrets in them. None for a
    file with a secret that could not be taken out: nothing may be made of it."""
    options = ReadOptions(max_chunk_bytes, root)
    files: dict[str, SourceFile | None] = {}
    for path in paths:
        source = (root / path).read_bytes()
        masked = redact.mask(source, path)
        if not masked.safe:
            files[path] = None
            continue
        _, reader = reader_for(path)
        files[path] = SourceFile(
            path,
            masked.source,
            is_test_path(path),
            reader.read(masked.source, path, options),
            reader_of(reader, max_chunk_bytes, masked=True),
            hashlib.sha256(source).hexdigest(),
            masked.count,
        )
    return files


def read_configs(root: Path, entries: Iterable[FileCoverage]) -> list[SourceFile]:
    """The configuration files the adapters need to link (`package.json`, `tsconfig.json`), of those
    that are read at all, without the secrets in them."""
    files = []
    for entry in entries:
        if entry.tier is Tier.EXCLUDED or not is_config(entry.path):
            continue
        source = (root / entry.path).read_bytes()
        masked = redact.mask(source, entry.path)
        if masked.safe:
            reading = config_reading(entry.path, masked.source)
            sha256 = hashlib.sha256(source).hexdigest()
            files.append(SourceFile(entry.path, masked.source, False, reading, sha256=sha256))
    return files


def read_repository(
    root: Path, max_file_size_bytes: int, max_chunk_bytes: int, scope: Scope = "adapters"
) -> list[SourceFile]:
    """Scan the repository at root and read its code: the input of build_graph."""
    if scope == "all":
        entries = cover(root, max_file_size_bytes, scope)
        code = [entry.path for entry in entries if entry.tier in (Tier.CODE, Tier.BASIC)]
        read = [file for file in read_masked(root, code, max_chunk_bytes).values() if file]
        return read + read_configs(root, entries)
    options = ReadOptions(max_chunk_bytes, root)
    files = []
    for found in scan(root, max_file_size_bytes).included:
        adapter = adapter_for(found.path)
        assert adapter is not None  # the scanner takes only files of a known language
        source = (root / found.path).read_bytes()
        reading = adapter.read(source, found.path, options)
        reader = reader_of(adapter, max_chunk_bytes)
        files.append(SourceFile(found.path, source, found.is_test, reading, reader))
    return files


class GraphBuilder:
    """Fills a new graph database with the symbols and edges of a list of files."""

    def __init__(self, connection: sqlite3.Connection, files: Sequence[SourceFile]) -> None:
        self.db = connection
        self.files = sorted((f for f in files if not f.is_config), key=lambda file: file.path)
        self.configs = sorted((f for f in files if f.is_config), key=lambda file: file.path)
        self._file_rows: dict[str, int] = {}  # path -> row
        self._symbols: dict[str, Symbol] = {}
        self._symbol_rows: dict[str, int] = {}  # symbol id -> row

    def build(self) -> None:
        readings = [file.reading for file in (*self.files, *self.configs)]
        links = link_all(readings)
        self.add_files()
        for file in self.configs:
            self._insert("config_files", {"path": file.path, "sha256": file.sha256})
        self.add_symbols()
        self.add_imports(links.imports)
        self.add_inherits(links.references)
        self.add_calls(links.references)
        self.add_routes(links.facts)
        self.add_depends(links.facts)
        self.add_held()
        self.add_calls(link_by_name(readings).references, "name_calls")
        self.add_api_calls(links.facts)
        self.add_ui(links.facts)
        self.add_facts(links.facts)
        self.add_links(links.facts)

    def _insert(self, table: str, values: dict[str, object], *, ignore: bool = False) -> int:
        """A new row; with `ignore` none, and 0, when it is there already."""
        cursor = self.db.execute(
            f"INSERT {'OR IGNORE ' if ignore else ''}INTO {table} ({', '.join(values)})"
            f" VALUES ({', '.join('?' for _ in values)})",
            tuple(values.values()),
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid if cursor.rowcount else 0

    def _ends(self, ref: Ref | None) -> dict[str, object]:
        """Where a name leads, as the tables of edges keep it."""
        if ref is None:
            return {"resolution": "none", "target_id": None, "external": None}
        target = self._symbol_rows[ref.target] if ref.target is not None else None
        return {"resolution": ref.resolution, "target_id": target, "external": ref.external}

    # --- files and symbols ------------------------------------------------------------------------

    def add_files(self) -> None:
        for file in self.files:
            self._file_rows[file.path] = self._insert(
                "files",
                {
                    "path": file.path,
                    "module": file.reading.module,
                    "is_test": int(file.is_test),
                    "size_bytes": len(file.source),
                    "line_count": file.source.count(b"\n") + 1,
                    "sha256": file.sha256,
                    "has_error": int(file.reading.has_error),
                },
            )
            self._insert(
                "readers",
                {
                    "file_id": self._file_rows[file.path],
                    "reader": file.reader.name,
                    "version": file.reader.version,
                },
            )

    def add_symbols(self) -> None:
        for file in self.files:
            for symbol in file.reading.symbols:
                self._symbols[symbol.id] = symbol
                self._symbol_rows[symbol.id] = self._insert(
                    "symbols",
                    {
                        "file_id": self._file_rows[file.path],
                        "qualname": symbol.qualname,
                        "name": symbol.name,
                        "kind": symbol.kind.value,
                        "start_line": symbol.start_line,
                        "end_line": symbol.end_line,
                        "signature": symbol.signature,
                        "docstring": symbol.docstring,
                        "decorators": json.dumps(symbol.decorators),
                        "chunk_id": symbol.chunk_id,
                    },
                )

    # --- names -----------------------------------------------------------------------------------

    def add_imports(self, imports: Sequence[Import]) -> None:
        for row in imports:
            target = self._file_rows[row.target_path] if row.target_path is not None else None
            self._insert(
                "imports",
                {
                    "file_id": self._file_rows[row.path],
                    "scope": row.scope,
                    "name": row.name,
                    "module": row.module if row.module is not None else row.written,
                    "imported": row.imported,
                    "level": row.level,
                    "target_file_id": target,
                    "line": row.line,
                },
            )

    def add_inherits(self, references: Sequence[Reference]) -> None:
        for reference in references:
            if reference.kind is ReferenceKind.BASE:
                self._insert(
                    "inherits",
                    {
                        "class_id": self._symbol_rows[reference.owner],
                        "position": reference.position,
                        "base": reference.text,
                        **self._ends(reference.ref),
                    },
                )

    def add_calls(self, references: Sequence[Reference], table: str = "calls") -> None:
        """A function that is passed on by its name counts as called where that is known to be
        what it is."""
        for reference in references:
            passed = reference.kind is ReferenceKind.PASSED and reference.ref.target is not None
            if reference.kind is ReferenceKind.CALL or passed:
                row = self._insert(
                    table,
                    {
                        "caller_id": self._symbol_rows[reference.owner],
                        "callee": reference.text,
                        **self._ends(reference.ref),
                    },
                    ignore=True,
                )
                for position, target in enumerate(reference.ref.candidates if row else ()):
                    self._insert(
                        "call_candidates",
                        {
                            "call_id": row,
                            "position": position,
                            "target_id": self._symbol_rows[target],
                            "through": reference.ref.through,
                        },
                    )

    # --- endpoints and bindings -------------------------------------------------------------------

    def add_routes(self, facts: Sequence[Fact]) -> None:
        """The routes; those of schema 1 as their files show them, without the whole paths they
        have, which are in `endpoints`."""
        for fact in facts:
            if not isinstance(fact, Endpoint) or fact.owner is None:
                continue
            if fact.framework == _IN_SCHEMA_1 and fact.derived_from:
                continue
            is_function = self._symbols[fact.owner].kind in (SymbolKind.FUNCTION, SymbolKind.METHOD)
            self._insert(
                "routes",
                {
                    "symbol_id": self._symbol_rows[fact.owner],
                    "method": fact.method,
                    "path": fact.path.raw,
                    "handler": fact.handler.name,
                    "receiver": fact.group.name if fact.group is not None else "",
                    "line": fact.location.start_line,
                    "own": int(is_function and fact.handler.target == fact.owner),
                },
                ignore=True,
            )

    def add_depends(self, facts: Sequence[Fact]) -> None:
        """The same dependency written twice on one line of a symbol is one row."""
        seen = set()
        for fact in facts:
            if not isinstance(fact, Binding) or fact.mechanism not in _DEPENDS_KIND:
                continue
            assert fact.owner is not None
            row = {
                "owner_id": self._symbol_rows[fact.owner],
                "kind": _DEPENDS_KIND[fact.mechanism],
                "via": fact.via,
                "target": fact.provider.name if fact.provider is not None else None,
                "line": fact.location.start_line,
            }
            if tuple(row.values()) not in seen:
                seen.add(tuple(row.values()))
                self._insert("depends", {**row, **self._ends(fact.provider)})

    # --- what the adapter of a front end finds ---------------------------------------------------

    def add_held(self) -> None:
        for file in self.files:
            if BY_NAME in file.reading.notes:
                self._insert("named_files", {"file_id": self._file_rows[file.path]})
            for symbol in file.reading.symbols:
                if symbol.held_in is not None:
                    row = {"symbol_id": self._symbol_rows[symbol.id], "chunk_id": symbol.held_in}
                    self._insert("held_in", row)

    def _fact(self, fact: Fact) -> dict[str, object]:
        assert fact.owner is not None
        return {
            "id": fact.id,
            "symbol_id": self._symbol_rows[fact.owner],
            "framework": fact.framework,
        }

    def _name(self, field: str, ref: Ref | None) -> dict[str, object]:
        target = ref.target if ref is not None else None
        return {
            field: ref.name if ref is not None else None,
            f"{field}_id": self._symbol_rows[target] if target is not None else None,
        }

    def add_api_calls(self, facts: Sequence[Fact]) -> None:
        final = {call.id for call in final_calls(facts)}
        for fact in facts:
            sources = {"derived_from": json.dumps(fact.derived_from)}
            if isinstance(fact, ApiCall):
                whole = fact.prefix_complete
                row = {
                    **self._fact(fact),
                    "client": fact.client,
                    "method": fact.method,
                    "path": fact.path.raw if fact.path is not None else None,
                    "template": fact.path.template if fact.path is not None else None,
                    "host": fact.host,
                    "prefix_complete": int(whole) if whole is not None else None,
                    "open": fact.open,
                    **self._name("base", fact.base),
                    "confidence": fact.confidence.value,
                    "start_line": fact.location.start_line,
                    "end_line": fact.location.end_line,
                    "final": int(fact.id in final),
                    **sources,
                }
                self._insert("api_calls", row)
                for position, address in enumerate(fact.candidates):
                    whole = address.prefix_complete
                    row = {
                        "call_id": fact.id,
                        "position": position,
                        "method": address.method,
                        "path": address.path.raw,
                        "template": address.path.template,
                        "host": address.host,
                        "prefix_complete": int(whole) if whole is not None else None,
                    }
                    self._insert("api_call_candidates", row)
            elif isinstance(fact, Mount):
                row = {
                    **self._fact(fact),
                    "prefix": fact.prefix.raw,
                    **self._name("target", fact.target),
                    "start_line": fact.location.start_line,
                    **sources,
                }
                self._insert("mounts", row)
            elif isinstance(fact, Proxy):
                row = {
                    **self._fact(fact),
                    "prefix": fact.prefix.raw,
                    "target": fact.target.raw if fact.target is not None else None,
                    "host": fact.host,
                    "open": fact.open,
                    **self._placed(fact),
                }
                self._insert("proxies", row)

    def add_ui(self, facts: Sequence[Fact]) -> None:
        for fact in facts:
            if isinstance(fact, UiUnit):
                row = {**self._fact(fact), "name": fact.name, "role": fact.role.value}
                self._insert("ui_units", row)
            elif isinstance(fact, UiRoute):
                row = {
                    **self._fact(fact),
                    "path": fact.path.raw,
                    "template": fact.path.template,
                    **self._name("component", fact.component),
                    "start_line": fact.location.start_line,
                    "derived_from": json.dumps(fact.derived_from),
                }
                self._insert("ui_routes", row)

    # --- endpoints, bindings and data access of the contract --------------------------------------

    def _placed(self, fact: Fact) -> dict[str, object]:
        return {
            "confidence": fact.confidence.value,
            "start_line": fact.location.start_line,
            "end_line": fact.location.end_line,
            "derived_from": json.dumps(fact.derived_from),
        }

    def add_facts(self, facts: Sequence[Fact]) -> None:
        final = {endpoint.id for endpoint in final_endpoints(facts)}
        for fact in facts:
            others: tuple[str, ...] = ()
            if isinstance(fact, Endpoint):
                if fact.framework == _IN_SCHEMA_1 and fact.id not in final:
                    continue
                row = {
                    **self._fact(fact),
                    "method": fact.method,
                    "path": fact.path.raw,
                    "template": fact.path.template,
                    "candidates": json.dumps([path.template for path in fact.candidates]),
                    "prefix_complete": int(fact.prefix_complete),
                    "open": fact.open,
                    **self._name("handler", fact.handler),
                    **self._name("owner", fact.group),
                    **self._placed(fact),
                }
                self._insert("endpoints", row)
            elif isinstance(fact, Binding) and fact.mechanism not in _DEPENDS_KIND:
                row = {
                    **self._fact(fact),
                    "mechanism": fact.mechanism,
                    "role": fact.role.value,
                    **self._name("key", fact.key),
                    **self._name("provider", fact.provider),
                    "lifetime": fact.lifetime,
                    "via": fact.via,
                    "open": fact.open,
                    **self._placed(fact),
                }
                self._insert("bindings", row)
                others = fact.provider.candidates if fact.provider is not None else ()
            elif isinstance(fact, DataAccess):
                row = {
                    **self._fact(fact),
                    "operation": fact.operation.value,
                    **self._name("entity", fact.entity),
                    "collection": fact.collection,
                    **self._name("store", fact.store),
                    "via": fact.via,
                    "open": fact.open,
                    **self._placed(fact),
                }
                self._insert("data_access", row)
                others = fact.candidates
            for position, target in enumerate(others):
                row = {"fact_id": fact.id, "position": position}
                self._insert("fact_candidates", {**row, "target_id": self._symbol_rows[target]})

    # --- what answers the calls ------------------------------------------------------------------

    def add_links(self, facts: Sequence[Fact]) -> None:
        """The endpoints behind the calls to an API, of whatever language and framework."""
        self._insert("meta", {"key": "linker", "value": str(linking.VERSION)})
        tests = {file.path for file in self.files if file.is_test}
        for link in linking.link_calls(facts, tests.__contains__):
            row = {
                "call_id": link.call,
                "status": link.status.value,
                "reason": link.reason.value if link.reason is not None else None,
                "through": link.through.value if link.through is not None else None,
            }
            self._insert("api_links", row)
            for position, endpoint in enumerate(link.endpoints):
                row = {"call_id": link.call, "position": position, "endpoint_id": endpoint}
                self._insert("api_link_endpoints", row)


def graph_in_memory(files: Sequence[SourceFile]) -> sqlite3.Connection:
    """The graph of files that is written nowhere. The caller closes it."""
    connection = create(None)
    GraphBuilder(connection, files).build()
    return connection


def build_graph(files: Sequence[SourceFile], db_path: Path, *, source: str = "") -> dict[str, int]:
    """Build the graph of files into a new database at db_path; returns the rows per table."""
    connection = create(db_path, source=source)
    try:
        GraphBuilder(connection, files).build()
        connection.commit()
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "imports", "calls", "inherits", "routes", "depends")
        }
        for table in _MAY_BE_EMPTY:
            found = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if found:
                counts[table] = found
    finally:
        connection.close()
    return counts
