"""Every file of a repository: how it is processed, or why it is left out (S23).

The walk sees every file. A folder that only holds what a tool made (the version control's own
data, a virtual environment, caches) is recorded as one entry, not file by file. Python files are
judged by the same rules as the scanner (`coderag.scan`), so the files of the `code` tier are
exactly the files the code index is made from; Markdown files are the `docs` tier unless they are
a translation or a changelog. Nothing is left out without a reason.

That is the scope `adapters`. In the scope `all` (S26) every text file is read: by its adapter, by
the basic reader of its language, or as sections. What is still left out is judged by the rules of
`coderag.triage`, and every `.gitignore` of the repository counts, not only the one at its root.
"""

import hashlib
import os
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pathspec import GitIgnoreSpec

from coderag.adapters.registry import MARKDOWN, Layer, adapter_for, reader_for
from coderag.languages import language_of
from coderag.scan import PRUNED_DIR_NAMES, IncludedFile, load_gitignore, scan
from coderag.triage import Reason, by_content, by_name

Scope = Literal["adapters", "all"]  # what is read: the files with an adapter, or every text file

# Folders whose content a tool made: one entry each.
TOOL_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)
# The language folders of a translated documentation (`docs/<code>/` next to `docs/en/`).
TRANSLATION_CODES: frozenset[str] = frozenset(
    "ar az bg bn bs ca cs da de el es et fa fi fr he hi hr hu hy id is it ja ka kk ko lt lv mk mn "
    "ms nl no pl pt pt-br ro ru sk sl sq sr sv sw ta te th tr uk ur uz vi zh zh-hans zh-hant "
    "zh-tw".split()
)
CHANGELOG_STEMS: frozenset[str] = frozenset({"release-notes", "changelog", "changes", "history"})


class Tier(StrEnum):
    CODE = "code"
    DOCS = "docs"
    BASIC = "basic"  # code of a language without an adapter
    SECTIONS = "sections"  # configuration, SQL, Dockerfiles, plain text
    EXCLUDED = "excluded"


@dataclass(frozen=True, slots=True)
class FileCoverage:
    path: str  # relative to the repository root, "/" separated; a folder ends with "/"
    tier: Tier
    reason: Reason | None = None  # only, and always, for an excluded file
    language: str | None = None
    adapter: str | None = None  # the name of what reads it
    size_bytes: int | None = None
    sha256: str | None = None  # of the files outside the graph (docs, sections): what was indexed
    chunks: int = 0
    masked: int = 0  # secrets taken out before it was read

    def __post_init__(self) -> None:
        if (self.tier is Tier.EXCLUDED) != (self.reason is not None):
            raise ValueError(f"{self.path}: excluded files, and only they, have a reason")


def is_translation(root: Path, path: str) -> bool:
    """Whether a file belongs to a translated copy of the English documentation."""
    parts = path.split("/")
    return (
        len(parts) > 2
        and parts[0] == "docs"
        and parts[1].lower() in TRANSLATION_CODES
        and (root / "docs" / "en").is_dir()
    )


def is_changelog(path: str) -> bool:
    return Path(path).stem.lower() in CHANGELOG_STEMS


