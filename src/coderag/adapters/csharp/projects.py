"""The projects of a C# repository: the `.csproj` of a file, and which others it sees (S29).

Projects that reference each other are linked as one unit, so a call from the API leads into the
class library behind it. Inside a unit a type is still only seen from the projects that reference
its own, as the compiler has it.
"""

import posixpath
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

from coderag.adapters.contract import FileReading, Project

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_REFERENCE = re.compile(r"<ProjectReference\b[^>]*?\bInclude\s*=\s*[\"']([^\"']+)", re.I)
_USING = re.compile(r"<Using\b([^>]*)>", re.I)
_ATTRIBUTE = re.compile(r"(\w+)\s*=\s*[\"']([^\"']*)")
_SDK = re.compile(r"<Project\b[^>]*?\bSdk\s*=\s*[\"']([^\"']+)", re.I)
_IMPLICIT = re.compile(r"<ImplicitUsings>\s*(\w+)\s*<", re.I)
_TESTS = re.compile(
    r"<IsTestProject>\s*true|\"(?:Microsoft\.NET\.Test\.Sdk|xunit|nunit|MSTest\.TestFramework)\"",
    re.I,
)
# What a project gets when it asks for implicit usings; only what a project can add types to counts.
_ALWAYS = ("System", "System.Linq", "System.Collections.Generic", "System.Threading.Tasks")
_WEB = (
    "Microsoft.AspNetCore.Builder",
    "Microsoft.AspNetCore.Hosting",
    "Microsoft.AspNetCore.Http",
    "Microsoft.AspNetCore.Routing",
    "Microsoft.Extensions.Configuration",
    "Microsoft.Extensions.DependencyInjection",
    "Microsoft.Extensions.Hosting",
    "Microsoft.Extensions.Logging",
)


def configures(path: str) -> bool:
    name = posixpath.basename(path).lower()
    return name.endswith(".csproj") or name == "directory.build.props"


@dataclass(frozen=True, slots=True)
class Assembly:
    """What one `.csproj` says; without one, all the files that have none above them."""

    path: str | None = None
    references: tuple[str, ...] = ()
    usings: tuple[str, ...] = ()  # namespaces every file of it imports
    statics: tuple[str, ...] = ()  # types whose members every file of it can name
    is_test: bool = False

    @property
    def folder(self) -> str:
        return posixpath.dirname(self.path) if self.path else ""


def _above(path: str) -> Iterable[str]:
    folder = posixpath.dirname(path)
    while folder:
        yield folder
        folder = posixpath.dirname(folder)
    yield ""


class Assemblies:
    def __init__(self, configs: Mapping[str, str]) -> None:
        self._configs = {path: _COMMENT.sub(" ", text) for path, text in configs.items()}
        self._sees: dict[str | None, frozenset[str | None]] = {}
        self._of: dict[str, Assembly] = {}

    @cached_property
    def _projects(self) -> dict[str, Assembly]:
        paths = sorted(p for p in self._configs if p.lower().endswith(".csproj"))
        return {path: self._assembly(path) for path in paths}

    @cached_property
    def _by_folder(self) -> dict[str, Assembly]:
        found: dict[str, Assembly] = {}
        for assembly in self._projects.values():
            found.setdefault(assembly.folder, assembly)
        return found

    def _shared(self, path: str) -> str:
        """The nearest `Directory.Build.props`, which every project below it takes in."""
        for folder in _above(path):
            for name in ("Directory.Build.props", "directory.build.props"):
                if (text := self._configs.get(posixpath.join(folder, name))) is not None:
                    return text
        return ""

    def _assembly(self, path: str) -> Assembly:
        text = self._configs[path]
        whole = f"{self._shared(path)}\n{text}"
        by_name = {name.lower(): name for name in self._configs}
        references = []
        for written in _REFERENCE.findall(whole):
            joined = posixpath.join(posixpath.dirname(path), written.replace("\\", "/"))
            found = by_name.get(posixpath.normpath(joined).lower())
            if found is not None:
                references.append(found)
        usings: list[str] = []
        statics: list[str] = []
        implicit = _IMPLICIT.findall(whole)
        if implicit and implicit[-1].lower() in ("enable", "true"):
            usings += _ALWAYS
            sdk = _SDK.search(text)
            if sdk is not None and sdk[1].endswith(".Web"):
                usings += _WEB
        for said in _USING.findall(whole):
            given = {name.lower(): value for name, value in _ATTRIBUTE.findall(said)}
            if "include" in given and "alias" not in given:
                is_static = given.get("static", "").lower() == "true"
                (statics if is_static else usings).append(given["include"])
        return Assembly(
            path,
            tuple(dict.fromkeys(references)),
            tuple(usings),
            tuple(statics),
            bool(_TESTS.search(whole)),
        )

    def of(self, path: str) -> Assembly:
        """The project a file belongs to: that of the nearest `.csproj` above it."""
        if path not in self._of:
            above = (self._by_folder.get(folder) for folder in _above(path))
            self._of[path] = next((a for a in above if a is not None), Assembly())
        return self._of[path]

    def seen_from(self, assembly: Assembly) -> frozenset[str | None]:
        """The projects whose types a project can use: its own, and what it references, however
        far."""
        if assembly.path not in self._sees:
            seen: dict[str | None, None] = {assembly.path: None}
            waiting = list(assembly.references)
            while waiting:
                path = waiting.pop()
                if path not in seen:
                    seen[path] = None
                    waiting += self._projects[path].references
            self._sees[assembly.path] = frozenset(seen)
        return self._sees[assembly.path]

    @cached_property
    def groups(self) -> dict[str, str]:
        """For each project the first of those it is tied to by references, in either direction."""
        leader = {path: path for path in self._projects}

        def top(path: str) -> str:
            while leader[path] != path:
                path = leader[path]
            return path

        for path, assembly in self._projects.items():
            for other in assembly.references:
                first, second = sorted((top(path), top(other)))
                leader[second] = first
        return {path: top(path) for path in leader}


def units(readings: Sequence[FileReading], configs: Mapping[str, str]) -> list[Project]:
    assemblies = Assemblies(configs)
    members: dict[str | None, list[FileReading]] = {}
    for reading in readings:
        path = assemblies.of(reading.path).path
        members.setdefault(assemblies.groups[path] if path else None, []).append(reading)
    return [
        Project(found, posixpath.dirname(manifest) if manifest else "", manifest, configs)
        for manifest, found in sorted(members.items(), key=lambda item: item[0] or "")
    ]
