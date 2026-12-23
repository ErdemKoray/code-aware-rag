"""Checks of the chunker against Python's own parser (`ast`).

The chunker reads code with tree-sitter. Each check here reads the same file with `ast`, which
shares no code with it, works out what the chunks ought to say, and compares. A check returns
how many things it compared and a message for each that differs; both the test-suite and the
phase 1 report use them.

All checks are per file and take the chunks `chunk_source` made for it.
"""

import ast
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from coderag.chunking.calls import FileCalls
from coderag.chunking.model import Chunk, ChunkKind
from coderag.parsing.python import parse

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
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
_DEFINITION_KINDS = (ChunkKind.FUNCTION, ChunkKind.METHOD, ChunkKind.CLASS, ChunkKind.CLASS_HEADER)

Outcome = tuple[int, list[str]]  # (how many were compared, a message for each difference)


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    what: str
    compared: int
    mismatches: list[str]


# --- definitions ---------------------------------------------------------------------------


def _sub_bodies(statement: ast.stmt) -> list[list[ast.stmt]]:
    """The statement lists inside a compound statement."""
    bodies: list[list[ast.stmt]] = []
    for field in ("body", "orelse", "finalbody"):
        found = getattr(statement, field, None)
        if found:
            bodies.append(found)
    bodies += [handler.body for handler in getattr(statement, "handlers", ())]
    bodies += [case.body for case in getattr(statement, "cases", ())]
    return bodies


@dataclass(frozen=True, slots=True)
class _Definitions:
    """What a file defines, sorted by where the chunker gives it a chunk of its own.

    direct: qualified name -> (label, node) of the functions, methods and classes at module
    level or directly in a class body. conditional: the outermost definitions inside module-level
    or class-level if/try/with/...; they have no chunk of their own.
    """

    direct: list[tuple[str, str, ast.AST]]
    conditional: list[str]


def _walk_definitions(tree: ast.Module) -> _Definitions:
    direct: list[tuple[str, str, ast.AST]] = []
    conditional: list[str] = []
    stack: list[tuple[list[ast.stmt], str, bool]] = [(tree.body, "", False)]
    while stack:
        body, prefix, is_conditional = stack.pop()
        for statement in body:
            if isinstance(statement, FunctionNode | ast.ClassDef):
                name = f"{prefix}{statement.name}"
                if is_conditional:
                    conditional.append(name)
                    continue
                if isinstance(statement, ast.ClassDef):
                    direct.append((name, "class", statement))
                    stack.append((statement.body, f"{name}.", False))
                else:
                    direct.append((name, "method" if prefix else "function", statement))
            elif isinstance(statement, _COMPOUND):
                stack += [(inner, prefix, True) for inner in _sub_bodies(statement)]
    return _Definitions(direct, conditional)


def _label(chunk: Chunk) -> str | None:
    if chunk.kind is ChunkKind.FUNCTION:
        return "function"
    if chunk.kind is ChunkKind.METHOD:
        return "method"
    if chunk.kind in (ChunkKind.CLASS, ChunkKind.CLASS_HEADER):
        return "class"
    return None