def cover(root: Path, max_file_size_bytes: int, scope: Scope = "adapters") -> list[FileCoverage]:
    """One entry for every file of the repository (and every tool folder), sorted by path."""
    if scope == "all":
        return _cover_all(root, max_file_size_bytes)
    scanned = scan(root, max_file_size_bytes)
    code = {file.path: file for file in scanned.included}
    excluded_code = {file.path: Reason(file.reason.value) for file in scanned.excluded}
    gitignore = load_gitignore(root)
    entries: list[FileCoverage] = [
        FileCoverage(f"{folder}/", Tier.EXCLUDED, Reason.UNREADABLE)
        for folder in scanned.unreadable_dirs
    ]

    def judge(file: Path, relative: str, pruned: bool) -> FileCoverage:
        adapter = adapter_for(relative)
        language = adapter.language if adapter is not None else None
        excluded = FileCoverage(
            relative, Tier.EXCLUDED, Reason.UNSUPPORTED_LANGUAGE, language=language
        )
        if pruned:
            return replace(excluded, reason=Reason.PRUNED_DIR)
        if relative in code:
            found: IncludedFile = code[relative]
            return FileCoverage(
                relative,
                Tier.CODE,
                language=language,
                adapter=adapter.name if adapter is not None else None,
                size_bytes=found.size_bytes,
            )
        if relative in excluded_code:
            return replace(excluded, reason=excluded_code[relative])
        if os.path.islink(file):
            return replace(excluded, reason=Reason.SYMLINK)
        if gitignore.match_file(relative):
            return replace(excluded, reason=Reason.GITIGNORED)
        if adapter is not MARKDOWN:
            return excluded
        if is_translation(root, relative):
            return replace(excluded, reason=Reason.TRANSLATION)
        if is_changelog(relative):
            return replace(excluded, reason=Reason.CHANGELOG)
        try:
            size = file.stat().st_size
            if size > max_file_size_bytes:
                return replace(excluded, reason=Reason.TOO_LARGE, size_bytes=size)
            data = file.read_bytes()
        except OSError:
            return replace(excluded, reason=Reason.UNREADABLE)
        return FileCoverage(
            relative,
            Tier.DOCS,
            language=language,
            adapter=adapter.name,
            size_bytes=size,
            sha256=hashlib.sha256(data).hexdigest(),
        )

    for folder, names, files in os.walk(root, followlinks=False):
        current = Path(folder)
        kept = []
        for name in names:
            if name in TOOL_DIR_NAMES:
                relative = (current / name).relative_to(root).as_posix()
                entries.append(FileCoverage(f"{relative}/", Tier.EXCLUDED, Reason.TOOL_DIRECTORY))
            else:
                kept.append(name)
        names[:] = kept
        above = current.relative_to(root).parts
        pruned = any(part in PRUNED_DIR_NAMES for part in above)
        for name in files:
            file = current / name
            entries.append(judge(file, file.relative_to(root).as_posix(), pruned))
    return sorted(entries, key=lambda entry: entry.path)


# --- the scope `all` ------------------------------------------------------------------------------

_MORE_TOOL_DIRS = frozenset({".next", ".nuxt", ".gradle", ".idea", ".vs", ".terraform", ".turbo"})
# Folders whose name alone says little: a tool made them when its project file stands beside them.
_BESIDE: dict[str, tuple[str, ...]] = {
    "target": ("Cargo.toml", "pom.xml"),
    "bin": (".csproj", ".fsproj", ".vbproj"),
    "obj": (".csproj", ".fsproj", ".vbproj"),
    "vendor": ("go.mod", "composer.json"),
}


def _is_tool_dir(name: str, files: list[str]) -> bool:
    if name in TOOL_DIR_NAMES or name in _MORE_TOOL_DIRS:
        return True
    return any(file.endswith(end) for end in _BESIDE.get(name, ()) for file in files)


class _Ignored:
    """The `.gitignore` files of a repository: the nearest one that speaks of a path decides."""

    def __init__(self) -> None:
        self._specs: dict[str, GitIgnoreSpec] = {}  # folder ("" or "a/b/") -> its rules

    def enter(self, folder: Path, relative: str) -> None:
        try:
            text = (folder / ".gitignore").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        self._specs[relative] = GitIgnoreSpec.from_lines(text.splitlines())

    def __call__(self, path: str) -> bool:
        verdict = False
        for folder, spec in self._specs.items():  # from the root down
            if path.startswith(folder):
                said = spec.check_file(path[len(folder) :]).include
                verdict = verdict if said is None else said
        return verdict


_TIERS = {
    Layer.ADAPTER: Tier.CODE,
    Layer.BASIC: Tier.BASIC,
    Layer.SECTIONS: Tier.SECTIONS,
}


def _judge(
    root: Path, relative: str, max_bytes: int, ignored: Callable[[str], bool]
) -> FileCoverage:
    """One file of the scope `all`; the first rule that speaks against it wins."""
    file = root / relative
    language = language_of(relative)
    size: int | None = None

    def out(reason: Reason) -> FileCoverage:
        return FileCoverage(relative, Tier.EXCLUDED, reason, language, size_bytes=size)

    if os.path.islink(file):
        return out(Reason.SYMLINK)
    if ignored(relative):
        return out(Reason.GITIGNORED)
    if (reason := by_name(relative)) is not None:
        return out(reason)
    try:
        size = file.stat().st_size
        if size > max_bytes:
            return out(Reason.TOO_LARGE)
        data = file.read_bytes()
    except OSError:
        return out(Reason.UNREADABLE)
    layer, reader = reader_for(relative)
    if reader is MARKDOWN or language in ("text", "restructuredtext"):
        if is_translation(root, relative):
            return out(Reason.TRANSLATION)
        if is_changelog(relative):
            return out(Reason.CHANGELOG)
    if (reason := by_content(relative, data)) is not None:
        return out(reason)
    tier = Tier.DOCS if reader is MARKDOWN else _TIERS[layer]
    return FileCoverage(
        relative,
        tier,
        language=language,
        adapter=reader.name,
        size_bytes=size,
        sha256=hashlib.sha256(data).hexdigest() if tier in (Tier.DOCS, Tier.SECTIONS) else None,
    )


