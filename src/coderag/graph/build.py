"""Build the symbol graph of a repository from its chunks (decisions D2 to D12).

The pieces come from the chunks; what chunks do not carry is read from the file itself with
Python's `ast`: every import statement (a chunk lists only the module-level ones it uses),
the names of aliases, and where a definition inside an if or a try is. Names are resolved in
resolve.py, only through the file's own definitions and its imports.
"""

import ast
import hashlib
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk, ChunkKind
from coderag.graph.model import Symbol
from coderag.graph.modules import ModuleMap, absolute_module, module_name
from coderag.graph.resolve import ImportRow, Resolver
from coderag.graph.schema import create
from coderag.scan import scan

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
_COMPOUND = (
    ast.If,
    ast.Try,
    ast.TryStar,
    ast.With,
    ast.AsyncWith,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Match,
)
_SYMBOL_KIND = {
    ChunkKind.FUNCTION: "function",
    ChunkKind.METHOD: "method",
    ChunkKind.CLASS: "class",
    ChunkKind.CLASS_HEADER: "class",
}
MODULE_SYMBOL = "<module>"


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file of the repository as the graph is built from it."""

    path: str  # relative to the repository root, "/" separated
    source: bytes
    is_test: bool
    chunks: tuple[Chunk, ...]

    @property
    def has_error(self) -> bool:
        return any(chunk.has_error for chunk in self.chunks)


def read_repository(root: Path, max_file_size_bytes: int, max_chunk_bytes: int) -> list[SourceFile]:
    """Scan and chunk the repository at root: the input of build_graph."""
    files = []
    for found in scan(root, max_file_size_bytes).included:
        source = (root / found.path).read_bytes()
        chunks = chunk_source(source, found.path, max_chunk_bytes)
        files.append(SourceFile(found.path, source, found.is_test, chunks))
    return files


def _sub_bodies(statement: ast.stmt) -> list[list[ast.stmt]]:
    bodies = [
        b for field in ("body", "orelse", "finalbody") if (b := getattr(statement, field, None))
    ]
    bodies += [handler.body for handler in getattr(statement, "handlers", ())]
    bodies += [case.body for case in getattr(statement, "cases", ())]
    return bodies


def _conditional_spans(tree: ast.Module) -> dict[str, list[tuple[int, int]]]:
    """Qualified name -> (first line, last line) of the definitions inside module-level or
    class-level if/try/with/..., which have no chunk of their own."""
    spans: dict[str, list[tuple[int, int]]] = {}
    stack: list[tuple[list[ast.stmt], str, bool]] = [(tree.body, "", False)]
    while stack:
        body, prefix, conditional = stack.pop()
        for statement in body:
            if isinstance(statement, _FunctionNode | ast.ClassDef):
                name = f"{prefix}{statement.name}"
                if conditional:
                    first = min([statement.lineno, *(d.lineno for d in statement.decorator_list)])
                    spans.setdefault(name, []).append((first, statement.end_lineno or first))
                elif isinstance(statement, ast.ClassDef):
                    stack.append((statement.body, f"{name}.", False))
            elif isinstance(statement, _COMPOUND):
                stack += [(inner, prefix, True) for inner in _sub_bodies(statement)]
    return spans


def _head_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _aliases_of(tree: ast.Module) -> list[tuple[str, int, int]]:
    """(name, first line, last line) of the module-level names that stand for dependencies:
    `SessionDep = Annotated[Session, Depends(get_session)]`, also `X: TypeAlias = ...` and
    `type X = ...`."""
    found = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        elif isinstance(statement, ast.TypeAlias):
            target, value = statement.name, statement.value
        else:
            continue
        if not (isinstance(target, ast.Name) and isinstance(value, ast.Subscript)):
            continue
        if _head_name(value.value) != "Annotated":
            continue
        if any(
            isinstance(node, ast.Call) and _head_name(node.func) in ("Depends", "Security")
            for node in ast.walk(value)
        ):
            found.append((target.id, statement.lineno, statement.end_lineno or statement.lineno))
    return found


def _imports_of(path: str, tree: ast.Module) -> list[tuple[ImportRow, str]]:
    """Every import statement of a file, anywhere in it, as (row, module as written).

    The scope of an import is the qualified name of the symbol it is in; imports at module
    level (also under if/try) have none, and neither do those in a conditional definition.
    """
    found: list[tuple[ImportRow, str]] = []
    # (statements, scope, qualified-name prefix, directly in a module or class body, in a function)
    stack: list[tuple[list[ast.stmt], str | None, str, bool, bool]] = [
        (tree.body, None, "", True, False)
    ]
    while stack:
        body, scope, prefix, direct, in_function = stack.pop()
        for statement in body:
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    name = alias.asname or alias.name.split(".")[0]
                    row = ImportRow(path, scope, name, alias.name, None, 0, statement.lineno)
                    found.append((row, alias.name))
            elif isinstance(statement, ast.ImportFrom):
                if statement.module == "__future__":
                    continue
                module = absolute_module(path, statement.module or "", statement.level)
                written = "." * statement.level + (statement.module or "")
                for alias in statement.names:
                    if alias.name == "*":
                        continue
                    row = ImportRow(
                        path,
                        scope,
                        alias.asname or alias.name,
                        module,
                        alias.name,
                        statement.level,
                        statement.lineno,
                    )
                    found.append((row, written))
            elif isinstance(statement, ast.ClassDef):
                if direct and not in_function:
                    qualname = f"{prefix}{statement.name}"
                    stack.append((statement.body, qualname, f"{qualname}.", True, False))
                else:
                    stack.append((statement.body, scope, prefix, False, in_function))
            elif isinstance(statement, _FunctionNode):
                inner_scope = f"{prefix}{statement.name}" if direct and not in_function else scope
                stack.append((statement.body, inner_scope, prefix, False, True))
            elif isinstance(statement, _COMPOUND):
                stack += [
                    (inner, scope, prefix, False, in_function) for inner in _sub_bodies(statement)
                ]
    found.sort(key=lambda item: (item[0].line, item[0].name))
    return found


class GraphBuilder:
    """Fills a new graph database with the symbols and edges of a list of files."""

    def __init__(self, connection: sqlite3.Connection, files: Sequence[SourceFile]) -> None:
        self.db = connection
        self.files = sorted(files, key=lambda file: file.path)
        self.modules = ModuleMap(file.path for file in self.files)
        self.file_ids: dict[str, int] = {}
        # path -> qualified name -> definitions of that name, in source order.
        self.symbols: dict[str, dict[str, list[Symbol]]] = {}
        self.trees: dict[str, ast.Module | None] = {}
        self.import_rows: list[ImportRow] = []
        self.resolver = Resolver(self.modules, self.symbols, self.import_rows)

    def build(self) -> None:
        for file in self.files:
            try:
                self.trees[file.path] = ast.parse(file.source)
            except (SyntaxError, ValueError):
                self.trees[file.path] = None
        self.add_files()
        self.add_symbols()
        self.add_imports()

    # --- files ---------------------------------------------------------------------------------

    def add_files(self) -> None:
        for file in self.files:
            cursor = self.db.execute(
                "INSERT INTO files"
                " (path, module, is_test, size_bytes, line_count, sha256, has_error)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    file.path,
                    module_name(file.path),
                    int(file.is_test),
                    len(file.source),
                    file.source.count(b"\n") + 1,
                    hashlib.sha256(file.source).hexdigest(),
                    int(file.has_error),
                ),
            )
            assert cursor.lastrowid is not None
            self.file_ids[file.path] = cursor.lastrowid

    # --- symbols -------------------------------------------------------------------------------

    def _insert_symbol(
        self,
        file: SourceFile,
        qualname: str,
        kind: str,
        lines: tuple[int, int],
        chunk: Chunk | None = None,
    ) -> Symbol:
        name = qualname.rsplit(".", 1)[-1]
        cursor = self.db.execute(
            "INSERT INTO symbols (file_id, qualname, name, kind, start_line, end_line,"
            " signature, docstring, decorators, chunk_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self.file_ids[file.path],
                qualname,
                name,
                kind,
                *lines,
                chunk.signature if chunk else None,
                chunk.docstring if chunk else None,
                json.dumps(chunk.decorators if chunk else ()),
                chunk.id if chunk else None,
            ),
        )
        assert cursor.lastrowid is not None
        symbol = Symbol(cursor.lastrowid, file.path, qualname, name, kind, *lines)
        self.symbols.setdefault(file.path, {}).setdefault(qualname, []).append(symbol)
        return symbol

    def add_symbols(self) -> None:
        for file in self.files:
            chunks = file.chunks
            module_doc = next(
                (c.docstring for c in chunks if c.kind is ChunkKind.MODULE and c.docstring), None
            )
            module = self._insert_symbol(
                file, MODULE_SYMBOL, "module", (1, file.source.count(b"\n") + 1)
            )
            if module_doc is not None:
                self.db.execute(
                    "UPDATE symbols SET docstring = ? WHERE id = ?", (module_doc, module.id)
                )
            tree = self.trees[file.path]
            spans = _conditional_spans(tree) if tree is not None else {}
            for index, chunk in enumerate(chunks):
                if chunk.part == 1 and chunk.kind in _SYMBOL_KIND:
                    self._insert_symbol(
                        file,
                        chunk.qualname or "",
                        _SYMBOL_KIND[chunk.kind],
                        (chunk.start_line, self._unit_end(chunks, index)),
                        chunk,
                    )
                for name in chunk.defined_names:
                    found = spans.get(name)
                    lines = found.pop(0) if found else (chunk.start_line, chunk.end_line)
                    self._insert_symbol(file, name, "conditional", lines)
            if tree is not None:
                for name, first, last in _aliases_of(tree):
                    self._insert_symbol(file, name, "alias", (first, last))

    @staticmethod
    def _unit_end(chunks: tuple[Chunk, ...], index: int) -> int:
        """The last line of the definition whose first chunk is chunks[index]."""
        chunk = chunks[index]
        if chunk.kind is not ChunkKind.CLASS_HEADER:
            return chunks[index + chunk.part_count - 1].end_line
        name = chunk.qualname or ""
        end = chunk.end_line
        for later in chunks[index + 1 :]:
            if later.qualname is None or not (
                later.qualname == name or later.qualname.startswith(f"{name}.")
            ):
                break
            end = later.end_line
        return end

    # --- imports -------------------------------------------------------------------------------

    def add_imports(self) -> None:
        for file in self.files:
            tree = self.trees[file.path]
            if tree is None:
                continue
            for row, written in _imports_of(file.path, tree):
                self.import_rows.append(row)
                self.db.execute(
                    "INSERT INTO imports"
                    " (file_id, scope, name, module, imported, level, target_file_id, line)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        self.file_ids[file.path],
                        row.scope,
                        row.name,
                        row.module if row.module is not None else written,
                        row.imported,
                        row.level,
                        self._target_file_id(row),
                        row.line,
                    ),
                )
        # Built again so that it sees every import (it indexes them when it is made).
        self.resolver = Resolver(self.modules, self.symbols, self.import_rows)

    def _target_file_id(self, row: ImportRow) -> int | None:
        """The file of the repository that an import brings in, if there is one."""
        if row.module is None:
            return None
        candidates = [row.module]
        if row.imported is not None:
            # `from pkg import helpers` brings in the module pkg.helpers when there is one.
            candidates.insert(0, f"{row.module}.{row.imported}" if row.module else row.imported)
        for module in candidates:
            path = self.modules.path_of(module)
            if path is not None:
                return self.file_ids[path]
        return None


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
