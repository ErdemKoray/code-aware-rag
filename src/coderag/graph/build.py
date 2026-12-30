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

from coderag import redact
from coderag.adapters.contract import FileReading, ReadOptions
from coderag.adapters.records import (
    Binding,
    Endpoint,
    Fact,
    Import,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
)
from coderag.adapters.registry import (
    CONFIG,
    adapter_for,
    config_reading,
    is_config,
    link_all,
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
        links = link_all([file.reading for file in (*self.files, *self.configs)])
        self.add_files()
        for file in self.configs:
            self._insert("config_files", {"path": file.path, "sha256": file.sha256})
        self.add_symbols()
        self.add_imports(links.imports)
        self.add_inherits(links.references)
        self.add_calls(links.references)
        self.add_routes(links.facts)
        self.add_depends(links.facts)

    def _insert(self, table: str, values: dict[str, object], *, ignore: bool = False) -> int:
        """A new row; with `ignore` none when it is there already."""
        cursor = self.db.execute(
            f"INSERT {'OR IGNORE ' if ignore else ''}INTO {table} ({', '.join(values)})"
            f" VALUES ({', '.join('?' for _ in values)})",
            tuple(values.values()),
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid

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

    def add_calls(self, references: Sequence[Reference]) -> None:
        for reference in references:
            if reference.kind is ReferenceKind.CALL:
                self._insert(
                    "calls",
                    {
                        "caller_id": self._symbol_rows[reference.owner],
                        "callee": reference.text,
                        **self._ends(reference.ref),
                    },
                    ignore=True,
                )

    # --- endpoints and bindings -------------------------------------------------------------------

    def add_routes(self, facts: Sequence[Fact]) -> None:
        for fact in facts:
            if not isinstance(fact, Endpoint) or fact.owner is None:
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
    finally:
        connection.close()
    return counts
