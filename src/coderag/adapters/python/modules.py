"""Module names of the files of a repository, and what an import refers to (decision D7).

Files are named the way Python would import them from the repository root:
`fastapi/routing.py` is `fastapi.routing`, `fastapi/__init__.py` is `fastapi`. In a `src` layout
(a `src` folder that is not a package) the code is installed without that folder, so
`src/click/core.py` is also found as `click.core` (decision K11 of notes/sprint-20.md).

A repository that holds more than a Python program is seldom started from its root: the code of
`backend/` imports `app.main` and means `backend/app/main.py`. Nothing in the code says so, but its
imports show it (`source_roots`, decision K16 of notes/sprint-30.md).
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace
from pathlib import PurePosixPath

from coderag.adapters.python.stdlib_names import STDLIB_MODULES
from coderag.adapters.records import Import

SOURCE_ROOT = "src"  # the folder of a src layout, left out of the installed module names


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

    def __contains__(self, module: str) -> bool:
        return module in self._by_module

    def path_of(self, module: str) -> str | None:
        return self._by_module.get(module)

    def longest(self, parts: list[str]) -> int:
        """How many leading parts of a dotted name form a module of the repository (0: none)."""
        for count in range(len(parts), 0, -1):
            if ".".join(parts[:count]) in self._by_module:
                return count
        return 0


def source_roots(modules: ModuleMap, imports: Iterable[Import]) -> dict[str, str]:
    """The folder the absolute imports of a file start from, as a dotted name, for every file where
    that is not the root of the repository.

    It is the folder above the file that explains the most absolute imports of the code below it.
    The root of the repository is one of them and wins a tie, so a file of examples that has a
    package of its own beside it does not change what the rest of the repository is called.
    """
    # folder -> how many imports each root explains in the files below it
    explained: dict[str, Counter[str]] = defaultdict(Counter)
    explaining: dict[str, None] = {}  # the folders that explain anything
    asked = {(i.path, i.module, i.imported) for i in imports if i.level == 0 and i.module}
    seen = set()
    for path, module, imported in sorted(asked, key=lambda row: (row[0], row[1], row[2] or "")):
        if is_stdlib(module):
            continue
        above = _folders_above(path)
        for root in above:
            if (path, module, root) not in seen and _is_there(modules, root, module, imported):
                seen.add((path, module, root))
                explaining.setdefault(root)
                for folder in above:
                    explained[folder][root] += 1
    if not any(explaining):
        return {}
    found = {}
    for path in {path for path, _, _ in asked}:
        best = ""
        for root in _folders_above(path):
            if root in explaining and explained[root][root] > explained[root][best]:
                best = root
        if best:
            found[path] = best
    return found


def _folders_above(path: str) -> list[str]:
    """The folders a file is in, as dotted names, from the root of the repository down."""
    parts = PurePosixPath(path).parts[:-1]
    return [".".join(parts[:count]) for count in range(len(parts) + 1)]


def _is_there(modules: ModuleMap, root: str, module: str, imported: str | None) -> bool:
    """Whether an import leads to a module of the repository when it starts from a folder."""
    whole = f"{root}.{module}" if root else module
    return whole in modules or (imported is not None and f"{whole}.{imported}" in modules)


def from_root(row: Import, root: str, modules: ModuleMap) -> Import:
    """An import with its module named from the root of the repository, when it is found below
    `root`, the folder the imports of its file start from."""
    if row.level or row.module is None or not _is_there(modules, root, row.module, row.imported):
        return row
    return replace(row, module=f"{root}.{row.module}")
