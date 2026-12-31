"""Module names of the files of a repository, and what an import refers to (decision D7).

Files are named the way Python would import them from the repository root:
`fastapi/routing.py` is `fastapi.routing`, `fastapi/__init__.py` is `fastapi`. In a `src` layout
(a `src` folder that is not a package) the code is installed without that folder, so
`src/click/core.py` is also found as `click.core` (decision K11 of notes/sprint-20.md).

A repository that holds more than a Python program is seldom started from its root: the code of
`backend/` imports `app.main` and means `backend/app/main.py`. Nothing in the code says so, but its
imports show it (`from_their_roots`, decision K16 of notes/sprint-30.md).
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace
from pathlib import PurePosixPath

from coderag.adapters.python.stdlib_names import STDLIB_MODULES
from coderag.adapters.records import Import

SOURCE_ROOT = "src"  # the folder of a src layout, left out of the installed module names
_ENOUGH = 3  # files that need a second folder to start from


def module_name(path: str) -> str:
    """The dotted module name of a repository-relative .py path."""
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def is_package_file(path: str) -> bool:
    return PurePosixPath(path).name == "__init__.py"


def absolute_module(path: str, module: str, level: int) -> str | None:
    """What `from <dots><module> import ...` in the file at path refers to, as a dotted name.

    level is the number of leading dots (0: the import is already absolute). The result is
    None when the dots climb out of the repository. The module may be empty for `from . import x`
    in a top-level file, which is then the empty (root) package.
    """
    if level == 0:
        return module
    package = module_name(path).split(".") if module_name(path) else []
    if not is_package_file(path):
        package = package[:-1]  # the package a plain module lives in
    climb = level - 1
    if climb > len(package):
        return None
    base = package[: len(package) - climb]
    return ".".join([*base, *([module] if module else [])])


def is_stdlib(module: str) -> bool:
    """Is the top-level package of a module part of the standard library?

    Answered from fixed data, not from the running interpreter (decision D15).
    """
    return module.split(".")[0] in STDLIB_MODULES


class ModuleMap:
    """The modules of a repository: name -> file path."""

    def __init__(self, paths: Iterable[str]) -> None:
        self._by_module: dict[str, str] = {}
        ordered = sorted(paths)
        for path in ordered:
            self._by_module.setdefault(module_name(path), path)
        if f"{SOURCE_ROOT}/__init__.py" not in ordered:
            for path in ordered:  # after all real names, which win over these
                if path.startswith(f"{SOURCE_ROOT}/"):
                    self._by_module.setdefault(module_name(path[len(SOURCE_ROOT) + 1 :]), path)
        self._folders: set[str] = set()
        for module in self._by_module:
            while module := module.rpartition(".")[0]:
                if module in self._folders:
                    break
                self._folders.add(module)

    def __contains__(self, module: str) -> bool:
        return module in self._by_module

    def holds(self, module: str) -> bool:
        """Whether a name is a module of the repository, or a folder of modules."""
        return module in self._by_module or module in self._folders

    def path_of(self, module: str) -> str | None:
        return self._by_module.get(module)

    def longest(self, parts: list[str]) -> int:
        """How many leading parts of a dotted name form a module of the repository (0: none)."""
        for count in range(len(parts), 0, -1):
            if ".".join(parts[:count]) in self._by_module:
                return count
        return 0


def from_their_roots(modules: ModuleMap, imports: Iterable[Import]) -> list[Import]:
    """The imports with their modules named from the root of the repository.

    The absolute imports of a file start from the folder above it that explains the most of them in
    the code below that folder. The root of the repository is one of these folders and wins a tie,
    so a file of examples with a package of its own beside it does not change what the rest is
    called. A file can start from a second folder too (`tests/`, `apps/api/`), but only when enough
    files need it: what one or two of them seem to find there is mostly a library whose name a
    neighbour happens to have (`app/redis.py`).
    """
    rows = list(imports)
    asked = {
        (row.path, row.module, row.imported): _explained_by(modules, row)
        for row in rows
        if row.level == 0 and row.module is not None and not is_stdlib(row.module)
    }
    best = _best_roots(asked)
    needed_by: dict[str, set[str]] = defaultdict(set)
    for (path, _, _), explaining in asked.items():
        if explaining and not {best[path], ""} & explaining.keys():
            for root in explaining:
                needed_by[root].add(path)
    found = []
    for row in rows:
        explaining = asked.get((row.path, row.module or "", row.imported), {})
        choice = [best.get(row.path, ""), ""]
        choice += sorted(explaining, key=lambda root: (-len(needed_by[root]), root))
        for position, root in enumerate(choice):
            if root in explaining and (position < 2 or len(needed_by[root]) >= _ENOUGH):
                row = replace(row, module=f"{root}.{row.module}") if root else row
                break
        found.append(row)
    return found


def _explained_by(modules: ModuleMap, row: Import) -> dict[str, None]:
    """The folders above a file from which an import of it leads to another file."""
    parts = PurePosixPath(row.path).parts[:-1]
    found = {}
    for root in (".".join(parts[:count]) for count in range(len(parts) + 1)):
        module = f"{root}.{row.module}" if root else row.module or ""
        names = (module,) if row.imported is None else (module, f"{module}.{row.imported}")
        if any(modules.path_of(name) not in (None, row.path) for name in names):
            found[root] = None
    return found


def _best_roots(asked: dict[tuple[str, str, str | None], dict[str, None]]) -> dict[str, str]:
    """For each file the folder above it that explains most imports of the code below it."""
    below: dict[str, Counter[str]] = defaultdict(Counter)  # folder -> how many each root explains
    once = {(path, module, root) for (path, module, _), roots in asked.items() for root in roots}
    for path, _, root in once:
        parts = PurePosixPath(path).parts[:-1]
        for count in range(len(parts) + 1):
            below[".".join(parts[:count])][root] += 1
    best = {}
    for path in {path for path, _, _ in asked}:
        parts = PurePosixPath(path).parts[:-1]
        chosen = ""
        for folder in (".".join(parts[:count]) for count in range(1, len(parts) + 1)):
            if below[folder][folder] > below[folder][chosen]:
                chosen = folder
        best[path] = chosen
    return best
