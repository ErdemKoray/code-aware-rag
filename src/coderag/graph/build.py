"""Build the symbol graph of a repository from its chunks (decisions D2 to D12).

The pieces come from the chunks; what chunks do not carry is read from the file itself with
Python's `ast`: every import statement (a chunk lists only the module-level ones it uses),
the names of aliases, and where a definition inside an if or a try is. Names are resolved in
resolve.py, only through the file's own definitions and its imports.
"""

import ast
import bisect
import hashlib
import json
import re
import sqlite3
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from coderag.chunking.calls import CallCategory, FileCalls
from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk, ChunkKind
from coderag.graph.model import Symbol
from coderag.graph.modules import ModuleMap, absolute_module, module_name
from coderag.graph.resolve import ImportRow, Resolver, Target
from coderag.graph.schema import create
from coderag.parsing.python import parse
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


_NAME = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")


def _dotted_name(node: ast.AST) -> str | None:
    """`a.b.c` for a name or an attribute chain on a name; None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        return None if base is None else f"{base}.{node.attr}"
    return None


def _dotted_names(node: ast.AST | None) -> Iterator[tuple[str, int]]:
    """The names and attribute chains inside an expression, with their lines."""
    stack = [node] if node is not None else []
    while stack:
        current = stack.pop()
        dotted = _dotted_name(current)
        if dotted is not None:
            yield dotted, current.lineno  # type: ignore[attr-defined]
        else:
            stack.extend(ast.iter_child_nodes(current))


def _bases_of(signature: str) -> list[ast.expr]:
    """The base classes written in a class signature such as `class A(B, m.C, metaclass=M):`."""
    try:
        node = ast.parse(f"{signature}\n    pass").body[0]
    except (SyntaxError, IndexError):
        return []
    return node.bases if isinstance(node, ast.ClassDef) else []


def _function_nodes(tree: ast.Module) -> Iterator[tuple[str, _FunctionNode]]:
    """(qualified name, node) of the functions and methods that are symbols: module level and
    class bodies, not under an if/try and not inside another function."""
    stack: list[tuple[list[ast.stmt], str]] = [(tree.body, "")]
    while stack:
        body, prefix = stack.pop()
        for statement in body:
            if isinstance(statement, _FunctionNode):
                yield f"{prefix}{statement.name}", statement
            elif isinstance(statement, ast.ClassDef):
                stack.append((statement.body, f"{prefix}{statement.name}."))


def _declared_names(function: _FunctionNode) -> frozenset[str]:
    """Parameters, nested definitions and assigned names of a function."""
    names = {argument.arg for argument in _arguments(function)}
    for node in ast.walk(function):
        if node is not function and isinstance(node, _FunctionNode | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return frozenset(names)


def _arguments(function: _FunctionNode) -> list[ast.arg]:
    args = function.args
    found = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return [argument for argument in found if argument is not None]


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
        self.signatures: dict[int, str] = {}  # symbol id -> signature, for the classes' bases
        self.by_path = {file.path: file for file in self.files}

    def build(self) -> None:
        for file in self.files:
            try:
                self.trees[file.path] = ast.parse(file.source)
            except (SyntaxError, ValueError):
                self.trees[file.path] = None
        self.add_files()
        self.add_symbols()
        self.add_imports()
        self.add_inherits()
        self.add_calls()
        self.add_routes()
        self.add_depends()
        self.add_cross_file_alias_uses()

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
        if chunk is not None and chunk.signature:
            self.signatures[symbol.id] = chunk.signature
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

    # --- what the edges need to know -------------------------------------------------------

    def caller_of(self, path: str, chunk: Chunk) -> Symbol:
        """The symbol a chunk belongs to: its definition, the class for class-level code, the
        file's `<module>` symbol for module-level code."""
        found = self.symbols[path].get(chunk.qualname or MODULE_SYMBOL, [])
        for symbol in found:
            if symbol.start_line <= chunk.start_line <= symbol.end_line:
                return symbol
        return found[-1] if found else self.symbols[path][MODULE_SYMBOL][0]

    @staticmethod
    def scope_of(symbol: Symbol) -> str | None:
        """The scope names are resolved in: the symbol's own, None for module-level code."""
        return None if symbol.kind == "module" else symbol.qualname

    @staticmethod
    def _stored(target: Target) -> tuple[int | None, str | None]:
        return (target.symbol.id if target.symbol is not None else None, target.external)

    def _class_of(self, symbol: Symbol) -> Symbol | None:
        """The class a method or class-level code belongs to."""
        if symbol.kind == "class":
            return symbol
        if symbol.kind == "method":
            parent = symbol.qualname.rsplit(".", 1)[0]
            for candidate in self.symbols[symbol.path].get(parent, ()):
                if candidate.kind == "class":
                    return candidate
        return None

    # --- inheritance ---------------------------------------------------------------------------

    def add_inherits(self) -> None:
        for definitions in [d for by_name in self.symbols.values() for d in by_name.values()]:
            for symbol in definitions:
                signature = self.signatures.get(symbol.id)
                if symbol.kind != "class" or signature is None:
                    continue
                targets = []
                for position, base in enumerate(_bases_of(signature)):
                    dotted = _dotted_name(base.value if isinstance(base, ast.Subscript) else base)
                    if dotted is None:
                        target = Target("expression")
                    else:
                        parent = (
                            symbol.qualname.rsplit(".", 1)[0] if "." in symbol.qualname else None
                        )
                        target = self.resolver.resolve(symbol.path, parent, dotted)
                    targets.append(target)
                    self.db.execute(
                        "INSERT INTO inherits"
                        " (class_id, position, base, resolution, target_id, external)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            symbol.id,
                            position,
                            ast.unparse(base),
                            target.resolution,
                            *self._stored(target),
                        ),
                    )
                self.resolver.bases[symbol.id] = targets

    # --- calls ---------------------------------------------------------------------------------

    def add_calls(self) -> None:
        for file in self.files:
            if not any(chunk.calls for chunk in file.chunks):
                continue
            found = FileCalls(parse(file.source).tree.root_node).calls
            lines = [call.line for call in found]
            for chunk in file.chunks:
                if not chunk.calls:
                    continue
                first = bisect.bisect_left(lines, chunk.start_line)
                last = bisect.bisect_right(lines, chunk.end_line)
                categories: dict[str, CallCategory] = {}
                for call in found[first:last]:
                    categories.setdefault(call.name, call.category)
                caller = self.caller_of(file.path, chunk)
                for name in chunk.calls:
                    category = categories.get(name, CallCategory.UNKNOWN)
                    target = self._resolve_call(caller, name, category)
                    self.db.execute(
                        "INSERT OR IGNORE INTO calls"
                        " (caller_id, callee, resolution, target_id, external)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (caller.id, name, target.resolution, *self._stored(target)),
                    )

    def _resolve_call(self, caller: Symbol, name: str, category: CallCategory) -> Target:
        """Tie a callee, as written, to its target; `category` is what the call's own file says
        about it (a parameter's method, a builtin, an import, ...)."""
        if category is CallCategory.BUILTIN:
            return Target("builtin")
        if category in (CallCategory.IMPORTED, CallCategory.MODULE_DEFINITION):
            return self.resolver.resolve(caller.path, self.scope_of(caller), name)
        cls = self._class_of(caller)
        if category in (CallCategory.SELF_METHOD, CallCategory.SELF_OTHER):
            parts = name.split(".")
            if cls is not None and len(parts) == 2:
                found = self.resolver.find_member(cls, parts[1])
                if found is not None:
                    return found
            return Target("self")
        if category is CallCategory.SUPER:
            match = re.fullmatch(r"super\(\)\.(\w+)", name)
            if cls is not None and match is not None:
                found = self.resolver.find_inherited(cls, match.group(1))
                if found is not None:
                    return found
            return Target("super")
        return Target(category.value)

    # --- routes and dependencies ----------------------------------------------------------------

    def add_routes(self) -> None:
        for file in self.files:
            for chunk in file.chunks:
                if not chunk.routes:
                    continue
                owner = self.caller_of(file.path, chunk)
                for route in chunk.routes:
                    own = route.handler == owner.name and owner.kind in ("function", "method")
                    self.db.execute(
                        "INSERT OR IGNORE INTO routes"
                        " (symbol_id, method, path, handler, receiver, line, own)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            owner.id,
                            route.method,
                            route.path,
                            route.handler,
                            route.receiver,
                            route.line,
                            int(own),
                        ),
                    )

    def add_depends(self) -> None:
        self.depends_seen: set[tuple[int, int, str, str, str | None]] = set()
        for file in self.files:
            for chunk in file.chunks:
                if not chunk.dependencies:
                    continue
                owner = self.caller_of(file.path, chunk)
                for dependency in chunk.dependencies:
                    key = (
                        owner.id,
                        dependency.line,
                        dependency.kind.value,
                        dependency.via.value,
                        dependency.target,
                    )
                    if key in self.depends_seen:
                        continue
                    self.depends_seen.add(key)
                    target = self._resolve_dependency(file, owner, dependency.target)
                    self.db.execute(
                        "INSERT INTO depends"
                        " (owner_id, kind, via, target, line, resolution, target_id, external)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            *key[:1],
                            dependency.kind.value,
                            dependency.via.value,
                            dependency.target,
                            dependency.line,
                            target.resolution,
                            *self._stored(target),
                        ),
                    )

    def _resolve_dependency(self, file: SourceFile, owner: Symbol, target: str | None) -> Target:
        """The callable a Depends(...) names; written targets that are no name stay unresolved."""
        if target is None:
            return Target("none")
        if not _NAME.fullmatch(target):
            return Target("expression")
        found = self.resolver.resolve(file.path, self.scope_of(owner), target)
        head = target.split(".")[0]
        if found.resolution == "unknown" and head in self._local_names(owner):
            return Target("local")
        if found.resolution == "unknown" and head in self._module_variables(file.path):
            return Target("variable")  # oauth2_scheme = OAuth2PasswordBearer(...), an instance
        return found

    def _module_variables(self, path: str) -> frozenset[str]:
        """Names assigned at module level of a file."""
        tree = self.trees[path]
        names: set[str] = set()
        for statement in tree.body if tree is not None else ():
            if isinstance(statement, ast.Assign):
                targets = statement.targets
            elif isinstance(statement, ast.AnnAssign):
                targets = [statement.target]
            else:
                continue
            names.update(
                node.id
                for target in targets
                for node in ast.walk(target)
                if isinstance(node, ast.Name)
            )
        return frozenset(names)

    def _local_names(self, owner: Symbol) -> frozenset[str]:
        """The names a function or method declares itself: its parameters, the functions and
        classes defined in it and the names it assigns. The nested functions of a test, which
        are no symbols, are found this way."""
        tree = self.trees[owner.path]
        if tree is None or owner.kind not in ("function", "method"):
            return frozenset()
        for qualname, function in _function_nodes(tree):
            first = min([function.lineno, *(d.lineno for d in function.decorator_list)])
            if qualname == owner.qualname and first == owner.start_line:
                return _declared_names(function)
        return frozenset()

    def add_cross_file_alias_uses(self) -> None:
        """A parameter annotated with an alias of another file depends on what the alias stands
        for (the same-file case already comes from the chunks). The alias is found through the
        import, never by its name."""
        if not any(
            s.kind == "alias"
            for by_name in self.symbols.values()
            for d in by_name.values()
            for s in d
        ):
            return
        for file in self.files:
            tree = self.trees[file.path]
            if tree is None:
                continue
            for qualname, function in _function_nodes(tree):
                owners = [
                    s
                    for s in self.symbols[file.path].get(qualname, ())
                    if s.kind in ("function", "method")
                ]
                if not owners:
                    continue
                owner = next(
                    (s for s in owners if s.start_line <= function.lineno <= s.end_line), owners[-1]
                )
                for argument in _arguments(function):
                    for dotted, line in _dotted_names(argument.annotation):
                        alias = self.resolver.resolve(file.path, qualname, dotted).symbol
                        if alias is not None and alias.kind == "alias" and alias.path != file.path:
                            self._copy_alias_dependencies(owner, alias, line)

    def _copy_alias_dependencies(self, owner: Symbol, alias: Symbol, line: int) -> None:
        module = self.symbols[alias.path][MODULE_SYMBOL][0]
        rows = self.db.execute(
            "SELECT kind, target, resolution, target_id, external FROM depends"
            " WHERE owner_id = ? AND via = 'annotated' AND line BETWEEN ? AND ? ORDER BY id",
            (module.id, alias.start_line, alias.end_line),
        ).fetchall()
        for kind, target, resolution, target_id, external in rows:
            key = (owner.id, line, kind, "alias", target)
            if key in self.depends_seen:
                continue
            self.depends_seen.add(key)
            self.db.execute(
                "INSERT INTO depends"
                " (owner_id, kind, via, target, line, resolution, target_id, external)"
                " VALUES (?, ?, 'alias', ?, ?, ?, ?, ?)",
                (owner.id, kind, target, line, resolution, target_id, external),
            )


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