def _cover_all(root: Path, max_file_size_bytes: int) -> list[FileCoverage]:
    entries: list[FileCoverage] = []
    ignored = _Ignored()

    def failed(error: OSError) -> None:
        folder = Path(error.filename) if error.filename is not None else root
        if folder == root:
            raise error
        relative = folder.relative_to(root).as_posix()
        entries.append(FileCoverage(f"{relative}/", Tier.EXCLUDED, Reason.UNREADABLE))

    for current, names, files in os.walk(root, onerror=failed, followlinks=False):
        folder = Path(current)
        above = folder.relative_to(root).as_posix()
        prefix = "" if above == "." else f"{above}/"
        ignored.enter(folder, prefix)
        kept = []
        for name in sorted(names):
            path = f"{prefix}{name}/"
            if _is_tool_dir(name, files):
                reason = Reason.TOOL_DIRECTORY
            elif os.path.islink(folder / name):  # os.walk names it and does not enter it
                reason = Reason.SYMLINK
            elif ignored(path):
                reason = Reason.GITIGNORED
            else:
                kept.append(name)
                continue
            entries.append(FileCoverage(path, Tier.EXCLUDED, reason))
        names[:] = kept
        entries += [_judge(root, f"{prefix}{name}", max_file_size_bytes, ignored) for name in files]
    return sorted(entries, key=lambda entry: entry.path)


# --- the report -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LanguageRow:
    """The files of one language, by what read them."""

    language: str
    files: int
    adapter: int  # by an adapter that knows the language
    basic: int  # at their definitions, by rules shared by many languages
    sections: int  # as sections, not as code
    excluded: int
    chunks: int
    masked: int  # secrets taken out of them


@dataclass(frozen=True, slots=True)
class CoverageReport:
    files: int
    folders: int  # left out as a whole: what is in them is not counted
    languages: tuple[LanguageRow, ...]  # the most files first
    reasons: dict[str, int]  # why files and folders were left out, the most frequent first

    def total(self, column: str) -> int:
        return sum(getattr(row, column) for row in self.languages)


LAYERS: dict[Tier, str] = {
    Tier.CODE: "adapter",
    Tier.DOCS: "adapter",
    Tier.BASIC: "basic",
    Tier.SECTIONS: "sections",
    Tier.EXCLUDED: "excluded",
}


def language_shown(entry: FileCoverage) -> str:
    """The language of a file; where only files with an adapter are read, no other is recorded."""
    return entry.language or language_of(entry.path)


def report(entries: Sequence[FileCoverage]) -> CoverageReport:
    """What a repository holds, what read it and what was left out, in numbers."""
    files = [entry for entry in entries if not entry.path.endswith("/")]
    of_language: dict[str, list[FileCoverage]] = {}
    for entry in files:
        of_language.setdefault(language_shown(entry), []).append(entry)
    rows = []
    for language, found in of_language.items():
        layers = Counter(LAYERS[entry.tier] for entry in found)
        rows.append(
            LanguageRow(
                language,
                len(found),
                layers["adapter"],
                layers["basic"],
                layers["sections"],
                layers["excluded"],
                sum(entry.chunks for entry in found),
                sum(entry.masked for entry in found),
            )
        )
    reasons = Counter(entry.reason.value for entry in entries if entry.reason is not None)
    return CoverageReport(
        len(files),
        len(entries) - len(files),
        tuple(sorted(rows, key=lambda row: (-row.files, row.language))),
        dict(sorted(reasons.items(), key=lambda item: (-item[1], item[0]))),
    )


def summary(entries: list[FileCoverage]) -> dict[str, int]:
    """Files per tier and, for the excluded ones, per reason: `code`, `excluded:translation` ..."""
    counts: Counter[str] = Counter()
    for entry in entries:
        counts[entry.tier.value if entry.reason is None else f"excluded:{entry.reason.value}"] += 1
    return dict(sorted(counts.items()))
