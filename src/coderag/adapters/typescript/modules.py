"""Where an import leads: relative paths, the aliases of a `tsconfig.json`, the packages of a
workspace, and which files make one project (S28).

A project unit is what one `package.json` describes: every file belongs to the nearest one above it.
Units are joined when they are packages of one workspace, when one names the package of the other
as a dependency, or when a file of one imports a file of the other by a relative path, since such an
import has to lead somewhere.

A configuration that cannot be read counts as one that says nothing.
"""

import json
import posixpath
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cached_property
from pathlib import PurePosixPath
from typing import Any

from coderag.adapters.contract import FileReading, Project

MANIFEST = "package.json"
_SETTINGS = re.compile(r"(?:ts|js)config(?:\..+)?\.json")
_ENDINGS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
_COMPILED = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
_NOT_JSON = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.DOTALL)
_FOLDERS = ("", "src/")  # where `@/x` leads when no configuration says it


def configures(path: str) -> bool:
    name = PurePosixPath(path).name
    return name == MANIFEST or _SETTINGS.fullmatch(name) is not None


def read_json(text: str) -> dict[str, Any]:
    """JSON with comments and trailing commas; empty when it is not an object."""

    def kept(match: re.Match[str]) -> str:
        return match[0] if match[0].startswith('"') else " "

    # A comment can stand between a comma and the bracket after it.
    plain = _NOT_JSON.sub(kept, _NOT_JSON.sub(kept, text))
    try:
        data = json.loads(plain)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _join(folder: str, path: str) -> str | None:
    """A path relative to the repository; None when it climbs out of it."""
    joined = posixpath.normpath(posixpath.join(folder, path))
    if joined.startswith(("..", "/")):
        return None
    return "" if joined == "." else joined


def _inside(path: str, folder: str) -> bool:
    return not folder or path == folder or path.startswith(f"{folder}/")


def _above(path: str) -> Iterable[str]:
    folder = posixpath.dirname(path)
    while folder:
        yield folder
        folder = posixpath.dirname(folder)
    yield ""


@dataclass(frozen=True, slots=True)
class Alias:
    before: str  # the pattern up to its "*"
    after: str | None  # and behind it; None when it has none
    targets: tuple[str, ...]  # relative to the repository

    def lead(self, module: str) -> list[str]:
        if self.after is None:
            return list(self.targets) if module == self.before else []
        if len(module) < len(self.before) + len(self.after):
            return []
        if not (module.startswith(self.before) and module.endswith(self.after)):
            return []
        middle = module[len(self.before) : len(module) - len(self.after)]
        return [target.replace("*", middle, 1) for target in self.targets]


@dataclass(frozen=True, slots=True)
class Leads:
    """What an import can mean: a file, or a package; neither when the file is missing."""

    path: str | None = None
    package: str | None = None


