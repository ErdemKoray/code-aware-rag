"""What the Python adapter and its extractors read off a file (decisions D2 to D12 of sprint 06).

A file is parsed twice: by tree-sitter, which cuts the chunks and copes with broken code, and by
Python's `ast`, which gives what chunks do not carry: every import statement (a chunk lists only the
module-level ones it uses), the names of aliases, and where a definition inside an if or a try is.
"""

import ast
import warnings
from collections.abc import Iterator
from dataclasses import dataclass

from tree_sitter import Node

from coderag.adapters.python.modules import absolute_module
from coderag.adapters.records import Import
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


@dataclass(frozen=True, slots=True)
class PythonFile:
    """A parsed file: what an extractor of the Python adapter is given."""

    path: str
    source: bytes
    root: Node  # of tree-sitter
    has_error: bool  # as tree-sitter sees it
    tree: ast.Module | None  # None when it is not valid Python


def parse_file(source: bytes, path: str) -> PythonFile:
    result = parse(source)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # an odd escape in somebody else's code
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        tree = None
    return PythonFile(path, source, result.tree.root_node, result.has_error, tree)


# --- names in expressions -------------------------------------------------------------------------


def dotted_name(node: ast.AST) -> str | None:
    """`a.b.c` for a name or an attribute chain on a name; None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        return None if base is None else f"{base}.{node.attr}"
    return None


def dotted_names(node: ast.AST | None) -> Iterator[tuple[str, int]]:
    """The names and attribute chains inside an expression, with their lines."""
    stack = [node] if node is not None else []
    while stack:
        current = stack.pop()
        dotted = dotted_name(current)
        if dotted is not None:
            yield dotted, current.lineno  # type: ignore[attr-defined]
        else:
            stack.extend(ast.iter_child_nodes(current))


def bases_of(signature: str) -> list[ast.expr]:
    """The base classes written in a class signature such as `class A(B, m.C, metaclass=M):`."""
    try:
        node = ast.parse(f"{signature}\n    pass").body[0]
    except (SyntaxError, ValueError, IndexError):
        return []
    return node.bases if isinstance(node, ast.ClassDef) else []


# --- definitions ----------------------------------------------------------------------------------


def _sub_bodies(statement: ast.stmt) -> list[list[ast.stmt]]:
    bodies = [
        b for field in ("body", "orelse", "finalbody") if (b := getattr(statement, field, None))
    ]
    bodies += [handler.body for handler in getattr(statement, "handlers", ())]
    bodies += [case.body for case in getattr(statement, "cases", ())]
    return bodies


def conditional_spans(tree: ast.Module) -> dict[str, list[tuple[int, int]]]:
    """Qualified name -> (first line, last line) of the definitions inside module-level or
    class-level if/try/with/..., which have no chunk of their own."""
    spans: dict[str, list[tuple[int, int]]] = {}
    stack: list[tuple[list[ast.stmt], str, bool]] = [(tree.body, "", False)]
    while stack:
        body, prefix, conditional = stack.pop()
        for statement in body:
            if isinstance(statement, FunctionNode | ast.ClassDef):
                name = f"{prefix}{statement.name}"
                if conditional:
                    first = min([statement.lineno, *(d.lineno for d in statement.decorator_list)])
                    spans.setdefault(name, []).append((first, statement.end_lineno or first))
                elif isinstance(statement, ast.ClassDef):
                    stack.append((statement.body, f"{name}.", False))
            elif isinstance(statement, _COMPOUND):
                stack += [(inner, prefix, True) for inner in _sub_bodies(statement)]
    return spans


def function_nodes(tree: ast.Module) -> Iterator[tuple[str, FunctionNode]]:
    """(qualified name, node) of the functions and methods that are symbols: module level and
    class bodies, not under an if/try and not inside another function."""
    stack: list[tuple[list[ast.stmt], str]] = [(tree.body, "")]
    while stack:
        body, prefix = stack.pop()
        for statement in body:
            if isinstance(statement, FunctionNode):
                yield f"{prefix}{statement.name}", statement
            elif isinstance(statement, ast.ClassDef):
                stack.append((statement.body, f"{prefix}{statement.name}."))


def arguments_of(function: FunctionNode) -> list[ast.arg]:
    args = function.args
    found = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return [argument for argument in found if argument is not None]


def declared_names(function: FunctionNode) -> frozenset[str]:
    """Parameters, nested definitions and assigned names of a function."""
    names = {argument.arg for argument in arguments_of(function)}
    for node in ast.walk(function):
        if node is not function and isinstance(node, FunctionNode | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return frozenset(names)


def module_variables(tree: ast.Module) -> frozenset[str]:
    """Names assigned at module level of a file."""
    names: set[str] = set()
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        else:
            continue
        names.update(
            node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name)
        )
    return frozenset(names)


def annotated_names(tree: ast.Module) -> list[tuple[str, int, int]]:
    """(name, first line, last line) of the module-level names that stand for an `Annotated[...]`:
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
        head = dotted_name(value.value)
        if head is not None and head.rpartition(".")[2] == "Annotated":
            found.append((target.id, statement.lineno, statement.end_lineno or statement.lineno))
    return found


# --- imports --------------------------------------------------------------------------------------


def imports_of(path: str, tree: ast.Module) -> list[Import]:
    """Every import statement of a file, anywhere in it.

    The scope of an import is the qualified name of the symbol it is in; imports at module
    level (also under if/try) have none, and neither do those in a conditional definition.
    """
    found: list[Import] = []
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
                    found.append(
                        Import(path, scope, name, alias.name, None, 0, statement.lineno, alias.name)
                    )
            elif isinstance(statement, ast.ImportFrom):
                if statement.module == "__future__":
                    continue
                module = absolute_module(path, statement.module or "", statement.level)
                written = "." * statement.level + (statement.module or "")
                for alias in statement.names:
                    if alias.name == "*":
                        continue
                    found.append(
                        Import(
                            path,
                            scope,
                            alias.asname or alias.name,
                            module,
                            alias.name,
                            statement.level,
                            statement.lineno,
                            written,
                        )
                    )
            elif isinstance(statement, ast.ClassDef):
                if direct and not in_function:
                    qualname = f"{prefix}{statement.name}"
                    stack.append((statement.body, qualname, f"{qualname}.", True, False))
                else:
                    stack.append((statement.body, scope, prefix, False, in_function))
            elif isinstance(statement, FunctionNode):
                inner_scope = f"{prefix}{statement.name}" if direct and not in_function else scope
                stack.append((statement.body, inner_scope, prefix, False, True))
            elif isinstance(statement, _COMPOUND):
                stack += [
                    (inner, scope, prefix, False, in_function) for inner in _sub_bodies(statement)
                ]
    found.sort(key=lambda row: (row.line, row.name))
    return found
