"""Chunk every indexed file of the pinned FastAPI clone and check the guarantees.

The clone lives in data/repos/ (gitignored), so these tests skip themselves when it is
missing, e.g. in CI.
"""

import ast
import re
from collections import Counter
from dataclasses import dataclass

import pytest
from tree_sitter import Node

from coderag.chunking.calls import FileCalls
from coderag.chunking.chunker import chunk_source
from coderag.chunking.model import Chunk, ChunkKind
from coderag.config import Settings
from coderag.parsing.python import line_range, parse
from coderag.scan import scan


@dataclass(frozen=True)
class ChunkedRepo:
    limit: int
    sources: dict[str, bytes]
    chunks: dict[str, tuple[Chunk, ...]]

    def all_chunks(self) -> list[Chunk]:
        return [chunk for chunks in self.chunks.values() for chunk in chunks]


@pytest.fixture(scope="module")
def repo() -> ChunkedRepo:
    settings = Settings()
    root = settings.fastapi_repo_path
    if not root.is_dir():
        pytest.skip(f"FastAPI clone not found at {root}")
    included = scan(root, settings.max_file_size_bytes).included
    sources = {file.path: (root / file.path).read_bytes() for file in included}
    limit = settings.max_chunk_bytes
    chunks = {path: chunk_source(source, path, limit) for path, source in sources.items()}
    return ChunkedRepo(limit, sources, chunks)


def test_there_is_something_to_check(repo):
    assert len(repo.sources) > 0
    assert len(repo.all_chunks()) > len(repo.sources)


def test_every_non_blank_line_is_in_exactly_one_chunk(repo):
    problems = []
    for path, source in repo.sources.items():
        lines = source.split(b"\n")
        owners = Counter(
            number
            for chunk in repo.chunks[path]
            for number in range(chunk.start_line, chunk.end_line + 1)
        )
        for number, line in enumerate(lines, start=1):
            if owners[number] > 1 or (line.strip() and owners[number] == 0):
                problems.append(f"{path}:{number} is in {owners[number]} chunks")
    assert problems == []


def test_chunk_text_is_exactly_the_cited_lines(repo):
    for path, source in repo.sources.items():
        lines = source.split(b"\n")
        for chunk in repo.chunks[path]:
            cited = b"\n".join(lines[chunk.start_line - 1 : chunk.end_line])
            assert chunk.text.encode("utf-8") == cited, f"{path}:{chunk.start_line}"


def test_no_chunk_is_over_the_limit(repo):
    over = [
        f"{c.path}:{c.start_line} {c.size_bytes} B"
        for c in repo.all_chunks()
        if c.size_bytes > repo.limit and c.start_line != c.end_line
    ]
    assert over == []


def test_ids_are_unique_across_the_repository(repo):
    ids = Counter(chunk.id for chunk in repo.all_chunks())

    assert [chunk_id for chunk_id, count in ids.items() if count > 1] == []


def test_no_file_is_flagged_with_syntax_errors(repo):
    assert [c.path for c in repo.all_chunks() if c.has_error] == []


def test_parts_of_a_split_unit_are_consecutive_and_complete(repo):
    for path, chunks in repo.chunks.items():
        expected: tuple[ChunkKind, str | None, int, int] | None = None
        for chunk in chunks:
            if expected is not None:
                assert (chunk.kind, chunk.qualname, chunk.part, chunk.part_count) == expected, path
            else:
                assert chunk.part == 1, f"{path}:{chunk.start_line}"
            expected = None
            if chunk.part < chunk.part_count:
                expected = (chunk.kind, chunk.qualname, chunk.part + 1, chunk.part_count)
        assert expected is None, path


def test_chunking_twice_gives_the_same_result(repo):
    for path, source in repo.sources.items():
        assert chunk_source(source, path, repo.limit) == repo.chunks[path]


def unwrap(node: Node) -> Node:
    if node.type == "decorated_definition":
        return node.child_by_field_name("definition")
    return node


def expected_units(root: Node) -> Counter[tuple[ChunkKind, str]]:
    """Module-level functions and the methods of module-level classes, found independently."""
    expected: Counter[tuple[ChunkKind, str]] = Counter()
    for node in root.named_children:
        node = unwrap(node)
        if node.type == "function_definition":
            expected[ChunkKind.FUNCTION, node.child_by_field_name("name").text.decode()] += 1
        elif node.type == "class_definition":
            class_name = node.child_by_field_name("name").text.decode()
            for member in node.child_by_field_name("body").named_children:
                member = unwrap(member)
                if member.type == "function_definition":
                    name = member.child_by_field_name("name").text.decode()
                    expected[ChunkKind.METHOD, f"{class_name}.{name}"] += 1
    return expected