class Modules:
    """The files of a repository or of a project, and how their imports are written."""

    def __init__(self, paths: Iterable[str], configs: Mapping[str, str]) -> None:
        self._paths = frozenset(paths)
        self._configs = configs
        self._aliases: dict[str, tuple[Alias, ...]] = {}
        self._bases: dict[str, str | None] = {}

    def of(self, path: str, module: str) -> Leads:
        """Where `module`, as written in the file at `path`, leads."""
        module = module.partition("?")[0]
        if module.startswith("."):
            return Leads(self._file(_join(posixpath.dirname(path), module)))
        settings = self._nearest(path)
        for alias in self._aliases_of(settings) if settings is not None else ():
            targets = alias.lead(module)
            for target in targets:
                if (found := self._file(target)) is not None:
                    return Leads(found)
            if targets and alias.before not in ("", "*"):
                return Leads()
        base = self._base_of(settings) if settings is not None else None
        if base is not None and (found := self._file(_join(base, module))) is not None:
            return Leads(found)
        for name, folder in self.packages:
            if module == name or module.startswith(f"{name}/"):
                rest = module[len(name) + 1 :]
                for target in (rest, f"src/{rest}") if rest else ("src", "", "lib"):
                    if (found := self._file(_join(folder, target))) is not None:
                        return Leads(found)
                return Leads()
        if module.startswith(("@/", "~/")):  # an alias of the bundler: its script is not read
            root = next((f for f in _above(path) if self._manifest(f) in self._configs), "")
            for folder in _FOLDERS:
                if (found := self._file(_join(root, folder + module[2:]))) is not None:
                    return Leads(found)
            return Leads()
        if module.startswith(("/", "#")):
            return Leads()
        parts = module.removeprefix("node:").split("/")
        return Leads(package="/".join(parts[: 2 if module.startswith("@") else 1]))

    def _file(self, path: str | None) -> str | None:
        if path is None:
            return None
        if path in self._paths:
            return path
        stem, ending = posixpath.splitext(path)
        written = [stem + other for other in _COMPILED.get(ending, ())]
        inside = f"{path}/index" if path else "index"
        candidates = [*written, *(path + e for e in _ENDINGS), *(inside + e for e in _ENDINGS)]
        return next((one for one in candidates if one in self._paths), None)

    # --- package.json ----------------------------------------------------------------------------

    @staticmethod
    def _manifest(folder: str) -> str:
        return f"{folder}/{MANIFEST}" if folder else MANIFEST

    @cached_property
    def manifests(self) -> dict[str, dict[str, Any]]:
        """The folder of every `package.json`, and what it says."""
        return {
            posixpath.dirname(path): read_json(text)
            for path, text in sorted(self._configs.items())
            if PurePosixPath(path).name == MANIFEST
        }

    @cached_property
    def packages(self) -> list[tuple[str, str]]:
        named = [(data.get("name"), folder) for folder, data in self.manifests.items()]
        return [(name, folder) for name, folder in named if isinstance(name, str) and name]

    def depends_on(self, path: str, package: str) -> bool:
        """Whether the nearest `package.json` above a file names a package."""
        folder = next((f for f in _above(path) if f in self.manifests), None)
        if folder is None:
            return False
        return package in _dependencies(self.manifests[folder])

    # --- tsconfig.json ---------------------------------------------------------------------------

    def _nearest(self, path: str) -> str | None:
        for folder in _above(path):
            for name in ("tsconfig.json", "jsconfig.json"):
                candidate = f"{folder}/{name}" if folder else name
                if candidate in self._configs:
                    return candidate
        return None

    def _other(self, settings: str, written: Any) -> str | None:
        """The configuration another one names: `./base`, `./tsconfig.app.json`, a folder."""
        if not isinstance(written, str) or not written.startswith("."):
            return None
        path = _join(posixpath.dirname(settings), written)
        candidates = (path, f"{path}.json", f"{path}/tsconfig.json")
        return next((one for one in candidates if one in self._configs), None)

    def _read(self, settings: str, seen: frozenset[str]) -> tuple[tuple[Alias, ...], str | None]:
        """The aliases and the base folder of a configuration: its own, else those of what it
        extends, else those of the projects it refers to."""
        if settings in seen:
            return (), None
        seen |= {settings}
        data = read_json(self._configs[settings])
        options = data.get("compilerOptions")
        options = options if isinstance(options, dict) else {}
        folder = posixpath.dirname(settings)
        written = options.get("baseUrl")
        base = _join(folder, written) if isinstance(written, str) else None
        paths = options.get("paths")
        aliases: tuple[Alias, ...] = ()
        if isinstance(paths, dict):
            aliases = tuple(self._alias(base or folder, *entry) for entry in paths.items())
        extended = data.get("extends")
        for one in extended if isinstance(extended, list) else [extended]:
            other = self._other(settings, one)
            if other is not None:
                more, its_base = self._read(other, seen)
                aliases, base = aliases or more, base if base is not None else its_base
        references = data.get("references")
        for one in references if isinstance(references, list) else []:
            other = self._other(settings, one.get("path") if isinstance(one, dict) else None)
            if other is not None and not aliases:
                more, its_base = self._read(other, seen)
                aliases, base = aliases or more, base if base is not None else its_base
        # The longest pattern before the "*" wins, as in TypeScript.
        return tuple(sorted(aliases, key=lambda a: -len(a.before))), base

    @staticmethod
    def _alias(folder: str, pattern: str, targets: Any) -> Alias:
        before, star, after = pattern.partition("*")
        listed = targets if isinstance(targets, list) else [targets]
        led = [_join(folder, target) for target in listed if isinstance(target, str)]
        return Alias(before, after if star else None, tuple(t for t in led if t is not None))

    def _settle(self, settings: str) -> None:
        if settings not in self._aliases:
            self._aliases[settings], self._bases[settings] = self._read(settings, frozenset())

    def _aliases_of(self, settings: str) -> tuple[Alias, ...]:
        self._settle(settings)
        return self._aliases[settings]

    def _base_of(self, settings: str) -> str | None:
        self._settle(settings)
        return self._bases[settings]


# --- project units --------------------------------------------------------------------------------


def _dependencies(data: Mapping[str, Any]) -> set[str]:
    """The packages a `package.json` names."""
    kinds = (data.get(kind) for kind in ("dependencies", "devDependencies"))
    return {name for kind in kinds if isinstance(kind, dict) for name in kind}


def _workspaces(folder: str, data: Mapping[str, Any]) -> list[str]:
    """The folders a workspace says its packages are in, as patterns."""
    written = data.get("workspaces")
    if isinstance(written, dict):
        written = written.get("packages")
    listed = written if isinstance(written, list) else []
    joined = [_join(folder, one) for one in listed if isinstance(one, str) and one[:1] != "!"]
    return [one for one in joined if one]


def units(readings: Sequence[FileReading], configs: Mapping[str, str]) -> list[Project]:
    """The projects the files of a repository fall into, by their folder."""
    readings = sorted(readings, key=lambda reading: reading.path)
    modules = Modules((reading.path for reading in readings), configs)
    folders = sorted(modules.manifests, key=len, reverse=True)
    home = {
        reading.path: next((f for f in folders if _inside(reading.path, f)), "")
        for reading in readings
    }
    joined = {folder: folder for folder in {*home.values(), *folders}}

    def root_of(folder: str) -> str:
        while joined[folder] != folder:
            folder = joined[folder]
        return folder

    def join(one: str, other: str) -> None:
        first, second = sorted((root_of(one), root_of(other)), key=lambda f: (len(f), f))
        joined[second] = first

    named = dict(modules.packages)
    for folder, data in modules.manifests.items():
        for pattern in _workspaces(folder, data):
            for other in folders:
                if other != folder and fnmatchcase(other, pattern):
                    join(folder, other)
        for package in _dependencies(data) & named.keys():  # pnpm says its workspace elsewhere
            join(folder, named[package])
    for reading in readings:
        for module in {row.written for row in reading.imports if row.written.startswith(".")}:
            target = modules.of(reading.path, module).path
            if target is not None and home[target] != home[reading.path]:
                join(home[reading.path], home[target])
    grouped: dict[str, list[FileReading]] = {}
    for reading in readings:
        grouped.setdefault(root_of(home[reading.path]), []).append(reading)
    return [
        Project(own, root, manifest if manifest in configs else None, configs)
        for root, own in sorted(grouped.items())
        for manifest in (Modules._manifest(root),)
    ]
