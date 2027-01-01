"""The adapter of Python, `python-ast`: the reference of the adapter contract (S25).

`read` makes the chunks and symbols of a file and lists the names it uses; frameworks are left to
the extractors. `link` is in `adapters.python.link`.
"""

import ast
import bisect
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace

from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.adapters.python.expressions import read_values
from coderag.adapters.python.fastapi import FastApiExtractor
from coderag.adapters.python.link import PythonNotes, link_project
from coderag.adapters.python.modules import module_name
from coderag.adapters.python.sql import SqlExtractor
from coderag.adapters.python.syntax import (
    PythonFile,
    annotated_names,
    bases_of,
    conditional_spans,
    declared_names,
    dotted_name,
    function_nodes,
    imports_of,
    module_variables,
    parse_file,
)
from coderag.adapters.records import (
    MODULE,
    Extracted,
    Fact,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
    number_facts,
    symbol_id,
)
from coderag.chunking.calls import FileCalls
from coderag.chunking.chunker import chunk_tree
from coderag.chunking.model import Chunk, ChunkKind

_SYMBOL_KIND = {
    ChunkKind.FUNCTION: SymbolKind.FUNCTION,
    ChunkKind.METHOD: SymbolKind.METHOD,
    ChunkKind.CLASS: SymbolKind.CLASS,
    ChunkKind.CLASS_HEADER: SymbolKind.CLASS,
}
_FUNCTIONS = (SymbolKind.FUNCTION, SymbolKind.METHOD)


class PythonAdapter:
    name = "python-ast"
    version = 2  # imports that start from a folder of the repository
    contract = "1.4"
    language = "python"
    grammars = ("tree-sitter-python",)

    def __init__(self, extractors: Sequence[Extractor] | None = None) -> None:
        self.extractors: tuple[Extractor, ...] = (
            (FastApiExtractor(), SqlExtractor()) if extractors is None else tuple(extractors)
        )

    def claims(self, path: str) -> bool:
        return path.endswith(".py")

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        file = parse_file(source, path)
        found: list[Extracted] = []
        notes = {}
        for extractor in self.extractors:
            extraction = extractor.extract(file)
            found += extraction.facts
            if extraction.notes:
                notes[extractor.name] = extraction.notes
        found.sort(key=lambda item: item.fact.location.start_line)  # stable: each in its order

        calls = FileCalls(file.root)
        chunks, declared = chunk_tree(
            source, path, file.root, file.has_error, options.max_chunk_bytes, calls, found
        )
        symbols = _symbols(file, chunks, found)
        owners = _Owners(symbols)
        facts, order = _own_facts(found, chunks, declared, owners)
        notes[self.name] = _notes(file, symbols, facts)
        return FileReading(
            path=path,
            adapter=self.name,
            module=module_name(path),
            chunks=tuple(
                replace(chunk, facts=tuple(facts[index] for index in indexes)) if indexes else chunk
                for chunk, indexes in zip(chunks, declared, strict=True)
            ),
            symbols=symbols,
            imports=tuple(imports_of(path, file.tree)) if file.tree is not None else (),
            references=(*_calls(chunks, calls, owners), *_bases(symbols)),
            facts=tuple(facts[index] for index in order),
            notes=notes,
        )

    def link(self, project: Project) -> Links:
        return link_project(project, self.name, self.extractors)


# --- symbols --------------------------------------------------------------------------------------


def _unit_end(chunks: Sequence[Chunk], index: int) -> int:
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


def _symbols(
    file: PythonFile, chunks: Sequence[Chunk], found: Sequence[Extracted]
) -> tuple[Symbol, ...]:
    """The definitions of a file: the file itself, what its chunks define, and the module-level
    names that stand for a type with facts in it."""

    def symbol(
        qualname: str, kind: SymbolKind, lines: tuple[int, int], chunk: Chunk | None = None
    ) -> Symbol:
        return Symbol(
            id="",
            path=file.path,
            qualname=qualname,
            kind=kind,
            start_line=lines[0],
            end_line=lines[1],
            signature=chunk.signature if chunk else None,
            docstring=chunk.docstring if chunk else None,
            decorators=chunk.decorators if chunk else (),
            chunk_id=chunk.id if chunk else None,
        )

    document = next(
        (c.docstring for c in chunks if c.kind is ChunkKind.MODULE and c.docstring), None
    )
    module = symbol(MODULE, SymbolKind.MODULE, (1, file.source.count(b"\n") + 1))
    made = [replace(module, docstring=document)]
    spans = conditional_spans(file.tree) if file.tree is not None else {}
    for index, chunk in enumerate(chunks):
        if chunk.part == 1 and chunk.kind in _SYMBOL_KIND:
            lines = (chunk.start_line, _unit_end(chunks, index))
            made.append(symbol(chunk.qualname or "", _SYMBOL_KIND[chunk.kind], lines, chunk))
        for name in chunk.defined_names:
            known = spans.get(name)
            lines = known.pop(0) if known else (chunk.start_line, chunk.end_line)
            made.append(symbol(name, SymbolKind.CONDITIONAL, lines))
    declared_on = [item.fact.location.start_line for item in found]
    for name, first, last in annotated_names(file.tree) if file.tree is not None else ():
        if bisect.bisect_left(declared_on, first) < bisect.bisect_right(declared_on, last):
            made.append(symbol(name, SymbolKind.ALIAS, (first, last)))
    return _with_ids(made)