def test_every_function_and_method_has_its_own_chunk(repo):
    for path, source in repo.sources.items():
        found = Counter(
            (chunk.kind, chunk.qualname)
            for chunk in repo.chunks[path]
            if chunk.kind in (ChunkKind.FUNCTION, ChunkKind.METHOD) and chunk.part == 1
        )
        assert found == expected_units(parse(source).tree.root_node), path


DEFINITION_KINDS = (ChunkKind.FUNCTION, ChunkKind.METHOD, ChunkKind.CLASS, ChunkKind.CLASS_HEADER)


def test_signatures_are_one_line_definitions_and_only_definitions_have_them(repo):
    problems = []
    for chunk in repo.all_chunks():
        where = f"{chunk.path}:{chunk.start_line}"
        if chunk.kind not in DEFINITION_KINDS:
            if chunk.signature is not None or chunk.decorators:
                problems.append(f"{where} {chunk.kind} has a signature")
            continue
        signature = chunk.signature or ""
        keyword = "class " if chunk.kind in (ChunkKind.CLASS, ChunkKind.CLASS_HEADER) else ""
        starts = signature.startswith(keyword or ("def ", "async def "))
        if not (starts and signature.endswith(":") and "\n" not in signature):
            problems.append(f"{where} bad signature {signature[:60]!r}")
        if len(signature.encode()) > 3_000:
            problems.append(f"{where} signature of {len(signature)} bytes")
    assert problems == []


def test_signature_and_decorators_are_the_same_on_every_part_of_a_unit(repo):
    for path, chunks in repo.chunks.items():
        first = None
        for chunk in chunks:
            if chunk.part == 1:
                first = chunk
            if chunk.part_count > 1:
                assert first is not None
                assert (chunk.signature, chunk.decorators) == (first.signature, first.decorators), (
                    f"{path}:{chunk.start_line}"
                )


def test_decorators_match_the_decorator_lines_of_the_text(repo):
    """Counted from the text, independently of the syntax tree."""
    for chunk in repo.all_chunks():
        if chunk.kind not in DEFINITION_KINDS or chunk.part != 1:
            continue
        at_lines = 0
        for line in chunk.text.split("\n"):
            stripped = line.lstrip()
            if stripped.startswith(("def ", "async def ", "class ")):
                break
            at_lines += stripped.startswith("@")
        assert len(chunk.decorators) == at_lines, f"{chunk.path}:{chunk.start_line}"


def expected_docstrings(tree: ast.Module) -> dict[str, str | None]:
    """Docstrings by qualified name, from Python's own parser: module-level functions and
    classes, and what is defined directly in their bodies."""
    found: dict[str, str | None] = {}
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                name = f"{prefix}{node.name}"
                found[name] = ast.get_docstring(node) or None
                if isinstance(node, ast.ClassDef):
                    stack.append((f"{name}.", node))
    return found


def test_docstrings_match_python_s_own_parser(repo):
    problems = []
    for path, source in repo.sources.items():
        tree = ast.parse(source)
        expected = expected_docstrings(tree)
        for chunk in repo.chunks[path]:
            if chunk.kind in DEFINITION_KINDS and chunk.qualname in expected:
                if chunk.docstring != expected[chunk.qualname]:
                    problems.append(f"{path}:{chunk.start_line} {chunk.qualname}")
            elif chunk.kind is not ChunkKind.MODULE and chunk.docstring is not None:
                problems.append(f"{path}:{chunk.start_line} unexpected docstring")
        holders = {c.docstring for c in repo.chunks[path] if c.kind is ChunkKind.MODULE} - {None}
        assert holders == ({ast.get_docstring(tree)} - {None}), path
    assert problems == []


def bound_by_imports(tree: ast.Module) -> set[str]:
    """Names bound by imports outside functions and classes, from Python's own parser."""
    names: set[str] = set()
    stack: list[ast.AST] = list(ast.iter_child_nodes(tree))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        if isinstance(node, ast.Import):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module != "__future__":
                names.update(a.asname or a.name for a in node.names if a.name != "*")
        else:
            stack.extend(ast.iter_child_nodes(node))
    return names


def names_bound_by(import_lines: tuple[str, ...]) -> set[str]:
    names: set[str] = set()
    for line in import_lines:
        for statement in ast.parse(line).body:
            assert isinstance(statement, ast.Import | ast.ImportFrom), line
            names.update(
                a.asname or (a.name.split(".")[0] if isinstance(statement, ast.Import) else a.name)
                for a in statement.names
            )
    return names