def check_parse(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """Python accepts the file exactly when tree-sitter finds no error in it."""
    try:
        ast.parse(source)
        ast_ok = True
    except (SyntaxError, ValueError):
        ast_ok = False
    tree_sitter_ok = not parse(source).has_error
    if ast_ok == tree_sitter_ok:
        return 1, []
    return 1, [f"{path}: ast {'accepts' if ast_ok else 'rejects'}, tree-sitter the opposite"]


def check_definitions(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """Every function, method and class has one chunk unit, and the chunks hold nothing else."""
    expected = Counter(
        (label, name) for name, label, _ in _walk_definitions(ast.parse(source)).direct
    )
    found = Counter(
        (label, chunk.qualname or "")
        for chunk in chunks
        if chunk.part == 1 and (label := _label(chunk)) is not None
    )
    problems = [f"{path}: {kind} {name!r} only in ast" for (kind, name) in (expected - found)]
    problems += [
        f"{path}: {kind} {name!r} only in the chunks" for (kind, name) in (found - expected)
    ]
    return sum(expected.values()), problems


def check_conditional_definitions(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """Definitions inside if/try/... are listed in defined_names of the chunk that holds them."""
    expected = Counter(_walk_definitions(ast.parse(source)).conditional)
    found = Counter(name for chunk in chunks for name in chunk.defined_names)
    problems = [f"{path}: {name!r} only in ast" for name in expected - found]
    problems += [f"{path}: {name!r} only in defined_names" for name in found - expected]
    return sum(expected.values()), problems


def _only_comments(lines: list[bytes], first: int, last: int) -> bool:
    """Are the lines first..last (1-based, last excluded) blank or comment lines?"""
    return all(
        not line.strip() or line.lstrip().startswith(b"#") for line in lines[first - 1 : last - 1]
    )


def check_line_ranges(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """A definition's chunks start at its first decorator (or the comment lines above it) and
    end at its last line. These are the lines a citation will name."""
    lines = source.split(b"\n")
    problems: list[str] = []
    compared = 0
    for name, label, node in _walk_definitions(ast.parse(source)).direct:
        assert isinstance(node, FunctionNode | ast.ClassDef)
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        last = node.end_lineno or node.lineno
        if label == "class":
            unit = [
                c for c in chunks if c.qualname == name or (c.qualname or "").startswith(f"{name}.")
            ]
        else:
            unit = [c for c in chunks if c.qualname == name and _label(c) == label]
        compared += 1
        if not unit:
            problems.append(f"{path}: {name} has no chunk")
            continue
        start, end = min(c.start_line for c in unit), max(c.end_line for c in unit)
        if start > first or not _only_comments(lines, start, first):
            problems.append(f"{path}: {name} chunks start at {start}, ast at {first}")
        if end < last or not _only_comments(lines, last + 1, end + 1):
            problems.append(f"{path}: {name} chunks end at {end}, ast at {last}")
    return compared, problems


# --- docstrings -------------------------------------------------------------------------------


def _expected_docstrings(tree: ast.Module) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, FunctionNode | ast.ClassDef):
                name = f"{prefix}{node.name}"
                found[name] = ast.get_docstring(node) or None
                if isinstance(node, ast.ClassDef):
                    stack.append((f"{name}.", node))
    return found


def check_docstrings(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """Docstrings equal ast.get_docstring: of every definition, and of the module."""
    tree = ast.parse(source)
    expected = _expected_docstrings(tree)
    problems = []
    for chunk in chunks:
        if chunk.kind in _DEFINITION_KINDS and chunk.qualname in expected:
            if chunk.docstring != expected[chunk.qualname]:
                problems.append(f"{path}:{chunk.start_line} {chunk.qualname}")
        elif chunk.kind is not ChunkKind.MODULE and chunk.docstring is not None:
            problems.append(f"{path}:{chunk.start_line} unexpected docstring")
    holders = {c.docstring for c in chunks if c.kind is ChunkKind.MODULE} - {None}
    if holders != ({ast.get_docstring(tree)} - {None}):
        problems.append(f"{path}: module docstring differs")
    return len(expected) + 1, problems


# --- imports ------------------------------------------------------------------------------------


def _bound_by_imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    stack: list[ast.AST] = list(ast.iter_child_nodes(tree))
    while stack:
        node = stack.pop()
        if isinstance(node, FunctionNode | ast.ClassDef):
            continue
        if isinstance(node, ast.Import):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module != "__future__":
                names.update(a.asname or a.name for a in node.names if a.name != "*")
        else:
            stack.extend(ast.iter_child_nodes(node))
    return names


def _names_bound_by(import_lines: tuple[str, ...]) -> set[str]:
    names: set[str] = set()
    for line in import_lines:
        for statement in ast.parse(line).body:
            assert isinstance(statement, ast.Import | ast.ImportFrom), line
            names.update(
                a.asname or (a.name.split(".")[0] if isinstance(statement, ast.Import) else a.name)
                for a in statement.names
            )
    return names


def check_imports(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """Every imported name that ast sees read in a chunk's lines has its import listed; anything
    extra comes from a string annotation or a name that is also assigned in those lines."""
    tree = ast.parse(source)
    bound = _bound_by_imports(tree)
    reads: dict[int, set[str]] = {}
    loosely: dict[int, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in bound:
            target = reads if isinstance(node.ctx, ast.Load) else loosely
            target.setdefault(node.lineno, set()).add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for token in re.findall(r"[A-Za-z_]\w*", node.value):
                if token in bound:
                    loosely.setdefault(node.lineno, set()).add(token)
    problems: list[str] = []
    compared = 0
    for chunk in chunks:
        lines = range(chunk.start_line, chunk.end_line + 1)
        expected = set().union(*(reads.get(n, set()) for n in lines))
        allowed = expected.union(*(loosely.get(n, set()) for n in lines))
        listed = _names_bound_by(chunk.imports)
        compared += len(expected)
        where = f"{path}:{chunk.start_line}"
        problems += [f"{where} misses {name}" for name in sorted(expected - listed)]
        problems += [f"{where} lists {name} without a use" for name in sorted(listed - allowed)]
    return compared, problems


# --- calls --------------------------------------------------------------------------------------


def _body_call_lines(tree: ast.Module) -> Counter[int]:
    lines: Counter[int] = Counter()
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Call):
            lines[node.lineno] += 1
        if isinstance(node, FunctionNode | ast.ClassDef):
            stack.extend(node.body)  # not decorators, parameters, return type or bases
        else:
            stack.extend(ast.iter_child_nodes(node))
    return lines


def check_calls(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """The calls found, outside signatures and decorators, are on the lines ast puts them on."""
    expected = _body_call_lines(ast.parse(source))
    found = Counter(call.line for call in FileCalls(parse(source).tree.root_node).calls)
    differences = sorted(set(found.items()) ^ set(expected.items()))
    return sum(expected.values()), [
        f"{path}:{line} found {found[line]}, ast {expected[line]}" for line, _ in differences
    ]


# --- routes -------------------------------------------------------------------------------------

_ROUTE_VERBS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def _route_decorators(function: FunctionNode):
    """(line, method, path) of the route decorators of a function."""
    for decorator in function.decorator_list:
        if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)):
            continue
        name = decorator.func.attr
        if name not in _ROUTE_VERBS | {"websocket", "api_route"}:
            continue
        keywords = {k.arg: k.value for k in decorator.keywords}
        route_path = decorator.args[0] if decorator.args else keywords.get("path")
        if not (isinstance(route_path, ast.Constant) and isinstance(route_path.value, str)):
            continue
        methods = [name.upper()]
        if name == "websocket":
            methods = ["WEBSOCKET"]
        elif name == "api_route":
            given = keywords.get("methods")
            if given is None:
                methods = ["GET"]
            elif isinstance(given, ast.List | ast.Tuple | ast.Set):
                methods = [
                    e.value.upper()
                    for e in given.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value
                ]
        for method in methods:
            yield decorator.lineno, method, route_path.value


def _qualnames(tree: ast.Module) -> dict[ast.AST, str]:
    names: dict[ast.AST, str] = {}
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, FunctionNode | ast.ClassDef):
                names[node] = f"{prefix}{node.name}"
                if isinstance(node, ast.ClassDef):
                    stack.append((f"{names[node]}.", node))
    return names


def check_routes(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """The routes are the route decorators ast sees; each is on the chunk that holds its line and
    on every part of its function, and no chunk has one that is neither in its lines nor its own."""
    tree = ast.parse(source)
    every: set[tuple[int, str, str, str]] = set()
    own: dict[str, set[int]] = {}
    qualnames = _qualnames(tree)
    for node in ast.walk(tree):
        if isinstance(node, FunctionNode):
            for line, method, route_path in _route_decorators(node):
                every.add((line, method, route_path, node.name))
            if node in qualnames:
                own[qualnames[node]] = {line for line, _, _ in _route_decorators(node)}
    found = {(r.line, r.method, r.path, r.handler) for c in chunks for r in c.routes}
    problems = [f"{path}: route {item} on one side only" for item in sorted(found ^ every)]
    for item in every:
        holders = [c for c in chunks if c.start_line <= item[0] <= c.end_line]
        if not any(
            item in {(r.line, r.method, r.path, r.handler) for r in c.routes} for c in holders
        ):
            problems.append(f"{path}:{item[0]} route not on the chunk that holds it")
    for chunk in chunks:
        lines = own.get(chunk.qualname or "", set())
        if chunk.kind in (ChunkKind.FUNCTION, ChunkKind.METHOD):
            missing = lines - {r.line for r in chunk.routes}
            if missing:
                problems.append(
                    f"{path}:{chunk.start_line} part lacks own routes {sorted(missing)}"
                )
        for route in chunk.routes:
            if not chunk.start_line <= route.line <= chunk.end_line and route.line not in lines:
                problems.append(f"{path}:{chunk.start_line} foreign route at {route.line}")
    return len(every), problems


# --- dependencies -------------------------------------------------------------------------------


def _head_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _expected_dependencies(tree: ast.Module):
    """Dependencies as (line, kind, via, target) and, for those in the decorators or the signature
    of a function, the lines by qualified name of that function. The target is the written name
    for a simple one and "*" for anything else."""
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}

    def simple(node: ast.AST | None) -> str:
        return ast.unparse(node) if isinstance(node, ast.Name | ast.Attribute) else "*"

    def owner_of(node: ast.AST) -> ast.AST | None:
        child, parent = node, parents.get(node)
        while parent is not None:
            if isinstance(parent, FunctionNode):
                return None if child in parent.body else parent
            if isinstance(parent, ast.ClassDef):
                return None
            child, parent = parent, parents.get(parent)
        return None

    records: list[tuple[tuple[int, str, str, str], ast.AST | None]] = []
    aliases: dict[str, list[tuple[int, list[tuple[str, str]]]]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _head_name(node.func) in ("Depends", "Security")):
            continue
        kind = _head_name(node.func)
        child, parent, via, annotated = node, parents.get(node), None, None
        while parent is not None:
            if isinstance(parent, ast.keyword) and parent.arg == "dependencies":
                via = "dependencies"
            elif isinstance(parent, ast.Subscript) and _head_name(parent.value) == "Annotated":
                via, annotated = "annotated", parent
            elif isinstance(parent, ast.arguments) and (
                child in parent.defaults or child in parent.kw_defaults
            ):
                via = "default"
            elif isinstance(parent, FunctionNode | ast.ClassDef):
                break
            if via:
                break
            child, parent = parent, parents.get(parent)
        if via is None:
            continue
        keywords = {k.arg: k.value for k in node.keywords}
        argument = node.args[0] if node.args else keywords.get("dependency")
        target = simple(argument) if argument is not None else "*"
        records.append(((node.lineno, kind, via, target), owner_of(node)))
        holder = parents.get(annotated) if annotated is not None else None
        if isinstance(holder, ast.Assign | ast.AnnAssign) and holder.value is annotated:
            targets = holder.targets if isinstance(holder, ast.Assign) else [holder.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                definitions = aliases.setdefault(targets[0].id, [])
                if not definitions or definitions[-1][0] != holder.lineno:
                    definitions.append((holder.lineno, []))
                definitions[-1][1].append((kind, target))
    for function in ast.walk(tree):
        if not isinstance(function, FunctionNode):
            continue
        args = function.args
        every_argument = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
        for argument in filter(None, every_argument):
            for name in ast.walk(argument.annotation) if argument.annotation else ():
                if isinstance(name, ast.Name) and name.id in aliases:
                    definitions = sorted(aliases[name.id], key=lambda item: item[0])
                    chosen = [d for d in definitions if d[0] <= name.lineno][-1:] or definitions[:1]
                    for kind, _ in chosen[0][1]:
                        records.append(((name.lineno, kind, "alias", "*"), function))
    qualnames = _qualnames(tree)
    own: dict[str, set[int]] = {}
    for (line, *_), function in records:
        if function in qualnames:
            own.setdefault(qualnames[function], set()).add(line)
    return {record for record, _ in records}, own


def check_dependencies(path: str, source: bytes, chunks: tuple[Chunk, ...]) -> Outcome:
    """The dependencies are the Depends/Security calls ast sees in the four recognised places, with
    the same targets; each is on the chunk that holds it and on every part of its function."""
    expected, own = _expected_dependencies(ast.parse(source))

    def key(dependency) -> tuple[int, str, str]:
        return (dependency.line, dependency.kind.value, dependency.via.value)

    found = {key(d) for c in chunks for d in c.dependencies}
    wanted = {record[:3] for record in expected}
    problems = [f"{path}: dependency {item} on one side only" for item in sorted(found ^ wanted)]
    targets: dict[tuple[int, str, str], set[str | None]] = {}
    for chunk in chunks:
        for dependency in chunk.dependencies:
            targets.setdefault(key(dependency), set()).add(dependency.target)
    for line, kind, via, target in expected:
        if target != "*" and target not in targets.get((line, kind, via), set()):
            problems.append(f"{path}:{line} target {target!r} not found")
        holders = [c for c in chunks if c.start_line <= line <= c.end_line]
        if not any((line, kind, via) in {key(d) for d in c.dependencies} for c in holders):
            problems.append(f"{path}:{line} dependency not on the chunk that holds it")
    for chunk in chunks:
        lines = own.get(chunk.qualname or "", set())
        if chunk.kind in (ChunkKind.FUNCTION, ChunkKind.METHOD):
            missing = lines - {d.line for d in chunk.dependencies}
            if missing:
                problems.append(
                    f"{path}:{chunk.start_line} part lacks own dependencies {sorted(missing)}"
                )
        for dependency in chunk.dependencies:
            inside = chunk.start_line <= dependency.line <= chunk.end_line
            if not inside and dependency.line not in lines:
                problems.append(f"{path}:{chunk.start_line} foreign dependency {dependency.line}")
    return len(expected), problems


# --- running them -------------------------------------------------------------------------------

CHECKS: dict[str, tuple[str, Callable[[str, bytes, tuple[Chunk, ...]], Outcome]]] = {
    "parse": ("Python and tree-sitter agree on which files are valid", check_parse),
    "definitions": (
        "functions, methods and classes have exactly the chunk units ast finds",
        check_definitions,
    ),
    "conditional_definitions": (
        "definitions inside if/try/with are listed in defined_names, no others",
        check_conditional_definitions,
    ),
    "line_ranges": (
        "a definition's chunks start at its first decorator and end at its last line",
        check_line_ranges,
    ),
    "docstrings": ("docstrings equal ast.get_docstring, module docstrings too", check_docstrings),
    "imports": (
        "every import used in a chunk's lines is listed, none without a use",
        check_imports,
    ),
    "calls": (
        "calls outside signatures and decorators are on the lines ast puts them on",
        check_calls,
    ),
    "routes": (
        "route decorators, with the chunk that holds each and the unit's parts",
        check_routes,
    ),
    "dependencies": (
        "Depends/Security calls and targets, with the chunk that holds each and the unit's parts",
        check_dependencies,
    ),
}


def run_checks(
    sources: Mapping[str, bytes], chunks: Mapping[str, tuple[Chunk, ...]]
) -> list[CheckResult]:
    """Run every check on every file; `chunks` holds the chunks of each path in `sources`."""
    results = []
    for name, (what, check) in CHECKS.items():
        compared = 0
        mismatches: list[str] = []
        for path, source in sources.items():
            count, problems = check(path, source, chunks[path])
            compared += count
            mismatches += problems
        results.append(CheckResult(name, what, compared, mismatches))
    return results
