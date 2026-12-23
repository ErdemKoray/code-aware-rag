"""Name resolution for the symbol graph, best effort (decisions D5 to D8).

A name written in a file is tied to a definition in two ways only: a definition of that same
file, or an import of that file, which is followed through the modules of the repository
(re-exports, submodules, relative imports included). A bare name is never looked up across
the repository: the same names are defined in many files, and two files may even define an
alias of the same name for different dependencies.

The result of a resolution is a Target: a definition of the repository, a builtin, something of
the standard library or of another library, or the reason a name could not be tied to anything.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from coderag.chunking.builtin_names import BUILTIN_NAMES
from coderag.graph.model import Symbol
from coderag.graph.modules import ModuleMap, is_stdlib, module_name

MAX_DEPTH = 8  # re-exports followed before giving up
_MEMBER_KINDS = ("function", "method", "class", "conditional")


@dataclass(frozen=True, slots=True)
class ImportRow:
    """One name bound by an import statement."""

    path: str
    scope: str | None  # qualified name of the symbol it is in; None at module level
    name: str  # the name it binds
    module: str | None  # absolute module; None when the dots climb out of the repository
    imported: str | None  # the name taken from the module; None for a plain `import`
    level: int
    line: int


@dataclass(frozen=True, slots=True)
class Target:
    resolution: str  # one of coderag.graph.schema.RESOLUTIONS
    symbol: Symbol | None = None
    external: str | None = None


class Resolver:
    """Resolves dotted names written in the files of one repository."""

    def __init__(
        self,
        modules: ModuleMap,
        symbols: Mapping[str, Mapping[str, Sequence[Symbol]]],
        imports: Sequence[ImportRow],
    ) -> None:
        self.modules = modules
        self.symbols = symbols
        self._imports: dict[tuple[str, str], list[ImportRow]] = defaultdict(list)
        for row in imports:
            self._imports[(row.path, row.name)].append(row)
        # class symbol id -> the targets of its base classes, in order; filled by the builder
        self.bases: dict[int, list[Target]] = {}

    # --- names ------------------------------------------------------------

    def resolve(self, path: str, scope: str | None, dotted: str) -> Target:
        """Resolve `dotted` (a name or a.b.c) as written in the file `path`, in the scope of the
        symbol with qualified name `scope` (None: at module level)."""
        parts = dotted.split(".")
        count, symbol = self._longest_symbol(path, parts)
        if symbol is not None:
            return self._member(symbol, parts[count:])
        row = self._visible_import(path, scope, parts[0])
        if row is not None:
            return self._follow(row, parts[1:], frozenset(), 0)
        if parts[0] in BUILTIN_NAMES:
            return Target("builtin")
        return Target("unknown")

    def _visible_import(self, path: str, scope: str | None, name: str) -> ImportRow | None:
        """The import that binds `name` where it is used: the one in the innermost enclosing
        scope, the first one of that scope."""
        best: ImportRow | None = None
        best_rank = -1
        for row in self._imports.get((path, name), ()):
            if row.scope is None:
                rank = 0
            elif scope is not None and (scope == row.scope or scope.startswith(f"{row.scope}.")):
                rank = len(row.scope) + 1
            else:
                continue
            if rank > best_rank:
                best, best_rank = row, rank
        return best

    def _longest_symbol(self, path: str, parts: list[str]) -> tuple[int, Symbol | None]:
        """How many leading parts name a definition of the file (`Class.method` counts), and it."""
        defined = self.symbols.get(path, {})
        for count in range(len(parts), 0, -1):
            found = defined.get(".".join(parts[:count]))
            if found and found[-1].kind != "module":
                return count, found[-1]
        return 0, None

    # --- what follows a definition ------------------------------------------------------------

    def _member(self, symbol: Symbol, rest: list[str]) -> Target:
        """`rest` are the attributes written after a definition: Class.method, Class.Inner.f."""
        if not rest:
            return Target("symbol", symbol)
        if symbol.kind in ("class", "conditional") and len(rest) == 1:
            found = self.find_member(symbol, rest[0])
            if found is not None:
                return found
        return Target("import")

    def find_member(self, cls: Symbol, name: str, _seen: set[int] | None = None) -> Target | None:
        """`name` in a class: defined there, else in its bases (see find_inherited)."""
        for found in self.symbols.get(cls.path, {}).get(f"{cls.qualname}.{name}", ()):
            if found.kind in _MEMBER_KINDS:
                return Target("symbol", found)
        return self.find_inherited(cls, name, _seen)

    def find_inherited(
        self, cls: Symbol, name: str, _seen: set[int] | None = None
    ) -> Target | None:
        """`name` in the bases of a class, left to right, depth first (what `super().name` is).
        A member that only an external base can supply is `external` (spelled base.name)."""
        seen = _seen if _seen is not None else set()
        seen.add(cls.id)
        outside: Target | None = None
        for base in self.bases.get(cls.id, ()):
            if base.resolution == "symbol" and base.symbol is not None:
                if base.symbol.id not in seen:
                    found_in_base = self.find_member(base.symbol, name, seen)
                    if found_in_base is not None:
                        return found_in_base
            elif base.resolution in ("external", "stdlib") and outside is None:
                outside = base
        if outside is not None:
            return Target("external", external=f"{outside.external}.{name}")
        return None

    # --- imports ------------------------------------------------------------

    def _follow(
        self, row: ImportRow, rest: list[str], visited: frozenset[tuple[str, str]], depth: int
    ) -> Target:
        if depth > MAX_DEPTH or row.module is None:
            return Target("import")
        if row.imported is None:
            # `import a.b.c` binds `a`; `import a.b.c as x` binds x to a.b.c.
            first = row.module.split(".")[0]
            base = row.module.split(".") if row.name != first else [row.name]
            return self._in_modules(base + rest, visited, depth)
        return self._from_module(row.module, row.imported, rest, visited, depth)

    def _in_modules(
        self, parts: list[str], visited: frozenset[tuple[str, str]], depth: int
    ) -> Target:
        """`parts` start at an absolute module name: the longest prefix that is a module of the
        repository, then what is defined in it; else another library."""
        count = self.modules.longest(parts)
        if count == 0:
            return self._outside(".".join(parts))
        path = self.modules.path_of(".".join(parts[:count]))
        rest = parts[count:]
        if path is None or not rest:
            return Target("import")  # a module used as a value
        return self._in_file(path, rest, visited, depth + 1)

    def _from_module(
        self,
        module: str,
        name: str,
        rest: list[str],
        visited: frozenset[tuple[str, str]],
        depth: int,
    ) -> Target:
        path = self.modules.path_of(module)
        if path is None:
            return self._outside(".".join([module, name, *rest]))
        return self._in_file(path, [name, *rest], visited, depth + 1)

    def _in_file(
        self, path: str, parts: list[str], visited: frozenset[tuple[str, str]], depth: int
    ) -> Target:
        """`parts` as names of the module in `path`: a definition, a name it imports itself
        (a re-export), or a submodule."""
        count, symbol = self._longest_symbol(path, parts)
        if symbol is not None:
            return self._member(symbol, parts[count:])
        key = (path, parts[0])
        if key not in visited:
            row = self._visible_import(path, None, parts[0])
            if row is not None:
                return self._follow(row, parts[1:], visited | {key}, depth)
        module = module_name(path)
        submodule = f"{module}.{parts[0]}" if module else parts[0]
        if submodule in self.modules:
            return self._in_modules([*submodule.split("."), *parts[1:]], visited, depth)
        return Target("import")

    @staticmethod
    def _outside(dotted: str) -> Target:
        """Something the repository does not define: the standard library or another library."""
        return Target("stdlib" if is_stdlib(dotted) else "external", external=dotted)
