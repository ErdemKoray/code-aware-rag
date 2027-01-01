"""Linking a Python project: every name of its readings tied to a definition, or to the reason why
not (decisions D5 to D12 of sprint 06; behind the adapter contract since S25).

The rules are Python's and know no framework: a name in a fact is resolved the same way whichever
extractor found it. What an extractor alone can derive from several files it derives itself
(`Extractor.link`), with this linker's help.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from coderag.adapters.contract import Extractor, FileReading, Links, Project
from coderag.adapters.python.evaluate import Evaluator
from coderag.adapters.python.expressions import FileValues, Scope, Site
from coderag.adapters.python.modules import ModuleMap, from_their_roots
from coderag.adapters.python.resolve import Resolver, Target
from coderag.adapters.records import (
    MODULE,
    Endpoint,
    Fact,
    Import,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
    number_facts,
)
from coderag.chunking.calls import CallCategory

_NAME = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")
_FUNCTIONS = (SymbolKind.FUNCTION, SymbolKind.METHOD)


@dataclass(frozen=True, slots=True)
class PythonNotes:
    """What the adapter wants to find again of a file when it links."""

    variables: frozenset[str] = frozenset()  # assigned at module level
    # The id of a function that owns a fact -> the names it declares: its parameters, the functions
    # and classes defined in it (which are no symbols) and the names it assigns.
    local: Mapping[str, frozenset[str]] = field(default_factory=dict)
    scopes: tuple[Scope, ...] = ()  # what its names are set to


class PythonLinker:
    """The names of one project. It is made anew for every link and keeps nothing else."""

    def __init__(self, readings: Iterable[FileReading], adapter: str) -> None:
        self.readings: Sequence[FileReading] = sorted(readings, key=lambda reading: reading.path)
        self.facts: Sequence[Fact] = ()
        self._notes: dict[str, PythonNotes] = {
            reading.path: reading.notes.get(adapter, PythonNotes()) for reading in self.readings
        }
        # path -> qualified name -> definitions of that name, in the order of the reading.
        self._symbols: dict[str, dict[str, list[Symbol]]] = {}
        self._by_id: dict[str, Symbol] = {}
        for reading in self.readings:
            by_name = self._symbols.setdefault(reading.path, {})
            for symbol in reading.symbols:
                by_name.setdefault(symbol.qualname, []).append(symbol)
                self._by_id[symbol.id] = symbol
        self.modules = ModuleMap(reading.path for reading in self.readings)
        written = (row for reading in self.readings for row in reading.imports)
        rows = from_their_roots(self.modules, written)
        self.imports = tuple(replace(row, target_path=self._file_of(row)) for row in rows)
        self.resolver = Resolver(self.modules, self._symbols, self.imports)
        self.bases = tuple(self._link_bases())  # before anything that looks up a member

    # --- what an extractor may ask ----------------------------------------------------------------

    def named(self, path: str, qualname: str) -> Sequence[Symbol]:
        return self._symbols.get(path, {}).get(qualname, ())

    def symbol(self, symbol_id: str) -> Symbol:
        return self._by_id[symbol_id]

    def symbol_at(self, path: str, line: int, end_line: int) -> Symbol:
        """The innermost definition that holds some lines, else the file."""
        found = self._symbols[path][MODULE][0]
        for symbols in self._symbols[path].values():
            for symbol in symbols:
                if symbol.start_line <= line <= end_line <= symbol.end_line and (
                    found.qualname == MODULE
                    or symbol.end_line - symbol.start_line < found.end_line - found.start_line
                ):
                    found = symbol
        return found

    def evaluator(self, sites: Mapping[str, tuple[Site, ...]]) -> Evaluator:
        """What the expressions of the project are worth. `sites` are the calls an extractor kept,
        by file: only through them it is known what a function is given."""
        files = {
            path: FileValues(note.scopes, sites.get(path, ()))
            for path, note in self._notes.items()
            if note.scopes
        }
        return Evaluator(files, self.modules, self.imports)

    def resolve(self, path: str, scope: str | None, name: str) -> Ref:
        return self.resolver.resolve(path, scope, name).ref(name)

    # --- imports ----------------------------------------------------------------------------------

    def _file_of(self, row: Import) -> str | None:
        """The file of the project that an import brings in, if there is one."""
        if row.module is None:
            return None
        candidates = [row.module]
        if row.imported is not None:
            # `from pkg import helpers` brings in the module pkg.helpers when there is one.
            candidates.insert(0, f"{row.module}.{row.imported}" if row.module else row.imported)
        for module in candidates:
            path = self.modules.path_of(module)
            if path is not None:
                return path
        return None

    # --- bases ------------------------------------------------------------------------------------

    def _link_bases(self) -> Iterable[Reference]:
        """The bases of every class. In this order, because a base such as `Outer.Inner` is looked
        up in the classes that were linked before it."""
        written: dict[str, list[Reference]] = {}
        for reading in self.readings:
            for reference in reading.references:
                if reference.kind is ReferenceKind.BASE:
                    written.setdefault(reference.owner, []).append(reference)
        for symbol in [s for names in self._symbols.values() for d in names.values() for s in d]:
            targets = []
            for reference in written.get(symbol.id, ()):
                if reference.hint == "expression":
                    target = Target("expression")
                else:
                    outer = symbol.qualname.rsplit(".", 1)[0] if "." in symbol.qualname else None
                    target = self.resolver.resolve(symbol.path, outer, reference.ref.name)
                targets.append(target)
                yield replace(reference, ref=target.ref(reference.ref.name))
            if targets:
                self.resolver.bases[symbol.id] = targets

    # --- calls ------------------------------------------------------------------------------------

    def calls(self) -> Iterable[Reference]:
        for reading in self.readings:
            for reference in reading.references:
                if reference.kind is ReferenceKind.CALL:
                    target = self._resolve_call(
                        self.symbol(reference.owner),
                        reference.ref.name,
                        CallCategory(reference.hint or CallCategory.UNKNOWN),
                    )
                    yield replace(reference, ref=target.ref(reference.ref.name))

    def _resolve_call(self, caller: Symbol, name: str, category: CallCategory) -> Target:
        """Tie a callee, as written, to its target; `category` is what the call's own file says
        about it (a parameter's method, a builtin, an import, ...)."""
        if category is CallCategory.BUILTIN:
            return Target("builtin")
        if category in (CallCategory.IMPORTED, CallCategory.MODULE_DEFINITION):
            return self.resolver.resolve(caller.path, _scope_of(caller), name)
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

    def _class_of(self, symbol: Symbol) -> Symbol | None:
        """The class a method or class-level code belongs to."""
        if symbol.kind is SymbolKind.CLASS:
            return symbol
        if symbol.kind is SymbolKind.METHOD:
            for candidate in self.named(symbol.path, symbol.qualname.rsplit(".", 1)[0]):
                if candidate.kind is SymbolKind.CLASS:
                    return candidate
        return None

    # --- facts ------------------------------------------------------------------------------------

    def link_fact(self, fact: Fact) -> Fact:
        """The fact with every name in it resolved that is not resolved yet."""
        owner = self.symbol(fact.owner or "")
        changes = {}
        for name, ref in fact.refs().items():
            if ref.resolution is None:
                handler = isinstance(fact, Endpoint) and name == "handler"
                changes[name] = self._resolve_in(owner, ref.name, handler).ref(ref.name)
        return replace(fact, **changes) if changes else fact

    def _resolve_in(self, owner: Symbol, name: str, handler: bool) -> Target:
        """A name written in a fact of `owner`; what is written may be no name at all."""
        if not _NAME.fullmatch(name):
            return Target("expression")
        notes = self._notes[owner.path]
        head = name.split(".")[0]
        local = head in notes.local.get(owner.id, ())
        if handler and owner.kind in _FUNCTIONS:
            if name == owner.name:
                return Target("symbol", owner)  # the function its own decorator registers
            if local:
                return Target("local")  # a function defined inside another one
        found = self.resolver.resolve(owner.path, _scope_of(owner), name)
        if found.resolution == "unknown" and local:
            return Target("local")
        if found.resolution == "unknown" and head in notes.variables:
            return Target("variable")  # oauth2_scheme = OAuth2PasswordBearer(...), an instance
        return found


def _scope_of(symbol: Symbol) -> str | None:
    """The scope names are resolved in: the symbol's own, None for module-level code."""
    return None if symbol.qualname == MODULE else symbol.qualname


def link_project(project: Project, adapter: str, extractors: Sequence[Extractor]) -> Links:
    linker = PythonLinker(project.readings, adapter)
    linker.facts = tuple(linker.link_fact(f) for reading in linker.readings for f in reading.facts)
    derived = [
        linker.link_fact(fact) for extractor in extractors for fact in extractor.link(linker)
    ]
    return Links(
        imports=linker.imports,
        references=(*linker.calls(), *linker.bases),
        facts=(*linker.facts, *number_facts(derived, taken=[fact.id for fact in linker.facts])),
    )