def _with_ids(symbols: list[Symbol]) -> tuple[Symbol, ...]:
    by_name: dict[str, list[int]] = defaultdict(list)
    for index, symbol in enumerate(symbols):
        by_name[symbol.qualname].append(index)
    for qualname, indexes in by_name.items():
        indexes.sort(key=lambda index: symbols[index].start_line)
        for occurrence, index in enumerate(indexes, start=1):
            symbol = symbols[index]
            symbols[index] = replace(symbol, id=symbol_id(symbol.path, qualname, occurrence))
    return tuple(symbols)


class _Owners:
    """Which symbol a chunk belongs to."""

    def __init__(self, symbols: Sequence[Symbol]) -> None:
        self._by_name: dict[str, list[Symbol]] = defaultdict(list)
        for symbol in symbols:
            self._by_name[symbol.qualname].append(symbol)

    def of(self, chunk: Chunk) -> Symbol:
        """The chunk's definition, the class for class-level code, the file's `<module>` symbol for
        module-level code."""
        found = self._by_name.get(chunk.qualname or MODULE, [])
        for symbol in found:
            if symbol.start_line <= chunk.start_line <= symbol.end_line:
                return symbol
        return found[-1] if found else self._by_name[MODULE][0]


# --- facts and references -------------------------------------------------------------------------


def _own_facts(
    found: Sequence[Extracted],
    chunks: Sequence[Chunk],
    declared: Sequence[tuple[int, ...]],
    owners: _Owners,
) -> tuple[dict[int, Fact], list[int]]:
    """The facts with their owners and ids, by index, and the indexes in the order of the chunks.
    A fact belongs to the symbol of the first chunk that holds it."""
    owned: dict[int, Fact] = {}
    for chunk, indexes in zip(chunks, declared, strict=True):
        for index in indexes:
            if index not in owned:
                owned[index] = replace(found[index].fact, owner=owners.of(chunk).id)
    in_source = sorted(owned)
    numbered = number_facts(owned[index] for index in in_source)
    return dict(zip(in_source, numbered, strict=True)), list(owned)


def _calls(chunks: Sequence[Chunk], calls: FileCalls, owners: _Owners) -> list[Reference]:
    """What each symbol calls: a callee it uses several times is listed once."""
    made: dict[tuple[str, str], Reference] = {}
    if not any(chunk.calls for chunk in chunks):
        return []
    found = calls.calls
    lines = [call.line for call in found]
    for chunk in chunks:
        if not chunk.calls:
            continue
        caller = owners.of(chunk).id
        first = bisect.bisect_left(lines, chunk.start_line)
        last = bisect.bisect_right(lines, chunk.end_line)
        for call in found[first:last]:
            if (caller, call.name) not in made:
                made[caller, call.name] = Reference(
                    kind=ReferenceKind.CALL,
                    owner=caller,
                    ref=Ref(call.name),
                    line=call.line,
                    text=call.name,
                    hint=call.category.value,
                )
    return list(made.values())


def _bases(symbols: Sequence[Symbol]) -> list[Reference]:
    made = []
    for symbol in symbols:
        if symbol.kind is not SymbolKind.CLASS or symbol.signature is None:
            continue
        for position, base in enumerate(bases_of(symbol.signature)):
            text = ast.unparse(base)
            dotted = dotted_name(base.value if isinstance(base, ast.Subscript) else base)
            made.append(
                Reference(
                    kind=ReferenceKind.BASE,
                    owner=symbol.id,
                    ref=Ref(dotted if dotted is not None else text),
                    line=symbol.start_line,
                    text=text,
                    hint=None if dotted is not None else "expression",
                    position=position,
                )
            )
    return made


def _notes(file: PythonFile, symbols: Sequence[Symbol], facts: dict[int, Fact]) -> PythonNotes:
    """What tells a name of the file's own from an unknown one, for the owners of facts."""
    if file.tree is None:
        return PythonNotes()
    scopes = read_values(file.tree).scopes
    if not facts:
        return PythonNotes(scopes=scopes)
    wanted = {fact.owner for fact in facts.values()}
    functions = [s for s in symbols if s.id in wanted and s.kind in _FUNCTIONS]
    by_place = {(s.qualname, s.start_line): s.id for s in functions}
    local = {}
    for qualname, function in function_nodes(file.tree) if functions else ():
        first = min([function.lineno, *(d.lineno for d in function.decorator_list)])
        owner = by_place.get((qualname, first))
        if owner is not None:
            local.setdefault(owner, declared_names(function))
    return PythonNotes(module_variables(file.tree), local, scopes)