def test_imports_cover_every_use_python_s_parser_sees(repo):
    """Every name that ast reads in a chunk's lines has its import listed; anything extra
    comes from a string annotation or a name that is also assigned there."""
    missed: list[str] = []
    extra: list[str] = []
    for path, source in repo.sources.items():
        tree = ast.parse(source)
        bound = bound_by_imports(tree)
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
        for chunk in repo.chunks[path]:
            lines = range(chunk.start_line, chunk.end_line + 1)
            expected = set().union(*(reads.get(n, set()) for n in lines))
            allowed = expected.union(*(loosely.get(n, set()) for n in lines))
            listed = names_bound_by(chunk.imports)
            where = f"{path}:{chunk.start_line}"
            missed += [f"{where} {name}" for name in sorted(expected - listed)]
            extra += [f"{where} {name}" for name in sorted(listed - allowed)]
    assert missed == []
    assert extra == []


def body_call_lines(tree: ast.Module) -> Counter[int]:
    """Lines of the calls outside signatures and decorators, from Python's own parser."""
    lines: Counter[int] = Counter()
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Call):
            lines[node.lineno] += 1
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            stack.extend(node.body)  # not decorators, parameters, return type or bases
        else:
            stack.extend(ast.iter_child_nodes(node))
    return lines


def test_calls_are_the_ones_python_s_parser_sees(repo):
    problems = []
    for path, source in repo.sources.items():
        expected = body_call_lines(ast.parse(source))
        found = Counter(call.line for call in FileCalls(parse(source).tree.root_node).calls)
        if found != expected:
            lines = sorted(set(found.items()) ^ set(expected.items()))[:5]
            problems.append(f"{path}: {lines}")
    assert problems == []


def test_calls_on_chunks_are_one_line_names_without_repeats(repo):
    for chunk in repo.all_chunks():
        assert len(set(chunk.calls)) == len(chunk.calls), f"{chunk.path}:{chunk.start_line}"
        assert all(name and not any(c.isspace() for c in name) for name in chunk.calls), (
            f"{chunk.path}:{chunk.start_line}"
        )


ROUTE_VERBS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def route_decorators(function: ast.FunctionDef | ast.AsyncFunctionDef):
    """(line, method, path) of the route decorators of a function, by Python's own parser."""
    for decorator in function.decorator_list:
        if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)):
            continue
        name = decorator.func.attr
        if name not in ROUTE_VERBS | {"websocket", "api_route"}:
            continue
        keywords = {k.arg: k.value for k in decorator.keywords}
        path = decorator.args[0] if decorator.args else keywords.get("path")
        if not (isinstance(path, ast.Constant) and isinstance(path.value, str)):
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
            yield decorator.lineno, method, path.value


def expected_routes(tree: ast.Module):
    """(all routes as (line, method, path, handler), own route lines by qualified name)."""
    every: set[tuple[int, str, str, str]] = set()
    own: dict[str, set[int]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for line, method, path in route_decorators(node):
                every.add((line, method, path, node.name))
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                own[f"{prefix}{node.name}"] = {line for line, _, _ in route_decorators(node)}
            elif isinstance(node, ast.ClassDef):
                stack.append((f"{prefix}{node.name}.", node))
    return every, own


def test_routes_are_the_ones_python_s_parser_sees(repo):
    problems = []
    for path, source in repo.sources.items():
        every, own = expected_routes(ast.parse(source))
        found = {(r.line, r.method, r.path, r.handler) for c in repo.chunks[path] for r in c.routes}
        if found != every:
            problems.append(f"{path}: {sorted(found ^ every)[:3]}")
        for line, method, route_path, handler in every:
            holders = [c for c in repo.chunks[path] if c.start_line <= line <= c.end_line]
            ok = any(
                (line, method, route_path, handler)
                in {(r.line, r.method, r.path, r.handler) for r in c.routes}
                for c in holders
            )
            if not ok:
                problems.append(f"{path}:{line} not on the chunk that holds it")
        for chunk in repo.chunks[path]:
            lines = own.get(chunk.qualname or "", set())
            if chunk.kind in (ChunkKind.FUNCTION, ChunkKind.METHOD):
                missing = lines - {r.line for r in chunk.routes}
                if missing:
                    problems.append(f"{path}:{chunk.start_line} part lacks own routes {missing}")
            for route in chunk.routes:
                inside = chunk.start_line <= route.line <= chunk.end_line
                if not inside and route.line not in lines:
                    problems.append(f"{path}:{chunk.start_line} foreign route at {route.line}")
    assert problems == []


def test_parameters_that_fit_are_never_cut_in_half(repo):
    cut = []
    for path, source in repo.sources.items():
        part_starts = {c.start_line for c in repo.chunks[path] if c.part > 1}
        if not part_starts:
            continue
        stack = [parse(source).tree.root_node]
        while stack:
            node = stack.pop()
            stack.extend(node.named_children)
            if node.type != "parameters":
                continue
            for parameter in node.named_children:
                first, last = line_range(parameter)
                fits = parameter.end_byte - parameter.start_byte < repo.limit // 2
                inside = [line for line in part_starts if first < line <= last]
                if fits and inside:
                    cut.append(f"{path}:{first} cut at {inside}")
    assert cut == []
